"""The nine agents with their real settings and skills. Only the model and the law are stand-ins.

These tests cannot show that the agents are any good: that needs a real model. They show what the code
around each agent guarantees, whatever the model answers.
"""

import json
from collections.abc import Sequence
from typing import Any

import pytest

from app.agents import (
    compliance,
    contract_reviewer,
    fact_checker,
    legal_analyst,
    legal_researcher,
    legal_writer,
    orchestrator,
    risk_analyst,
)
from app.agents.base import Desk
from app.agents.drafts import ClaimDraft, Round
from app.agents.registry import WORK, load_configuration
from app.agents.retrieval import RetrievalAgent
from app.evaluation.memory import MemoryJournal
from app.harness.model import ModelRequest
from app.harness.runtime import AgentRuntime
from app.harness.steps import run_step
from app.harness.tools import ToolEngine
from app.ports import StoreUnavailable
from app.schemas.base import AgentId, Language
from app.schemas.claims import Claim, ClaimKind, StatementStatus, Support, classify
from app.schemas.contract import (
    Clause,
    Confidence,
    FindingKind,
    Obligation,
    ParsedContract,
    RiskAssessment,
    RiskLevel,
)
from app.schemas.legal import Citation
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.report import SectionKind
from app.schemas.run import Failure, Outcome
from app.schemas.state import ContractParsed, Event, PlanAccepted, StepFinished
from app.tools.law import law_tools
from tests.fakes import FakeLaw, ScriptedModel, Turn, running_session, says, uses
from tests.unit.builders import QUOTE, evidence

TOOLS = law_tools(RetrievalAgent(FakeLaw()))
SPECS, SKILLS = load_configuration("claude-opus-5-6", [tool.spec for tool in TOOLS])
E1 = evidence()
E2 = evidence(evidence_id="e2", article="40", text="1. Стороны вправе согласовать другой срок проверки.")
QUOTE_2 = "Стороны вправе согласовать другой срок проверки"


def contract(count: int = 2, text: str = "The Client pays within ten days.") -> ParsedContract:
    clauses = tuple(
        Clause(clause_id=f"k{n}", number=f"{n}", text=text, start=n * 100, end=n * 100 + 50)
        for n in range(1, count + 1)
    )
    return ParsedContract(
        document_id="d1", text_sha256="c" * 64, languages=(Language.RU,), clauses=clauses, masked=True
    )


class Office:
    """One task with its desk. ``run`` lets an agent work on its step of the standard plan."""

    def __init__(self, desk: Desk, model: ScriptedModel, journal: MemoryJournal, law: FakeLaw) -> None:
        self.desk, self.model, self.journal, self.law = desk, model, journal, law

    @classmethod
    async def open(cls, *script: Turn, document: ParsedContract | None = None, plan: bool = True) -> "Office":
        session, _, journal = await running_session()
        law, model = FakeLaw(E1, E2), ScriptedModel(*script)
        runtime = AgentRuntime(model, ToolEngine(law_tools(RetrievalAgent(law))), SKILLS)
        office = cls(Desk(session, runtime, law, document), model, journal, law)
        if document:
            clause_ids = tuple(clause.clause_id for clause in document.clauses)
            parsed = ContractParsed(document_id="d1", contract_ref="r1", clause_ids=clause_ids)
            await session.record((AgentId.CONTRACT_REVIEWER, parsed))
        if plan:
            accepted = PlanAccepted(plan=orchestrator.standard_plan(document is not None))
            await session.record((AgentId.ORCHESTRATOR, accepted))
        return office

    async def run(self, agent: AgentId, cycle: int = 0) -> StepFinished:
        plan = self.desk.state.plan
        planning = PlanStep(step_id="plan", agent=AgentId.ORCHESTRATOR, objective="plan")
        steps = plan.steps if plan else (planning,)
        step = next(step for step in steps if step.agent is agent)

        async def work(step: PlanStep, cycle: int) -> Any:
            return await WORK[agent](self.desk, SPECS[agent], step, cycle)

        return await run_step(self.desk.session, step, work, cycle)

    async def has(self, actor: AgentId, *events: Event) -> None:
        await self.desk.session.record(*((actor, event) for event in events))

    def asked(self, number: int = 0) -> dict[str, Any]:
        """The input of a model call."""
        content = self.model.requests[number].messages[0]["content"]
        assert isinstance(content, str)
        parsed: dict[str, Any] = json.loads(content)
        return parsed

    def told(self, number: int) -> str:
        """The last thing that the model was told before a call."""
        return str(self.model.requests[number].messages[-1]["content"])

    @property
    def status(self) -> dict[str, StatementStatus]:
        return classify(self.desk.state.claims.values(), self.desk.state.verifications)


