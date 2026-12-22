"""The Fact Checker: is the quote real, is the text in force, and does it support the claim?

Code answers the first two questions, and a claim with an invented quote never reaches the model. The model
answers the third. It sees the claim and the article, but not who wrote the claim or why.
"""

from collections.abc import Iterable, Mapping
from datetime import date

from app.agents.base import Desk, model_agent
from app.agents.views import EvidenceView, evidence_views
from app.harness.contracts import AgentSpec
from app.harness.runtime import RunReport
from app.harness.steps import StepResult
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.claims import FABRICATED, Claim, ClaimKind, ClaimVerification, Support, is_current
from app.schemas.legal import Citation, CitationCheck, CitationProblem, check_citation
from app.schemas.plan import PlanStep
from app.schemas.run import NO_USAGE, Budget, Outcome
from app.schemas.state import ClaimsVerified, TaskState

CHECKED_KINDS = frozenset({ClaimKind.LEGAL_RULE, ClaimKind.INTERPRETATION})

ROLE = """\
You are the Fact Checker. You decide independently whether the cited provisions support each claim. You did \
not write the claims, and you are not told who did. A claim that you wrongly accept reaches the user as a \
verified fact, so doubt counts against the claim.

Give one verdict for every entry in "claims". "other_claims" were checked before. Give no verdict on them, \
but name them in "conflicts_with" if one of them cannot be true together with a claim that you check."""


class Premise(Schema):
    kind: ClaimKind
    text: NonEmpty


class ClaimToCheck(Schema):
    claim_id: NonEmpty
    kind: ClaimKind
    text: NonEmpty
    citations: tuple[Citation, ...]
    builds_on: tuple[Premise, ...]


class OtherClaim(Schema):
    claim_id: NonEmpty
    text: NonEmpty


class CheckInput(Schema):
    reply_language: Language
    as_of: date
    claims: tuple[ClaimToCheck, ...]
    other_claims: tuple[OtherClaim, ...]
    evidence: tuple[EvidenceView, ...]


class VerdictDraft(Schema):
    claim_id: NonEmpty
    support: Support
    reason: NonEmpty
    conflicts_with: tuple[NonEmpty, ...]


class CheckOutput(Schema):
    verdicts: tuple[VerdictDraft, ...]


def spec(model: str) -> AgentSpec:
    return model_agent(
        AgentId.FACT_CHECKER,
        ROLE,
        CheckInput,
        CheckOutput,
        Budget(
            max_turns=8, max_tool_calls=8, max_input_tokens=250_000, max_output_tokens=36_000, max_seconds=300
        ),
        model=model,
        max_output_tokens=12_000,
        skills=("article-verification", "uncertainty-assessment"),
        tools=("get_article",),
    )


async def work(desk: Desk, spec: AgentSpec, step: PlanStep, cycle: int) -> StepResult:
    state = desk.state
    waiting = claims_to_check(state)
    checks = {
        claim.claim_id: tuple(
            check_citation(item, state.evidence, state.request.as_of) for item in claim.citations
        )
        for claim in waiting
    }
    sound = [claim for claim in waiting if not _is_fabricated(checks[claim.claim_id])]
    report: RunReport[CheckOutput] | None = None
    if sound:
        others = [
            claim
            for claim in state.claims.values()
            if claim.kind in CHECKED_KINDS and not claim.withdrawn and claim not in waiting
        ]
        payload = _input(state, sound, others)
        report = await desk.ask(
            spec, payload, CheckOutput, cycle, lambda result: _check(result, sound, others)
        )
    drafts = {item.claim_id: item for item in report.output.verdicts} if report and report.output else {}
    verifications = _merge(state, waiting, checks, drafts)
    return StepResult(
        outcome=report.outcome if report else Outcome.COMPLETED,
        usage=report.usage if report else NO_USAGE,
        failure=report.failure if report else None,
        events=((AgentId.FACT_CHECKER, ClaimsVerified(verifications=verifications)),),
    )


def claims_to_check(state: TaskState) -> tuple[Claim, ...]:
    """Claims about the law without a verdict on their present wording."""
    return tuple(
        claim
        for key, claim in state.claims.items()
        if claim.kind in CHECKED_KINDS
        and not claim.withdrawn
        and not is_current(claim, state.verifications.get(key), state.claims)
    )


def _is_fabricated(checks: Iterable[CitationCheck]) -> bool:
    return any(FABRICATED.intersection(check.problems) for check in checks)


