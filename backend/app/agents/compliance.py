"""The Compliance Agent: where does the contract differ from the law, and what does it leave out?"""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from app.agents.base import Desk, evidence_for, issues_before, model_agent, step_result
from app.agents.drafts import ClaimDraft, Correction, Round
from app.agents.fact_checker import problems_to_fix
from app.agents.legal_researcher import covered_acts
from app.agents.views import ActView, ClauseView, EvidenceView, IssueView
from app.harness.contracts import AgentSpec
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.contract import Finding, FindingKind
from app.schemas.plan import PlanStep
from app.schemas.run import Budget
from app.schemas.state import ClaimsProposed, FindingsProposed

ROLE = """\
You are the Compliance Agent. You compare the clauses of a contract with the provisions that apply to it. \
You report where a clause differs from the law, and which terms the law requires but the contract does not \
have. Every finding rests on claims about the law, and another specialist tests these claims against the \
text.

If "corrections" is not empty, the fact checker sent claims back. For each of them, return the corrected \
claim under the same key, or put its key into "withdrawn". "affected_findings" shows your findings that \
rest on them. If a finding no longer holds, put its key into "withdrawn" too. If it needs other words, \
return it again under the same key. Then return only claims and findings that you changed or added."""


class LegalFinding(Schema):
    key: NonEmpty  # a short name such as "f1", different from the keys of the claims
    kind: Literal[FindingKind.CONFLICT_WITH_LAW, FindingKind.MISSING_PROVISION]
    title: NonEmpty
    explanation: NonEmpty
    clause_ids: tuple[NonEmpty, ...]
    claim_keys: Annotated[tuple[NonEmpty, ...], Field(min_length=1)]


class ComplianceInput(Schema):
    objective: NonEmpty
    reply_language: Language
    as_of: date
    acts: tuple[ActView, ...]
    clauses: tuple[ClauseView, ...]
    issues: tuple[IssueView, ...]
    evidence: tuple[EvidenceView, ...]
    corrections: tuple[Correction, ...]
    affected_findings: tuple[LegalFinding, ...]


class ComplianceOutput(Schema):
    claims: tuple[ClaimDraft, ...]
    findings: tuple[LegalFinding, ...]
    withdrawn: tuple[NonEmpty, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.COMPLIANCE,
        ROLE,
        ComplianceInput,
        ComplianceOutput,
        Budget(
            max_turns=12,
            max_tool_calls=16,
            max_input_tokens=400_000,
            max_output_tokens=48_000,
            max_seconds=480,
        ),
        model=model,
        max_output_tokens=16_000,
        skills=("compliance-analysis", "legal-citation", "legislation-retrieval"),
        tools=("search_law", "get_article"),
    )


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    state = desk.state
    this_round = Round(step.step_id, AgentId.COMPLIANCE, state.claims)
    corrections = this_round.corrections(problems_to_fix(state)) if cycle else ()
    sent_back = {f"{step.step_id}.{item.claim.key}" for item in corrections}
    affected = [
        item
        for item in state.findings.values()
        if item.author is AgentId.COMPLIANCE and not item.withdrawn and sent_back.intersection(item.claim_ids)
    ]
    cited = [item.evidence_id for entry in corrections for item in entry.claim.citations]
    evidence, _ = evidence_for(state, step, cited)
    prefix = f"{step.step_id}."
    payload = ComplianceInput(
        objective=step.objective,
        reply_language=state.request.reply_language,
        as_of=state.request.as_of,
        acts=await covered_acts(desk),
        clauses=tuple(map(ClauseView.of, desk.clauses)),
        issues=tuple(map(IssueView.of, issues_before(state, step))),
        evidence=evidence,
        corrections=corrections,
        affected_findings=tuple(_draft(item, prefix) for item in affected),
    )
    known_findings = {key for key in state.findings if key.startswith(prefix)}

    def withdrawn_claims(result: ComplianceOutput) -> list[str]:
        return [key for key in result.withdrawn if prefix + key not in known_findings]

    def check(result: ComplianceOutput) -> list[str]:
        # The tools may have found new evidence during this run, so the state is read again here.
        problems = this_round.problems(
            result.claims, withdrawn_claims(result), corrections, desk.state.evidence.keys()
        )
        claim_keys = {item.key for item in result.claims} | {
            key.removeprefix(prefix) for key in state.claims if key.startswith(prefix)
        }
        clause_ids = {clause.clause_id for clause in desk.clauses}
        keys = [item.key for item in result.findings]
        problems += [f"the key {key} is used more than once" for key in {*keys} if keys.count(key) > 1]
        problems += [f"{key} is the key of a claim and of a finding" for key in {*keys} & claim_keys]
        problems += [f"{key} is both returned and withdrawn" for key in {*keys} & {*result.withdrawn}]
        for item in result.findings:
            if unknown := sorted({*item.claim_keys} - claim_keys):
                problems.append(f"{item.key}: unknown claims {unknown}")
            if unknown := sorted({*item.clause_ids} - clause_ids):
                problems.append(f"{item.key}: unknown clauses {unknown}")
            if item.kind is FindingKind.CONFLICT_WITH_LAW and not item.clause_ids:
                problems.append(f"{item.key}: a conflict must name the clause")
        return problems

    report = await desk.ask(spec, payload, ComplianceOutput, cycle, check)
    result = report.output
    if result is None:
        return step_result(report)
    claims = this_round.claims(result.claims, withdrawn_claims(result))
    findings = (
        *(_finding(item, prefix) for item in result.findings),
        *(
            state.findings[prefix + key].model_copy(update={"withdrawn": True})
            for key in result.withdrawn
            if prefix + key in known_findings
        ),
    )
    return step_result(
        report,
        (AgentId.COMPLIANCE, ClaimsProposed(claims=claims)),
        (AgentId.COMPLIANCE, FindingsProposed(findings=findings)),
    )


def _finding(draft: LegalFinding, prefix: str) -> Finding:
    return Finding(
        finding_id=prefix + draft.key,
        author=AgentId.COMPLIANCE,
        kind=draft.kind,
        title=draft.title,
        explanation=draft.explanation,
        clause_ids=draft.clause_ids,
        claim_ids=tuple(prefix + key for key in draft.claim_keys),
    )


def _draft(finding: Finding, prefix: str) -> LegalFinding:
    return LegalFinding.model_validate(
        {
            "key": finding.finding_id.removeprefix(prefix),
            "kind": finding.kind,
            "title": finding.title,
            "explanation": finding.explanation,
            "clause_ids": finding.clause_ids,
            "claim_keys": tuple(key.removeprefix(prefix) for key in finding.claim_ids),
        }
    )