# --- Drafts for scripts ------------------------------------------------------------------------------


def step(name: str, agent: AgentId, *after: str) -> orchestrator.StepDraft:
    return orchestrator.StepDraft.model_validate(
        {"step_id": name, "agent": agent, "objective": "test", "depends_on": after}
    )


def routing(*steps: orchestrator.StepDraft, kind: TaskType = TaskType.LEGAL_QUESTION) -> Any:
    return says(orchestrator.RoutingOutput(task_type=kind, reason="test", steps=steps))


GOOD_PLAN = (
    step("find", AgentId.LEGAL_RESEARCHER),
    step("think", AgentId.LEGAL_ANALYST, "find"),
    step("check", AgentId.FACT_CHECKER, "think"),
    step("write", AgentId.LEGAL_WRITER, "check"),
)

UNPREPARED = step("think", AgentId.LEGAL_ANALYST)  # an analyst who waits for no research


def issue(*evidence_ids: str) -> Any:
    draft = legal_researcher.IssueDraft(
        question="How long?", context="Invented", evidence_ids=evidence_ids, open_points=()
    )
    return says(legal_researcher.ResearchOutput(issues=(draft,)))


def draft(
    key: str,
    quote: str | None = QUOTE,
    source: str = "e1",
    kind: ClaimKind = ClaimKind.LEGAL_RULE,
    after: Sequence[str] = (),
    text: str = "",
) -> ClaimDraft:
    citations = (Citation(evidence_id=source, quote=quote),) if quote else ()
    return ClaimDraft(
        key=key, kind=kind, text=text or f"Claim {key}", citations=citations, depends_on=tuple(after)
    )


def reading(key: str, *after: str) -> ClaimDraft:
    return draft(key, quote=None, kind=ClaimKind.INTERPRETATION, after=after)


def analysis(*claims: ClaimDraft, withdrawn: tuple[str, ...] = ()) -> Any:
    return says(legal_analyst.AnalysisOutput(claims=claims, withdrawn=withdrawn))


def verdicts(**supports: Support | tuple[Support, tuple[str, ...]]) -> Any:
    """Verdicts for claims of step s2, or s3 in a contract: ``c1=Support.SUPPORTED``."""
    found = []
    for key, value in supports.items():
        support, conflicts = value if isinstance(value, tuple) else (value, ())
        claim_id = key.replace("_", ".") if "_" in key else f"s2.{key}"
        found.append(
            fact_checker.VerdictDraft(
                claim_id=claim_id, support=support, reason=f"Reason for {key}", conflicts_with=conflicts
            )
        )
    return says(fact_checker.CheckOutput(verdicts=tuple(found)))


YES, NO, PARTLY = Support.SUPPORTED, Support.UNSUPPORTED, Support.PARTIAL


# --- Configuration -----------------------------------------------------------------------------------


def test_all_nine_agents_are_configured_and_only_retrieval_works_without_a_model() -> None:
    assert SPECS.keys() == set(AgentId)
    assert [agent_id for agent_id, spec in SPECS.items() if spec.model is None] == [AgentId.RETRIEVAL]
    assert all(tool.spec.side_effect.value == "read" for tool in TOOLS)


def test_every_agent_whose_words_the_user_can_read_knows_the_language_of_the_answer() -> None:
    inside = {AgentId.ORCHESTRATOR, AgentId.LEGAL_RESEARCHER, AgentId.RETRIEVAL}
    told = {key for key, spec in SPECS.items() if "reply_language" in spec.input_model.model_fields}
    assert told == set(AgentId) - inside


def test_a_configuration_with_a_mistake_does_not_start() -> None:
    with pytest.raises(SystemExit, match="unknown tool get_article"):
        load_configuration("claude-opus-5-6", [])


# --- Orchestrator ------------------------------------------------------------------------------------


