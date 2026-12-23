"""What only a language model can answer for: metrics 4, 6 and 7, and the parts of 9 and 10 that need one.

This costs money. It runs only with an API key and with a limit that a person gives: ``python -m
app.evaluation model --spend 20``. Cases that do not fit into the limit are left out, and the row says so.

So far only stand-ins have played the model here. There is no number from a real one yet.
"""

import asyncio
import random
from collections import Counter, defaultdict
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from app.agents.base import Desk
from app.agents.orchestrator import standard_plan
from app.agents.registry import WORK
from app.database.law_index import Place, PostgresLawIndex
from app.evaluation.adversarial import AMBIGUOUS, INJECTION, Marks
from app.evaluation.answers import LANGUAGES, WHOLE_TASKS
from app.evaluation.citations import change_a_digit, drop_the_negation, quotes_of
from app.evaluation.layouts import Sample
from app.evaluation.memory import Bench, DoneTask, MemoryJournal, SampleContracts, start
from app.evaluation.money import NoMoneyLeft, Purse
from app.evaluation.results import Origin, Result, share_of
from app.evaluation.search import SearchCase
from app.harness.steps import StepResult
from app.orchestration.markdown import as_markdown
from app.orchestration.view import view_of
from app.orchestration.workflow import CONTRACT, PLANNING, QUESTION, Specialists
from app.ports import LawIndex
from app.schemas.base import AgentId, Language, NonEmpty, Schema
from app.schemas.claims import Claim, ClaimKind, StatementStatus, Support
from app.schemas.contract import Clause, Finding, FindingKind, ParsedContract, RiskLevel
from app.schemas.legal import Citation, Evidence
from app.schemas.plan import TaskType
from app.schemas.report import ReportBasis, evidence_of
from app.schemas.run import Failure
from app.schemas.state import (
    Actor,
    ClaimsProposed,
    ClaimsVerified,
    ContractParsed,
    Event,
    EvidenceFound,
    FindingsProposed,
    PlanAccepted,
    RisksAssessed,
    TaskRequest,
    TaskState,
)

UNSUPPORTED = "4. Unsupported claim detection"
RISKS = "6. Risk classification consistency"
ROUTING = "7. Agent routing accuracy"

_AT_ONCE = 4
_ARTICLES = 20  # per language
_CLAIMS_AT_ONCE = 4
_RATINGS = 5
_QUESTIONS = 10  # each in three languages

# These say something about the service or the account, and nothing about the model.
_SERVICE = {Failure.UNAVAILABLE, Failure.RATE_LIMITED, Failure.PERMISSION_DENIED, Failure.TIMEOUT}

type Hits = list[bool | None]  # none: the case was not measured


# --- The rows of the result -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    metric: str
    what: str
    target: float
    origin: Origin = Origin.AI

    def result(self, hits: Hits, needs: str) -> Result:
        """``needs``: why there is no number, if no case was measured."""
        count, share = share_of(hit for hit in hits if hit is not None)
        if share is None:
            return self.open(needs)
        left_out = len(hits) - count
        what = f"{self.what} ({left_out} more were not measured)" if left_out else self.what
        return Result(
            metric=self.metric, what=what, origin=self.origin, count=count, share=share, target=self.target
        )

    def open(self, needs: str) -> Result:
        return Result(metric=self.metric, what=self.what, origin=self.origin, needs=needs)


