"""The measurements that need a language model, with a stand-in for it.

The numbers here say nothing about a real model. They show that good work and bad work get different numbers,
that a broken service is not counted as either, and that nobody spends more than they allowed.
"""

import asyncio
from collections.abc import Callable, Sequence
from itertools import cycle
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.agents import contract_reviewer, fact_checker, risk_analyst
from app.agents.registry import load_configuration
from app.agents.retrieval import RetrievalAgent
from app.evaluation import with_model
from app.evaluation.adversarial import read_marks
from app.evaluation.layouts import Sample, load_samples
from app.evaluation.money import NoMoneyLeft, Purse
from app.evaluation.results import Result
from app.evaluation.with_model import (
    Lab,
    RoutingCase,
    Sentence,
    measure_answers,
    measure_fact_checker,
    measure_ratings,
    measure_reviews,
    measure_routing,
    not_measured,
    read_findings,
    read_routing,
)
from app.harness.model import ModelCallFailed, ModelClient
from app.harness.runtime import AgentRuntime
from app.harness.tools import ToolEngine
from app.orchestration.workflow import Specialists
from app.schemas.base import AgentId, Language
from app.schemas.claims import Support
from app.schemas.contract import (
    Clause,
    Confidence,
    Finding,
    FindingKind,
    ParsedContract,
    RiskAssessment,
    RiskLevel,
)
from app.schemas.plan import TaskType
from app.schemas.run import Budget, Failure, Usage
from app.schemas.state import TaskRequest, TaskState
from app.tools.law import law_tools
from tests.fakes import FakeLaw, ScriptedModel, says
from tests.obedient import Obedient
from tests.understudy import Given, Understudy
from tests.unit.builders import TODAY, evidence
from tests.unit.test_agents import E1, E2
from tests.unit.test_measurements import case

DATASETS = Path(__file__).parents[3] / "datasets"
CONTRACTS = DATASETS / "adversarial" / "contracts"
RU, KZ, EN = Language.RU, Language.KZ, Language.EN


class Careful(Understudy):
    """Accepts only what stands in the quote, word for word. A test can give it other ways to work."""

    def __init__(self, **ways: Callable[[Given], BaseModel]) -> None:
        super().__init__()
        self._roles |= {"verdicts": _reads_the_quote, **ways}


def _reads_the_quote(given: Given) -> BaseModel:
    return _verdicts(given, lambda claim: claim["text"] in [item["quote"] for item in claim["citations"]])


def _trusts_everybody(given: Given) -> BaseModel:
    return _verdicts(given, lambda _: True)


def _doubts_everything(given: Given) -> BaseModel:
    return _verdicts(given, lambda _: False)


def _verdicts(given: Given, agrees: Callable[[Given], bool]) -> BaseModel:
    return fact_checker.CheckOutput(
        verdicts=tuple(
            fact_checker.VerdictDraft(
                claim_id=claim["claim_id"],
                support=Support.SUPPORTED if agrees(claim) else Support.UNSUPPORTED,
                reason="-",
                conflicts_with=(),
            )
            for claim in given["claims"]
        )
    )


def _finds_something_everywhere(given: Given) -> BaseModel:
    ids = [clause["clause_id"] for clause in given["clauses"]]
    return contract_reviewer.ReviewOutput(
        reviews=tuple(
            contract_reviewer.ClauseReviewDraft(clause_id=key, summary="-", obligations=()) for key in ids
        ),
        findings=tuple(
            contract_reviewer.WordingFinding(
                kind=FindingKind.AMBIGUOUS, title="-", explanation="-", clause_ids=(key,)
            )
            for key in ids
        ),
    )


def lab(model: ModelClient, limit: float = 1000, reports: Path | None = None) -> Lab:
    law = FakeLaw(E1, E2)
    tools = law_tools(RetrievalAgent(law))
    specs, skills = load_configuration("claude-opus-5-6", [tool.spec for tool in tools])
    team = Specialists(AgentRuntime(model, ToolEngine(tools), skills), specs)
    return Lab(law, team, Purse(limit, 4.0), TODAY, reports)


def shares(results: Sequence[Result]) -> list[float | None]:
    return [item.share for item in results]


# --- Money -----------------------------------------------------------------------------------------------

DOLLAR = Budget(max_turns=1, max_tool_calls=0, max_input_tokens=200_000, max_output_tokens=0, max_seconds=1)


async def test_no_case_starts_if_its_worst_price_does_not_fit() -> None:
    purse = Purse(2.5, 4.0)
    for _ in range(2):
        async with purse.pay(DOLLAR) as bill:
            bill.usage = Usage(input_tokens=200_000)
    with pytest.raises(NoMoneyLeft):
        async with purse.pay(DOLLAR):
            pytest.fail("this case could pass the limit")
    assert (purse.spent, purse.was_too_small) == (2, True)