async def test_a_valid_plan_is_accepted_and_its_steps_get_our_names() -> None:
    office = await Office.open(routing(*GOOD_PLAN), plan=False)
    done = await office.run(AgentId.ORCHESTRATOR)
    plan = office.desk.state.plan
    assert done.outcome is Outcome.COMPLETED
    assert plan is not None
    assert [(item.step_id, item.agent.value, item.depends_on) for item in plan.steps] == [
        ("s1", "legal_researcher", ()),
        ("s2", "legal_analyst", ("s1",)),
        ("s3", "fact_checker", ("s2",)),
        ("s4", "legal_writer", ("s3",)),
    ]


async def test_a_bad_plan_goes_back_once_and_then_the_standard_plan_is_used() -> None:
    without_check = routing(GOOD_PLAN[0], GOOD_PLAN[1], step("write", AgentId.LEGAL_WRITER, "think"))
    office = await Office.open(without_check, routing(*GOOD_PLAN), plan=False)
    assert (await office.run(AgentId.ORCHESTRATOR)).outcome is Outcome.COMPLETED
    assert "exactly one fact checking step" in office.told(1)

    office = await Office.open(without_check, without_check, plan=False)
    done = await office.run(AgentId.ORCHESTRATOR)
    assert (done.outcome, done.failure) == (Outcome.FAILED, Failure.INVALID_OUTPUT)
    assert office.desk.state.plan == orchestrator.standard_plan(is_contract=False)


@pytest.mark.parametrize("is_contract", [False, True])
def test_the_standard_plans_follow_the_rules(is_contract: bool) -> None:
    plan = orchestrator.standard_plan(is_contract)
    assert orchestrator.plan_problems(plan, is_contract) == []
    assert orchestrator.plan_problems(plan, not is_contract) == [
        "the type must be contract_review if a document was uploaded, and only then"
    ]


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        ((UNPREPARED, *GOOD_PLAN[2:]), "needs the legal_researcher"),
        (
            (
                GOOD_PLAN[0],
                UNPREPARED,
                GOOD_PLAN[2],
                step("write", AgentId.LEGAL_WRITER, "check", "find"),
            ),
            "step think (legal_analyst) must come after a legal_researcher step",
        ),
        (
            (
                *GOOD_PLAN[:3],
                step("review", AgentId.CONTRACT_REVIEWER),
                step("write", AgentId.LEGAL_WRITER, "check", "review"),
            ),
            "without a document there is no work for the contract_reviewer",
        ),
    ],
)
def test_a_plan_needs_the_right_specialists(steps: tuple[orchestrator.StepDraft, ...], problem: str) -> None:
    result = orchestrator.RoutingOutput(task_type=TaskType.LEGAL_QUESTION, reason="test", steps=steps)
    assert problem in " ".join(orchestrator.draft_problems(result, is_contract=False))


def test_a_contract_is_reviewed_exactly_once() -> None:
    plan = orchestrator.standard_plan(is_contract=True)
    again = PlanStep(step_id="s7", agent=AgentId.CONTRACT_REVIEWER, objective="again")
    last = plan.steps[-1].model_copy(update={"depends_on": ("s1", "s2", "s3", "s4", "s5", "s7")})
    twice = ExecutionPlan(task_type=TaskType.CONTRACT_REVIEW, steps=(*plan.steps[:-1], again, last))
    assert orchestrator.plan_problems(twice, True) == ["the contract_reviewer appears 2 times"]


# --- Legal Researcher and Retrieval Agent ------------------------------------------------------------


async def test_the_researcher_finds_evidence_through_the_retrieval_agent() -> None:
    search = {"text": "срок проверки", "languages": ["rus"], "act_id": None, "limit": 5}
    lookup = {"act_id": "T0000000001", "article": "40", "language": "rus"}
    office = await Office.open(
        uses(("search_law", search), ("get_article", lookup)), issue("e1", "ghost"), issue("e1", "e2")
    )
    await office.run(AgentId.LEGAL_RESEARCHER)

    state = office.desk.state
    assert "['ghost'] are not IDs that your tools returned" in office.told(2)
    assert state.evidence.keys() == {"e1", "e2"}
    assert state.issues["s1.i1"].evidence_ids == ("e1", "e2")
    messages = [(item.sender.value, item.recipient.value, item.body.kind) for item in office.journal.messages]
    assert messages.count(("legal_researcher", "retrieval", "retrieval_query")) == 2
    assert messages.count(("retrieval", "legal_researcher", "run_result")) == 2
    searches = [span for span in office.journal.spans if span.agent is AgentId.RETRIEVAL]
    calls = office.journal.of_kind("tool_call")
    assert [span.parent_id for span in searches] == [call.span_id for call in calls]