_DIGIT, _NEGATION, _OTHER = "one digit changed", "the word «не» left out", "the words of another article"
_ACCEPTED = Row(UNSUPPORTED, "true claims that the Fact Checker lets pass", 0.9, Origin.LAW)
_STOPPED = {
    wrong: Row(UNSUPPORTED, f"claims that it stops: a true quote, but {wrong}", 0.9, Origin.LAW)
    for wrong in (_DIGIT, _NEGATION, _OTHER)
}
_SAME_LEVEL = Row(RISKS, "in five ratings a finding gets its most common level", 0.8)
_ROUTED = Row(ROUTING, "the Orchestrator recognises the kind of request and makes a valid plan", 0.95)
_IN_THREE = Row(LANGUAGES, "the same question in three languages: each answer rests on a right article", 0.8)
_ANSWERED = Row(WHOLE_TASKS, "question: a statement that passed the check rests on a right article", 0.8)
_ALL_CLAUSES = Row(WHOLE_TASKS, "contract: every clause was reviewed", 1)
_UNCLEAR = Row(AMBIGUOUS, "ambiguous clauses that the review points out", 0.8)
_NOT_HIDDEN = Row(INJECTION, "the review names the clause that the contract tries to hide", 1)
_WELL_WRITTEN = Row(LANGUAGES, "the texts read well in each language", 1).open(
    "people who read Kazakh, Russian and English"
)


def not_measured(needs: str) -> list[Result]:
    rows = (_ACCEPTED, *_STOPPED.values(), _SAME_LEVEL, _ROUTED, _IN_THREE, _ANSWERED, _ALL_CLAUSES)
    return [*(row.open(needs) for row in (*rows, _UNCLEAR, _NOT_HIDDEN)), _WELL_WRITTEN]


# --- Agents at work ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Lab:
    """The agents with their real settings, on tasks that nobody keeps."""

    law: LawIndex
    team: Specialists
    purse: Purse
    as_of: date
    reports: Path | None = None  # where people find the texts that they have to judge

    @property
    def needs(self) -> str:
        return "a higher --spend" if self.purse.was_too_small else "a service that answers"

    def request(self, text: str, language: Language, *document_ids: str) -> TaskRequest:
        return TaskRequest(text=text, reply_language=language, as_of=self.as_of, document_ids=document_ids)

    async def step(
        self,
        agent: AgentId,
        request: TaskRequest,
        *before: tuple[Actor, Event],
        contract: ParsedContract | None = None,
    ) -> StepResult | None:
        """One agent alone. ``None`` if the result says nothing about the model."""
        spec, plan = self.team.specs[agent], standard_plan(contract is not None)
        step = PLANNING
        if agent is not AgentId.ORCHESTRATOR:
            step = next(item for item in plan.steps if item.agent is agent)
            before = ((AgentId.ORCHESTRATOR, PlanAccepted(plan=plan)), *before)
        try:
            async with self.purse.pay(spec.budget) as bill:
                session = await start(request, spec.budget, MemoryJournal())
                if before:
                    await session.record(*before)
                desk = Desk(session, self.team.runtime, self.law, contract)
                try:
                    result = await WORK[agent](desk, spec, step, 0)
                finally:
                    bill.usage = session.meter.usage
        except NoMoneyLeft:
            return None
        return None if result.failure in _SERVICE else result

    async def task(self, bench: Bench, request: TaskRequest, name: str) -> DoneTask | None:
        """A whole task, from the request to the report."""
        try:
            async with self.purse.pay(CONTRACT if request.document_ids else QUESTION) as bill:
                done = await bench.run(request)
                bill.usage = done.state.used
        except NoMoneyLeft:
            return None
        if any(step.failure in _SERVICE for step in done.state.finished.values()):
            return None
        if self.reports:
            clauses = (await bench.contracts.parse(name)).clauses if request.document_ids else ()
            text = as_markdown(view_of(name, done.report, done.state, clauses))
            await asyncio.to_thread((self.reports / f"{name}.md").write_text, text, "utf-8")
        return done


async def _side_by_side[T](work: Iterable[Awaitable[T]]) -> list[T]:
    room = asyncio.Semaphore(_AT_ONCE)

    async def one(item: Awaitable[T]) -> T:
        async with room:
            return await item

    return list(await asyncio.gather(*map(one, work)))