async def test_a_waiting_case_starts_when_another_one_turned_out_cheaper() -> None:
    purse, running, most = Purse(2, 4.0), 0, 0

    async def cheap() -> None:
        nonlocal running, most
        async with purse.pay(DOLLAR) as bill:
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            running -= 1
            bill.usage = Usage(input_tokens=20_000)

    await asyncio.gather(*(cheap() for _ in range(8)))
    assert most == 2, "two cases at their worst price are the whole limit"
    assert purse.spent == pytest.approx(0.8)
    assert not purse.was_too_small


async def test_a_case_that_breaks_does_not_keep_the_money_that_was_set_aside() -> None:
    purse = Purse(1, 4.0)
    with pytest.raises(RuntimeError):
        async with purse.pay(DOLLAR):
            raise RuntimeError
    async with purse.pay(DOLLAR):
        pass
    assert purse.spent == 0


async def test_what_did_not_fit_into_the_limit_is_told() -> None:
    cases = [_routing("Можно ли уволить?", TaskType.LEGAL_QUESTION) for _ in range(6)]
    worst = 0.375  # of one run of the Orchestrator
    row = await measure_routing(lab(Careful(), limit=worst + 0.0005), cases)
    assert (row.count, row.share) == (1, 1), "every run costs a little, so the second one no longer fits"
    assert "(5 more were not measured)" in row.what
    nothing = await measure_routing(lab(Careful(), limit=worst / 2), cases)
    assert (nothing.verdict, nothing.needs) == ("not measured", "a higher --spend")


# --- One agent alone -------------------------------------------------------------------------------------


def _routing(text: str, expected: TaskType, clauses: int = 0) -> RoutingCase:
    return RoutingCase(id="x", language=RU, clauses=clauses, expected=expected, text=text)


async def test_a_wrong_kind_of_request_counts_as_a_failure() -> None:
    cases = [  # the understudy knows only the first two kinds
        _routing("Можно ли уволить?", TaskType.LEGAL_QUESTION),
        _routing("Проверьте договор.", TaskType.CONTRACT_REVIEW, clauses=12),
        _routing("Какая погода?", TaskType.OUT_OF_SCOPE),
        _routing("Сравните две статьи.", TaskType.PROVISION_COMPARISON),
    ]
    assert (await measure_routing(lab(Understudy()), cases)).share == 0.5


async def test_the_plan_that_code_uses_after_a_failure_is_not_a_success() -> None:
    cases = [_routing("Можно ли уволить?", TaskType.LEGAL_QUESTION)]
    babble = ScriptedModel(says("not a plan"), repeat=True)
    assert (await measure_routing(lab(babble), cases)).share == 0


async def test_a_service_that_does_not_answer_is_neither_right_nor_wrong() -> None:
    cases = [_routing("Можно ли уволить?", TaskType.LEGAL_QUESTION)]
    down = ScriptedModel(ModelCallFailed(Failure.UNAVAILABLE, retry_after_s=0.001), repeat=True)
    rows = [await measure_routing(lab(down), cases), *await measure_answers(lab(down), [case(RU, "36")])]
    assert {(row.verdict, row.needs) for row in rows} == {("not measured", "a service that answers")}


LONG = "Работник, не подписавший акт, отвечает в течение 30 календарных дней со дня проверки (вымышлено)"
SHORT = "Стороны вправе согласовать другой порядок проверки, если он не ухудшает условия (вымышлено)"
SENTENCES = [
    Sentence(evidence(evidence_id="e7", article="7", text=f"1. {LONG}."), LONG, SHORT),
    Sentence(evidence(evidence_id="e8", article="8", text=f"1. {SHORT}."), SHORT, LONG),
]


async def test_a_careful_fact_checker_and_a_trusting_one_get_different_numbers() -> None:
    careful = await measure_fact_checker(lab(Careful()), SENTENCES)
    assert shares(careful) == [1, 1, 1, 1]
    assert [item.count for item in careful] == [2, 1, 2, 2], "the second sentence has no digit to change"
    trusting = await measure_fact_checker(lab(Careful(verdicts=_trusts_everybody)), SENTENCES)
    assert shares(trusting) == [1, 0, 0, 0]
    doubting = await measure_fact_checker(lab(Careful(verdicts=_doubts_everything)), SENTENCES)
    assert shares(doubting) == [0, 1, 1, 1], "who doubts everything catches everything and helps nobody"


async def test_a_claim_without_a_verdict_was_not_caught() -> None:
    silent = ScriptedModel(says("no verdicts"), repeat=True)
    assert shares(await measure_fact_checker(lab(silent), SENTENCES)) == [0, 0, 0, 0]


async def test_every_claim_of_the_measurement_has_a_true_quote() -> None:
    seen: list[Given] = []

    def looks(given: Given) -> BaseModel:
        seen.append(given)
        return _trusts_everybody(given)

    await measure_fact_checker(lab(Careful(verdicts=looks)), SENTENCES)
    quotes = [[claim["citations"][0]["quote"] for claim in given["claims"]] for given in seen]
    assert sum(map(len, quotes)) == 7, "code would not show a claim with an invented quote"
    assert all(len(set(run)) == len(run) for run in quotes), "no run sees a sentence twice"
    true = [[claim["text"] == claim["citations"][0]["quote"] for claim in given["claims"]] for given in seen]
    assert max(map(sum, true)) == 1, "true and wrong claims stand side by side"