async def test_the_date_of_a_search_comes_from_the_task() -> None:
    lookup = {"act_id": "T0000000001", "article": "40", "language": "rus"}
    office = await Office.open(uses(("get_article", lookup)), issue())
    await office.run(AgentId.LEGAL_RESEARCHER)
    assert office.law.asked == [("T0000000001", "40", Language.RU, office.desk.state.request.as_of)]
    schema = office.model.requests[0].tools[0]["input_schema"]
    assert "as_of" not in json.dumps(schema)


async def test_a_search_result_shows_no_link_and_an_empty_one_proves_nothing() -> None:
    search = {"text": "срок проверки", "languages": ["rus"], "act_id": None, "limit": 1}
    lookup = {"act_id": "T0000000001", "article": "999", "language": "rus"}
    office = await Office.open(uses(("search_law", search), ("get_article", lookup)), issue())
    await office.run(AgentId.LEGAL_RESEARCHER)
    answers = office.told(1)
    assert '"evidence_id":"e1"' in answers.replace("\\", "")
    assert "example.org" not in answers
    assert "a" * 64 not in answers
    assert "Our copy has no such article for this date" in answers


async def test_a_search_that_is_down_is_an_error_and_not_an_empty_result() -> None:
    search = {"text": "срок проверки", "languages": ["rus"], "act_id": None, "limit": 5}
    office = await Office.open(uses(("search_law", search)), issue())
    office.law.fails = StoreUnavailable()
    await office.run(AgentId.LEGAL_RESEARCHER)
    answer = office.told(1)
    assert "The search is not available right now." in answer
    assert "'is_error': True" in answer


# --- Legal Analyst -----------------------------------------------------------------------------------


async def analysed(*script: Turn, document: ParsedContract | None = None) -> Office:
    """A task in which the researcher has finished."""
    search = {"text": "срок", "languages": ["rus"], "act_id": None, "limit": 5}
    office = await Office.open(uses(("search_law", search)), issue("e1", "e2"), *script, document=document)
    await office.run(AgentId.LEGAL_RESEARCHER)
    return office


async def test_the_analyst_reads_the_articles_and_code_names_its_claims() -> None:
    office = await analysed(analysis(draft("c1"), reading("c2", "c1")))
    await office.run(AgentId.LEGAL_ANALYST)
    payload = office.asked(2)
    assert [item["evidence_id"] for item in payload["evidence"]] == ["e1", "e2"]
    assert payload["evidence"][0]["in_force"] == "in_force"
    claims = office.desk.state.claims
    assert [(key, claim.revision, claim.depends_on) for key, claim in claims.items()] == [
        ("s2.c1", 1, ()),
        ("s2.c2", 1, ("s2.c1",)),
    ]
    assert set(office.status.values()) == {StatementStatus.UNCONFIRMED}, "nothing is verified yet"


@pytest.mark.parametrize(
    ("drafts", "withdrawn", "problem"),
    [
        ([draft("c2"), draft("c2")], (), "the key c2 is used more than once"),
        ([draft("c2", source="e9")], (), "c2: unknown evidence IDs ['e9']"),
        ([draft("c2", quote=None)], (), "a legal rule needs at least one citation"),
        ([reading("c2", "c9")], (), "claims depend on unknown claims: ['c9']"),
        ([reading("c2", "c3"), reading("c3", "c2")], (), "in a circle"),
        ([draft("c1")], ("c1",), "c1 is both returned and withdrawn"),
        ([draft("c2")], ("c7",), "c7 cannot be withdrawn: there is no such claim"),
        ([draft("c2")], (), "c1 was sent back: correct it or withdraw it"),
    ],
)
def test_claims_with_broken_links_are_not_accepted(
    drafts: list[ClaimDraft], withdrawn: tuple[str, ...], problem: str
) -> None:
    first = Round("s2", AgentId.LEGAL_ANALYST, {})
    known = {claim.claim_id: claim for claim in first.claims([draft("c1")])}
    second = Round("s2", AgentId.LEGAL_ANALYST, known)
    sent_back = second.corrections({"s2.c1": "wrong", "s9.c1": "belongs to another step"})
    assert [item.claim.key for item in sent_back] == ["c1"]
    corrections = sent_back if problem.startswith("c1 was sent back") else ()
    assert any(problem in item for item in second.problems(drafts, withdrawn, corrections, {"e1", "e2"}))