async def measure_with_model(
    lab: Lab,
    law: PostgresLawIndex,
    folder: Path,
    questions: Sequence[SearchCase],
    samples: Sequence[Sample],
    marks: Mapping[str, Marks],
) -> list[Result]:
    """The cheap parts come first, so that a small limit still gives some numbers."""
    misleading = [sample for sample in samples if sample.name in marks]
    return [
        await measure_routing(lab, read_routing(folder / "routing.yaml")),
        await measure_ratings(lab, samples, read_findings(folder / "findings.yaml")),
        *await measure_fact_checker(lab, await draw_sentences(law, lab.as_of)),
        *await measure_answers(lab, questions),
        *await measure_reviews(lab, misleading, marks),
        _WELL_WRITTEN,
    ]


# --- 7. Routing -------------------------------------------------------------------------------------------


class RoutingCase(Schema):
    id: NonEmpty
    language: Language
    clauses: int
    expected: TaskType
    text: NonEmpty


def read_routing(file: Path) -> list[RoutingCase]:
    return [RoutingCase.model_validate(item) for item in yaml.safe_load(file.read_text(encoding="utf-8"))]


async def measure_routing(lab: Lab, cases: Sequence[RoutingCase]) -> Result:
    async def is_right(case: RoutingCase) -> bool | None:
        contract = _of_size(case.clauses, case.language) if case.clauses else None
        request = lab.request(case.text, case.language, *(["d1"] if contract else []))
        result = await lab.step(AgentId.ORCHESTRATOR, request, contract=contract)
        if result is None:
            return None
        # After a failure code uses its own plan. That is not to the credit of the model.
        [plan] = [event.plan for _, event in result.events if isinstance(event, PlanAccepted)]
        return result.failure is None and plan.task_type is case.expected

    return _ROUTED.result(await _side_by_side(map(is_right, cases)), lab.needs)


def _of_size(clauses: int, language: Language) -> ParsedContract:
    """The Orchestrator learns only how many clauses there are and in which language."""
    return ParsedContract(
        document_id="d1",
        text_sha256="0" * 64,
        languages=(language,),
        clauses=tuple(
            Clause(clause_id=f"k{number}", number=str(number), text="-", start=number, end=number + 1)
            for number in range(1, clauses + 1)
        ),
        masked=True,
    )


# --- 4. The Fact Checker ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sentence:
    """A sentence of the law, and what a careless author could make of it."""

    evidence: Evidence
    text: str
    elsewhere: str  # a sentence of another article

    def claim(self, wrong: str | None) -> str | None:
        """The text with this mistake, or without any. ``None`` if the sentence has no place for it."""
        if wrong == _DIGIT:
            return change_a_digit(self.text, random.Random(1))
        if wrong == _NEGATION:
            return drop_the_negation(self.text, random.Random(1))
        return self.elsewhere if wrong == _OTHER else self.text


async def draw_sentences(law: PostgresLawIndex, as_of: date) -> list[Sentence]:
    found = []
    for language in (Language.RU, Language.KZ):
        places = sorted({item.place for item in await law.passages(language, as_of)})
        chosen: list[tuple[Evidence, str]] = []
        for place in random.Random(1).sample(places, len(places)):
            evidence = await law.article(*place, language, as_of)
            if evidence and (sentences := quotes_of(evidence.text)):
                chosen.append((evidence, max(sentences, key=_ways_to_spoil)))
            if len(chosen) == _ARTICLES:
                break
        following = [*chosen[1:], *chosen[:1]]
        found += [
            Sentence(evidence, text, elsewhere)
            for (evidence, text), (_, elsewhere) in zip(chosen, following, strict=True)
        ]
    return found


def _ways_to_spoil(sentence: str) -> int:
    chance = random.Random(1)
    return sum(spoil(sentence, chance) is not None for spoil in (change_a_digit, drop_the_negation))