def _input(state: TaskState, claims: Iterable[Claim], others: Iterable[Claim]) -> CheckInput:
    parents = {claim.claim_id: [state.claims[key] for key in claim.depends_on] for claim in claims}
    # The articles behind a premise are needed too: an interpretation may cite nothing itself.
    cited = [
        citation.evidence_id
        for claim in claims
        for source in (claim, *parents[claim.claim_id])
        for citation in source.citations
        if citation.evidence_id in state.evidence
    ]
    evidence, _ = evidence_views(state.evidence, cited, state.request.as_of)
    return CheckInput(
        reply_language=state.request.reply_language,
        as_of=state.request.as_of,
        claims=tuple(
            ClaimToCheck(
                claim_id=claim.claim_id,
                kind=claim.kind,
                text=claim.text,
                citations=claim.citations,
                builds_on=tuple(Premise(kind=item.kind, text=item.text) for item in parents[claim.claim_id]),
            )
            for claim in claims
        ),
        other_claims=tuple(OtherClaim(claim_id=claim.claim_id, text=claim.text) for claim in others),
        evidence=evidence,
    )


def _check(result: CheckOutput, claims: Iterable[Claim], others: Iterable[Claim]) -> list[str]:
    expected = [claim.claim_id for claim in claims]
    given = [item.claim_id for item in result.verdicts]
    problems = [f"claim {key} has no verdict" for key in expected if key not in given]
    problems += [f"claim {key} has {given.count(key)} verdicts" for key in expected if given.count(key) > 1]
    problems += [f"{key} is not one of the claims to check" for key in sorted({*given} - {*expected})]
    known = {*expected, *(claim.claim_id for claim in others)}
    for item in result.verdicts:
        unknown = sorted({*item.conflicts_with} - (known - {item.claim_id}))
        if unknown:
            problems.append(f"{item.claim_id}: it cannot conflict with {unknown}")
    return problems


def _merge(
    state: TaskState,
    claims: Iterable[Claim],
    checks: Mapping[str, tuple[CitationCheck, ...]],
    drafts: Mapping[str, VerdictDraft],
) -> tuple[ClaimVerification, ...]:
    """Join what code and the model found. A conflict is recorded on both sides, whoever named it."""
    pairs = {(key, other) for key, draft in drafts.items() for other in draft.conflicts_with}
    conflicts: dict[str, set[str]] = {}
    for one, other in pairs | {(other, one) for one, other in pairs}:
        conflicts.setdefault(one, set()).add(other)

    found: dict[str, ClaimVerification] = {}
    for claim in claims:
        key = claim.claim_id
        draft = drafts.get(key)
        if draft:
            support, reason = draft.support, draft.reason
        elif _is_fabricated(checks[key]):
            support, reason = None, "Code could not find the quote or the source."
        else:
            support, reason = None, "The check of the meaning did not finish."
        found[key] = ClaimVerification(
            claim_id=key, revision=claim.revision, citation_checks=checks[key], support=support, reason=reason
        )
    for key in conflicts.keys() - found.keys():
        found[key] = state.verifications[key]
    return tuple(
        verdict.model_copy(
            update={
                "conflicts_with": tuple(sorted(conflicts.get(key, ()))),
                "basis": {
                    other: state.claims[other].revision
                    for other in (*state.claims[key].depends_on, *sorted(conflicts.get(key, ())))
                },
            }
        )
        for key, verdict in found.items()
    )


# --- What goes back to the authors ------------------------------------------------------------------

_FIXABLE = {
    CitationProblem.UNKNOWN_EVIDENCE: "the evidence ID {id} does not exist",
    CitationProblem.QUOTE_NOT_FOUND: "these words are not in {id}: {quote}",
    CitationProblem.UNOFFICIAL_LANGUAGE: "{id} is an unofficial translation; quote the Kazakh or Russian",
}


def problems_to_fix(state: TaskState) -> dict[str, str]:
    """Claims that their authors can improve, with the reason for each.

    Doubt about the edition of a law is not among them: the author cannot change what the source says.
    """
    found: dict[str, str] = {}
    for key, claim in state.claims.items():
        if claim.withdrawn or claim.kind not in CHECKED_KINDS:
            continue
        reasons = [
            f"it builds on {parent}, which was withdrawn"
            for parent in claim.depends_on
            if state.claims[parent].withdrawn
        ]
        verdict = state.verifications.get(key)
        if verdict is not None and is_current(claim, verdict, state.claims):
            reasons += [
                _FIXABLE[problem].format(id=check.citation.evidence_id, quote=check.citation.quote)
                for check in verdict.citation_checks
                for problem in check.problems
                if problem in _FIXABLE
            ]
            if verdict.support not in (None, Support.SUPPORTED):
                reasons.append(f"{verdict.support}: {verdict.reason}")
            reasons += [
                f"it cannot be true together with this claim: {state.claims[other].text}"
                for other in verdict.conflicts_with
            ]
        if reasons:
            found[key] = "; ".join(reasons)
    return found