async def test_a_second_round_corrects_or_withdraws_what_was_sent_back() -> None:
    office = await analysed(
        analysis(draft("c1", quote="Срок проверки не превышает 9 месяцев"), draft("c2"), reading("c3", "c2")),
        verdicts(c2=PARTLY, c3=YES),
        analysis(draft("c1")),  # says nothing about c2, although it was sent back
        analysis(draft("c1", text="Corrected"), withdrawn=("c2",)),
    )
    for agent in (AgentId.LEGAL_ANALYST, AgentId.FACT_CHECKER):
        await office.run(agent)
    assert office.status["s2.c1"] is StatementStatus.REJECTED, "the number in the quote was changed"
    assert office.status["s2.c2"] is StatementStatus.UNCONFIRMED

    await office.run(AgentId.LEGAL_ANALYST, cycle=1)
    sent_back = {item["claim"]["key"]: item["problem"] for item in office.asked(4)["corrections"]}
    assert sent_back == {
        "c1": "these words are not in e1: Срок проверки не превышает 9 месяцев",
        "c2": "partial: Reason for c2",
    }
    assert "c2 was sent back: correct it or withdraw it" in office.told(5)
    claims = office.desk.state.claims
    assert (claims["s2.c1"].revision, claims["s2.c1"].text) == (2, "Corrected")
    assert claims["s2.c2"].withdrawn
    assert office.status["s2.c3"] is StatementStatus.REJECTED, "its basis is gone"
    assert "Skill: legal-citation" in office.model.requests[4].system


# --- Fact Checker ------------------------------------------------------------------------------------


async def test_an_invented_quote_is_caught_by_code_and_never_reaches_the_model() -> None:
    office = await analysed(analysis(draft("c1", quote="Срок проверки не превышает 9 месяцев")))
    await office.run(AgentId.LEGAL_ANALYST)
    done = await office.run(AgentId.FACT_CHECKER)
    assert office.status == {"s2.c1": StatementStatus.REJECTED}
    assert done.usage.turns == 0
    assert office.model.left == 0


async def test_the_checker_learns_neither_the_author_nor_the_history() -> None:
    office = await analysed(analysis(draft("c1")), verdicts(c1=YES))
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    payload = json.dumps(office.asked(3))
    assert "legal_analyst" not in payload
    assert "revision" not in payload
    assert "objective" not in payload
    assert office.status == {"s2.c1": StatementStatus.VERIFIED_FACT}