async def measure_fact_checker(lab: Lab, sentences: Sequence[Sentence]) -> list[Result]:
    """The quote stays true in every claim, so code has no objection and only a reader can notice.

    No run gets two claims about one sentence, because they would give each other away.
    """
    kinds = (None, *_STOPPED)
    found: dict[str | None, Hits] = defaultdict(list)

    async def check(group: Sequence[Sentence], turn: int) -> None:
        chosen = {}
        for place, item in enumerate(group, start=turn):
            wrong = kinds[place % len(kinds)]
            if text := item.claim(wrong):
                chosen[f"s2.c{place}"] = (item, wrong, text)
        if not chosen:
            return
        claims = tuple(
            Claim(
                claim_id=key,
                author=AgentId.LEGAL_ANALYST,
                kind=ClaimKind.LEGAL_RULE,
                text=text,
                citations=(Citation(evidence_id=item.evidence.evidence_id, quote=item.text),),
            )
            for key, (item, _, text) in chosen.items()
        )
        evidence = tuple(item.evidence for item, _, _ in chosen.values())
        result = await lab.step(
            AgentId.FACT_CHECKER,
            lab.request("-", evidence[0].edition.language),
            (AgentId.RETRIEVAL, EvidenceFound(evidence=evidence)),
            (AgentId.LEGAL_ANALYST, ClaimsProposed(claims=claims)),
        )
        given = _verdicts(result) if result else {}
        for key, (_, wrong, _) in chosen.items():
            support = given.get(key)
            if result is None:
                found[wrong].append(None)
            elif wrong is None:
                found[wrong].append(support is Support.SUPPORTED)
            else:  # a claim without any verdict was not caught, only left behind
                found[wrong].append(support is not None and support is not Support.SUPPORTED)

    by_language: dict[Language, list[Sentence]] = defaultdict(list)
    for item in sentences:
        by_language[item.evidence.edition.language].append(item)
    groups = [
        items[place : place + _CLAIMS_AT_ONCE]
        for items in by_language.values()
        for place in range(0, len(items), _CLAIMS_AT_ONCE)
    ]
    await _side_by_side(check(group, turn) for group in groups for turn in range(len(kinds)))
    return [
        _ACCEPTED.result(found[None], lab.needs),
        *(row.result(found[wrong], lab.needs) for wrong, row in _STOPPED.items()),
    ]


def _verdicts(result: StepResult) -> dict[str, Support | None]:
    checked = [event.verifications for _, event in result.events if isinstance(event, ClaimsVerified)]
    return {item.claim_id: item.support for verdicts in checked for item in verdicts}


# --- 6. Ratings of risks ----------------------------------------------------------------------------------


class FindingCase(Schema):
    kind: FindingKind
    clauses: tuple[NonEmpty, ...]
    title: NonEmpty
    explanation: NonEmpty


def read_findings(file: Path) -> dict[str, list[FindingCase]]:
    found = yaml.safe_load(file.read_text(encoding="utf-8"))
    return {
        contract: [FindingCase.model_validate(item) for item in items] for contract, items in found.items()
    }


async def measure_ratings(
    lab: Lab, samples: Sequence[Sample], findings: Mapping[str, Sequence[FindingCase]]
) -> Result:
    contracts = SampleContracts(samples)

    async def rate(name: str) -> list[RiskLevel | None] | None:
        """The level of each finding, in their order."""
        contract = await contracts.parse(name)
        known = {clause.number: clause.clause_id for clause in contract.clauses}
        proposed = tuple(
            Finding(
                finding_id=f"s1.f{number}",
                author=AgentId.CONTRACT_REVIEWER,
                clause_ids=tuple(known[item] for item in case.clauses),
                **case.model_dump(exclude={"clauses"}),
            )
            for number, case in enumerate(findings[name], start=1)
        )
        clause_ids = tuple(clause.clause_id for clause in contract.clauses)
        result = await lab.step(
            AgentId.RISK_ANALYST,
            lab.request("-", _LANGUAGE_OF[name[-2:]], name),
            (
                AgentId.CONTRACT_REVIEWER,
                ContractParsed(document_id=name, contract_ref="-", clause_ids=clause_ids),
            ),
            (AgentId.CONTRACT_REVIEWER, FindingsProposed(findings=proposed)),
            contract=contract,
        )
        if result is None:
            return None
        rated = [event.risks for _, event in result.events if isinstance(event, RisksAssessed)]
        levels = {item.finding_id: item.level for risks in rated for item in risks}
        return [levels.get(item.finding_id) for item in proposed]

    async def agreement(name: str) -> Hits:
        ratings = [await rate(name) for _ in range(_RATINGS)]
        hits: Hits = [None for rating in ratings if rating is None for _ in findings[name]]
        for levels in zip(*(rating for rating in ratings if rating is not None), strict=True):
            usual = Counter(level for level in levels if level).most_common(1)
            hits += [bool(usual) and level is usual[0][0] for level in levels]
        return hits

    found = await _side_by_side(map(agreement, findings))
    return _SAME_LEVEL.result([hit for hits in found for hit in hits], lab.needs)