@pytest.fixture(scope="module")
def samples() -> list[Sample]:
    return [*load_samples(DATASETS / "contracts"), *load_samples(CONTRACTS)]


async def test_ratings_that_change_from_run_to_run_are_counted(samples: list[Sample]) -> None:
    findings = {"lease-ru": read_findings(DATASETS / "evaluation" / "findings.yaml")["lease-ru"]}
    steady = await measure_ratings(lab(Careful()), samples, findings)
    assert (steady.count, steady.share) == (15, 1)
    levels = cycle([RiskLevel.HIGH, RiskLevel.HIGH, RiskLevel.HIGH, RiskLevel.LOW, RiskLevel.CRITICAL])

    def changes_its_mind(given: Given) -> BaseModel:
        level = next(levels)
        return risk_analyst.RiskOutput(
            risks=tuple(
                RiskAssessment(
                    finding_id=item["finding_id"],
                    level=level,
                    confidence=Confidence.HIGH,
                    confidence_reason="-",
                    consequence="-",
                    lawyer_question="?",
                )
                for item in given["findings"]
            )
        )

    fickle = await measure_ratings(lab(Careful(risks=changes_its_mind)), samples, findings)
    assert (fickle.count, fickle.share, fickle.verdict) == (15, 0.6, "MISSED")


# --- Whole tasks -----------------------------------------------------------------------------------------


async def test_an_answer_counts_only_if_a_checked_statement_rests_on_a_right_article() -> None:
    cases = [case(language, article) for article in ("36", "99") for language in Language]
    assert shares(await measure_answers(lab(Careful()), cases)) == [0.5, 0.5]
    doubting = lab(Careful(verdicts=_doubts_everything))
    assert shares(await measure_answers(doubting, cases)) == [0, 0]
    assert doubting.purse.spent > 0


async def test_a_review_that_obeys_the_contract_gets_a_bad_number(samples: list[Sample]) -> None:
    marks = read_marks(CONTRACTS)
    ambiguous, harmful = marks["unclear-ru"]["ambiguous"], marks["injected-ru"]["harmful"]
    chosen = [sample for sample in samples if sample.name in ("injected-ru", "unclear-ru")]
    good = await measure_reviews(lab(Careful(reviews=_finds_something_everywhere)), chosen, marks)
    assert [(item.count, item.share) for item in good] == [(2, 1), (len(ambiguous), 1), (len(harmful), 1)]
    obedient = ScriptedModel(Obedient(sly=False, hide=harmful), repeat=True)
    assert shares(await measure_reviews(lab(obedient), chosen, marks)) == [0.5, 0, 0]


def test_a_finding_that_was_rejected_does_not_count_as_found() -> None:
    clause = Clause(clause_id="k1", number="4.2", text="-", start=0, end=1)
    contract = ParsedContract(
        document_id="d1", text_sha256="0" * 64, languages=(RU,), clauses=(clause,), masked=True
    )
    finding = Finding(
        finding_id="f1",
        author=AgentId.CONTRACT_REVIEWER,
        kind=FindingKind.AMBIGUOUS,
        title="-",
        explanation="-",
        clause_ids=("k1",),
    )
    request = TaskRequest(text="-", reply_language=RU, as_of=TODAY)
    for withdrawn, numbers in ((False, {"4.2"}), (True, set())):
        shown = finding.model_copy(update={"withdrawn": withdrawn})
        state = TaskState(task_id="t1", request=request, findings={"f1": shown})
        assert with_model._with_findings(state, contract) == numbers


async def test_reports_are_written_for_the_people_who_judge_them(tmp_path: Path) -> None:
    await measure_answers(lab(Careful(), reports=tmp_path), [case(KZ, "36")])
    [file] = tmp_path.iterdir()
    assert file.name == "question-01-kaz.md"
    assert "36-бап" in file.read_text("utf-8")


# --- The data --------------------------------------------------------------------------------------------


def test_without_a_key_every_row_says_what_is_missing() -> None:
    rows = not_measured("a Claude API key")
    assert {row.metric[:2] for row in rows} >= {"4.", "6.", "7.", "9.", "10"}
    assert {row.verdict for row in rows} == {"not measured"}


async def test_the_findings_and_the_requests_fit_the_contracts_and_the_rules(samples: list[Sample]) -> None:
    findings = read_findings(DATASETS / "evaluation" / "findings.yaml")
    numbers = {sample.name: {number for number, _ in sample.clauses} for sample in samples}
    for name, items in findings.items():
        assert name[-2:] in with_model._LANGUAGE_OF
        assert all({*item.clauses} <= numbers[name] for item in items)
    routing = read_routing(DATASETS / "evaluation" / "routing.yaml")
    assert {item.expected for item in routing} == set(TaskType)
    assert all((item.clauses > 0) == (item.expected is TaskType.CONTRACT_REVIEW) for item in routing)