async def test_every_claim_gets_exactly_one_verdict() -> None:
    office = await analysed(
        analysis(draft("c1"), draft("c2", QUOTE_2, "e2")),
        verdicts(c1=YES),
        verdicts(c1=YES, c2=YES, c9=YES),
        verdicts(c1=(YES, ("s2.c1",)), c2=YES),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    done = await office.run(AgentId.FACT_CHECKER)
    assert "claim s2.c2 has no verdict" in office.told(4)
    assert "s2.c9 is not one of the claims to check" in office.told(5)
    assert done.failure is Failure.INVALID_OUTPUT
    assert set(office.status.values()) == {StatementStatus.UNCONFIRMED}, "a failed check proves nothing"


async def test_a_conflict_counts_for_both_claims_and_is_checked_again_when_one_changes() -> None:
    office = await analysed(
        analysis(draft("c1"), draft("c2", QUOTE_2, "e2"), draft("c3")),
        verdicts(c1=(YES, ("s2.c2",)), c2=YES, c3=YES),
        analysis(draft("c1", text="Narrower"), withdrawn=()),
        analysis(draft("c1", text="Narrower"), draft("c2", QUOTE_2, "e2", text="Also narrower")),
        verdicts(c1=YES, c2=YES),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    assert office.status == {
        "s2.c1": StatementStatus.UNCONFIRMED,
        "s2.c2": StatementStatus.UNCONFIRMED,
        "s2.c3": StatementStatus.VERIFIED_FACT,
    }
    assert fact_checker.problems_to_fix(office.desk.state).keys() == {"s2.c1", "s2.c2"}

    await office.run(AgentId.LEGAL_ANALYST, cycle=1)
    await office.run(AgentId.FACT_CHECKER, cycle=1)
    payload = office.asked(6)
    assert [item["claim_id"] for item in payload["claims"]] == ["s2.c1", "s2.c2"]
    assert [item["claim_id"] for item in payload["other_claims"]] == ["s2.c3"]
    assert set(office.status.values()) == {StatementStatus.VERIFIED_FACT}


async def test_a_conclusion_is_checked_again_when_its_basis_changes() -> None:
    office = await analysed(
        analysis(draft("c1"), reading("c2", "c1")),
        verdicts(c1=PARTLY, c2=YES),
        analysis(draft("c1", text="Now with its condition")),
        verdicts(c1=YES, c2=NO),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    assert "c2" not in str(fact_checker.problems_to_fix(office.desk.state))
    await office.run(AgentId.LEGAL_ANALYST, cycle=1)
    between = office.status["s2.c2"]
    assert between is StatementStatus.UNCONFIRMED, "the old verdict no longer counts"
    await office.run(AgentId.FACT_CHECKER, cycle=1)
    assert office.status["s2.c2"] is StatementStatus.REJECTED


async def test_a_conflict_with_an_earlier_claim_also_removes_its_certainty() -> None:
    office = await analysed(
        analysis(draft("c1"), draft("c2", QUOTE_2, "e2")),
        verdicts(c1=YES, c2=PARTLY),
        analysis(draft("c2", QUOTE_2, "e2", text="Corrected")),
        verdicts(c2=(YES, ("s2.c1",))),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    assert office.status["s2.c1"] is StatementStatus.VERIFIED_FACT
    await office.run(AgentId.LEGAL_ANALYST, cycle=1)
    await office.run(AgentId.FACT_CHECKER, cycle=1)
    assert set(office.status.values()) == {StatementStatus.UNCONFIRMED}


# --- Contract Reviewer -------------------------------------------------------------------------------


def reviews(*clause_ids: str, about: tuple[str, ...] = ()) -> Any:
    """A review for each clause, and one finding about the clauses in ``about``."""
    duty = Obligation(party="Client", duty="pay", deadline="ten days")
    found = [
        contract_reviewer.WordingFinding(
            kind=FindingKind.AMBIGUOUS, title="Unclear", explanation="Test", clause_ids=about
        )
        for _ in range(1 if about else 0)
    ]
    result = contract_reviewer.ReviewOutput(
        reviews=tuple(
            contract_reviewer.ClauseReviewDraft(clause_id=key, summary="Test", obligations=(duty,))
            for key in clause_ids
        ),
        findings=tuple(found),
    )
    return says(result)


async def test_no_clause_can_be_skipped() -> None:
    office = await Office.open(
        reviews("k1"), reviews("k1", "k2", "k2"), reviews("k1", "k2", about=("k2",)), document=contract()
    )
    await office.run(AgentId.CONTRACT_REVIEWER)
    assert "clause k2 has no review" in office.told(1)
    assert "clause k2 has 2 reviews" in office.told(2)
    state = office.desk.state
    assert state.unreviewed_clauses == ()
    assert state.clause_reviews["k1"].finding_ids == ()
    assert state.clause_reviews["k2"].finding_ids == ("s1.f1",)


async def test_a_long_contract_is_reviewed_in_parts_and_a_failed_part_stays_visible() -> None:
    size = contract_reviewer.MAX_PART_CLAUSES

    def review(request: ModelRequest) -> Any:
        content = request.messages[0]["content"]
        assert isinstance(content, str)
        given = json.loads(content)
        keys = [clause["clause_id"] for clause in given["clauses"]]
        assert len(keys) + len(given["other_clauses"]) == 2 * size + 1
        return says("", stop="refusal") if f"k{size + 1}" in keys else reviews(*keys, about=(keys[0],))

    office = await Office.open(review, review, review, document=contract(2 * size + 1))
    done = await office.run(AgentId.CONTRACT_REVIEWER)
    state = office.desk.state
    assert (done.outcome, done.failure, done.usage.turns) == (Outcome.FAILED, Failure.REFUSED, 3)
    assert state.unreviewed_clauses == tuple(f"k{n}" for n in range(size + 1, 2 * size + 1))
    assert [(key, item.clause_ids) for key, item in state.findings.items()] == [
        ("s1.f1", ("k1",)),
        ("s1.f2", (f"k{2 * size + 1}",)),
    ]


def test_parts_respect_the_size_of_the_text() -> None:
    long = "x" * (contract_reviewer.MAX_PART_CHARS // 2 + 1)
    parts = contract_reviewer.parts(contract(3, long).clauses)
    assert [[clause.clause_id for clause in part] for part in parts] == [["k1"], ["k2"], ["k3"]]
    assert contract_reviewer.parts([]) == []


# --- Compliance Agent --------------------------------------------------------------------------------


def finding(key: str, *claims: str, clauses: tuple[str, ...] = ("k1",)) -> compliance.LegalFinding:
    return compliance.LegalFinding(
        key=key,
        kind=FindingKind.CONFLICT_WITH_LAW,
        title=f"Finding {key}",
        explanation="Test",
        clause_ids=clauses,
        claim_keys=claims,
    )


def compared(
    claims: Sequence[ClaimDraft], findings: Sequence[compliance.LegalFinding], *withdrawn: str
) -> Any:
    return says(
        compliance.ComplianceOutput(claims=tuple(claims), findings=tuple(findings), withdrawn=withdrawn)
    )


async def compliance_office(*script: Turn) -> Office:
    search = {"text": "срок", "languages": ["rus"], "act_id": None, "limit": 5}
    office = await Office.open(uses(("search_law", search)), issue("e1", "e2"), *script, document=contract())
    await office.run(AgentId.LEGAL_RESEARCHER)
    return office


async def test_every_legal_finding_rests_on_a_claim_and_names_its_clause() -> None:
    office = await compliance_office(
        compared([draft("c1")], [finding("f1", "c9", clauses=()), finding("c1", "c1", clauses=("k9",))]),
        compared([draft("c1")], [finding("f1", "c1")]),
    )
    await office.run(AgentId.COMPLIANCE)
    complaint = office.told(3)
    for problem in (
        "f1: unknown claims ['c9']",
        "f1: a conflict must name the clause",
        "c1 is the key of a claim and of a finding",
        "c1: unknown clauses ['k9']",
    ):
        assert problem in complaint
    recorded = office.desk.state.findings["s3.f1"]
    assert (recorded.claim_ids, recorded.clause_ids) == (("s3.c1",), ("k1",))


async def test_a_finding_falls_with_its_legal_basis() -> None:
    office = await compliance_office(
        compared([draft("c1"), draft("c2", QUOTE_2, "e2")], [finding("f1", "c1"), finding("f2", "c2")]),
        verdicts(s3_c1=NO, s3_c2=YES),
        compared([draft("c1", text="Corrected")], [], "f1"),
        verdicts(s3_c1=YES),
    )
    await office.run(AgentId.COMPLIANCE)
    await office.run(AgentId.FACT_CHECKER)
    assert [item.finding_id for item in risk_analyst.findings_to_rate(office.desk.state)] == ["s3.f2"]

    await office.run(AgentId.COMPLIANCE, cycle=1)
    assert [item["key"] for item in office.asked(4)["affected_findings"]] == ["f1"]
    await office.run(AgentId.FACT_CHECKER, cycle=1)
    assert office.desk.state.findings["s3.f1"].withdrawn
    assert [item.finding_id for item in risk_analyst.findings_to_rate(office.desk.state)] == ["s3.f2"]


# --- Risk Analyst ------------------------------------------------------------------------------------


def risk(finding_id: str, level: RiskLevel = RiskLevel.MEDIUM) -> RiskAssessment:
    return RiskAssessment(
        finding_id=finding_id,
        level=level,
        confidence=Confidence.MEDIUM,
        confidence_reason="Test",
        consequence="Test",
        lawyer_question="Is the clause void?" if level is RiskLevel.HIGH else None,
    )


async def test_each_finding_is_rated_once_and_a_serious_risk_needs_a_question_for_a_lawyer() -> None:
    no_question = risk("s1.f1", RiskLevel.HIGH).model_dump(mode="json") | {"lawyer_question": None}
    office = await Office.open(
        reviews("k1", "k2", about=("k1",)),
        says(json.dumps({"risks": [no_question]})),
        says(risk_analyst.RiskOutput(risks=(risk("s1.f1"), risk("s1.f1"), risk("s1.f7")))),
        says(risk_analyst.RiskOutput(risks=(risk("s1.f1", RiskLevel.HIGH),))),
        document=contract(),
    )
    await office.run(AgentId.CONTRACT_REVIEWER)
    await office.run(AgentId.RISK_ANALYST)
    assert "must say what a lawyer should review" in office.told(2)
    assert "finding s1.f1 is rated 2 times" in office.told(3)
    assert "s1.f7 is not one of the findings" in office.told(3)
    assert office.desk.state.risks["s1.f1"].level is RiskLevel.HIGH


async def test_a_finding_cannot_stay_unrated() -> None:
    office = await Office.open(
        reviews("k1", "k2", about=("k1",)),
        says(risk_analyst.RiskOutput(risks=())),
        says(risk_analyst.RiskOutput(risks=(risk("s1.f1"),))),
        document=contract(),
    )
    await office.run(AgentId.CONTRACT_REVIEWER)
    await office.run(AgentId.RISK_ANALYST)
    assert "finding s1.f1 is not rated" in office.told(2)


async def test_without_findings_no_model_is_asked_to_rate_them() -> None:
    office = await Office.open(reviews("k1", "k2"), document=contract())
    await office.run(AgentId.CONTRACT_REVIEWER)
    assert (await office.run(AgentId.RISK_ANALYST)).outcome is Outcome.COMPLETED
    assert office.model.left == 0


# --- Legal Writer ------------------------------------------------------------------------------------


def written(text: str, *claim_ids: str) -> Any:
    block = legal_writer.BlockDraft(text=text, claim_ids=claim_ids, finding_ids=())
    section = legal_writer.SectionDraft(kind=SectionKind.ANSWER, blocks=(block,))
    return says(legal_writer.WritingOutput(sections=(section,)))


async def test_the_writer_never_sees_a_rejected_claim_and_cannot_add_an_article() -> None:
    office = await analysed(
        analysis(draft("c1"), draft("c2", QUOTE_2, "e2")),
        verdicts(c1=YES, c2=NO),
        written("По статье 77 срок другой.", "s2.c1", "s2.c2"),
        written("По статье 36 срок короче.", "s2.c1"),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    assert office.desk.state.plan
    report = await legal_writer.write(
        office.desk, SPECS[AgentId.LEGAL_WRITER], office.desk.state.plan.steps[-1], 0
    )
    assert [item["claim_id"] for item in office.asked(4)["claims"]] == ["s2.c1"]
    complaint = office.told(5)
    assert "uses rejected claim s2.c2" in complaint
    assert "mentions article 77, which none of its claims cites" in complaint
    assert report.outcome is Outcome.COMPLETED


async def test_the_writer_is_told_why_something_is_not_confirmed() -> None:
    office = await analysed(
        analysis(draft("c1"), draft("c2", QUOTE_2, "e2"), reading("c3", "c1")),
        verdicts(c1=(PARTLY, ("s2.c2",)), c2=YES, c3=YES),
    )
    await office.run(AgentId.LEGAL_ANALYST)
    await office.run(AgentId.FACT_CHECKER)
    state = office.desk.state
    assert legal_writer.doubt(state, "s2.c1") == "Reason for c1; another claim says the opposite: Claim c2"
    assert legal_writer.doubt(state, "s2.c2") == "another claim says the opposite: Claim c1"
    assert legal_writer.doubt(state, "s2.c3") == "it builds on a claim that is not confirmed"


def test_an_unchecked_claim_is_described_as_unchecked() -> None:
    claims: tuple[Claim, ...] = Round("s2", AgentId.LEGAL_ANALYST, {}).claims([draft("c1")])
    assert classify(claims, {}) == {"s2.c1": StatementStatus.UNCONFIRMED}