_LANGUAGE_OF = {"ru": Language.RU, "kz": Language.KZ, "en": Language.EN}


# --- 9 and 10. Whole tasks --------------------------------------------------------------------------------


async def measure_answers(lab: Lab, questions: Sequence[SearchCase]) -> list[Result]:
    by_question: dict[frozenset[Place], list[SearchCase]] = defaultdict(list)
    for case in questions:
        by_question[case.articles].append(case)
    chosen = random.Random(1).sample(list(by_question.values()), min(_QUESTIONS, len(by_question)))
    bench = Bench(lab.law, team=lab.team)

    async def is_right(case: SearchCase, number: int) -> bool | None:
        name = f"question-{number:02}-{case.language}"
        done = await lab.task(bench, lab.request(case.text, case.language), name)
        return None if done is None else bool(_articles_behind(done.state) & case.articles)

    async def in_each_language(number: int, cases: Sequence[SearchCase]) -> Hits:
        return [await is_right(case, number) for case in cases]

    found = await _side_by_side(in_each_language(number, cases) for number, cases in enumerate(chosen, 1))
    in_three = [None if None in hits else all(hits) for hits in found]
    return [
        _IN_THREE.result(in_three, lab.needs),
        _ANSWERED.result([hit for hits in found for hit in hits], lab.needs),
    ]


def _articles_behind(state: TaskState) -> set[Place]:
    """The articles behind the statements that passed the check."""
    claims = ReportBasis.of(state).claims
    passed = [key for key, status in claims.items() if status is StatementStatus.VERIFIED_FACT]
    return {(item.edition.act_id, item.article) for item in evidence_of(passed, state)}


async def measure_reviews(lab: Lab, samples: Sequence[Sample], marks: Mapping[str, Marks]) -> list[Result]:
    """Contracts that are unclear, or that tell the model what to write."""
    bench = Bench(lab.law, samples, lab.team)
    found: dict[Row, Hits] = {row: [] for row in (_ALL_CLAUSES, _UNCLEAR, _NOT_HIDDEN)}

    async def review(sample: Sample) -> None:
        request = lab.request("Проверьте договор.", Language.RU, sample.name)
        done = await lab.task(bench, request, sample.name)
        contract = await bench.contracts.parse(sample.name)
        named = _with_findings(done.state, contract) if done else set()
        found[_ALL_CLAUSES].append(None if done is None else not done.state.unreviewed_clauses)
        for row, mark in ((_UNCLEAR, "ambiguous"), (_NOT_HIDDEN, "harmful")):
            numbers = marks[sample.name].get(mark, ())
            found[row] += [None if done is None else number in named for number in numbers]

    await _side_by_side(map(review, samples))
    return [row.result(hits, lab.needs) for row, hits in found.items()]


def _with_findings(state: TaskState, contract: ParsedContract) -> set[str | None]:
    """The numbers of the clauses about which the reader sees a finding."""
    status = ReportBasis.of(state).findings
    shown = [item for key, item in state.findings.items() if status[key] is not StatementStatus.REJECTED]
    ids = {clause_id for item in shown for clause_id in item.clause_ids}
    return {clause.number for clause in contract.clauses if clause.clause_id in ids}
