"""A model for tests that can play every agent, so that a whole contract review runs without a key.

It knows no law and says nothing of its own: its claims repeat sentences of the articles that the search has
found. It also makes three mistakes on purpose. In the first round one quote is invented, one claim is
supported only in part, and the last finding is missing in the text of the report. Reports that it writes are
examples of form, never of content.
"""

import asyncio
import json
import re
from collections.abc import Callable
from typing import Any

from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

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
from app.agents.drafts import ClaimDraft
from app.harness.model import ModelRequest
from app.schemas.claims import ClaimKind, Support
from app.schemas.contract import Confidence, FindingKind, Obligation, RiskAssessment, RiskLevel
from app.schemas.legal import Citation
from app.schemas.plan import TaskType
from app.schemas.report import SectionKind, mentioned_articles
from tests.fakes import says, uses

INVENTED = "Этого предложения нет ни в одной статье"
PARTLY = "Статья говорит об этом не полностью: "

Given = dict[str, Any]


class Understudy:
    def __init__(self, delay_s: float = 0) -> None:
        self._delay_s = delay_s
        self.requests: list[ModelRequest] = []
        self._roles: dict[str, Callable[[Given], BaseModel]] = {
            "task_type": _plan,
            "reviews": _review,
            "verdicts": _check,
            "risks": _rate,
            "sections": _write,
            "findings": _compare,
            "claims": _analyse,
        }

    async def send(self, request: ModelRequest) -> BetaMessage:
        self.requests.append(request)
        await asyncio.sleep(self._delay_s)
        given: Given = json.loads(str(request.messages[0]["content"]))
        returned = dict(request.output_schema)["properties"]
        assert isinstance(returned, dict)
        if "issues" in returned:
            return _research(given, request)
        return says(next(play for key, play in self._roles.items() if key in returned)(given))


def _plan(given: Given) -> BaseModel:
    is_contract = bool(given["documents"])
    return orchestrator.RoutingOutput(
        task_type=TaskType.CONTRACT_REVIEW if is_contract else TaskType.LEGAL_QUESTION,
        reason="played",
        steps=tuple(
            orchestrator.StepDraft.model_validate(step.model_dump())
            for step in orchestrator.standard_plan(is_contract).steps
        ),
    )


def _research(given: Given, request: ModelRequest) -> BetaMessage:
    if len(request.messages) == 1:
        topic = given["clauses"][1]["text"] if len(given["clauses"]) > 1 else given["question"]
        return uses(("search_law", {"text": topic[:300], "languages": ["rus"], "act_id": None, "limit": 4}))
    results = json.dumps(request.messages[-1]["content"], ensure_ascii=False, default=str)
    found = tuple(dict.fromkeys(re.findall(r'\\*"evidence_id\\*": ?\\*"([^"\\]+)', results)))
    issue = legal_researcher.IssueDraft(
        question=given["question"], context="played", evidence_ids=found, open_points=()
    )
    return says(legal_researcher.ResearchOutput(issues=(issue,)))


def _sentence(article: Given) -> str:
    """The first sentence of an article that is long enough to be quoted."""
    pieces = re.split(r"(?<=[.;:])\s+|\n", article["text"])
    sentence = next((piece for piece in pieces if len(piece) > 40), article["text"])
    return " ".join(sentence.split(" ")[:25])


def _rule(key: str, article: Given, text: str = "", quote: str = "") -> ClaimDraft:
    sentence = _sentence(article)
    return ClaimDraft(
        key=key,
        kind=ClaimKind.LEGAL_RULE,
        text=f"{text}{sentence}",
        citations=(Citation(evidence_id=article["evidence_id"], quote=quote or sentence),),
        depends_on=(),
    )


def _claims(given: Given) -> tuple[ClaimDraft, ...]:
    found = given["evidence"]
    articles = [found[place % len(found)] for place in range(3)]
    if given["corrections"]:
        sent_back = {item["claim"]["key"] for item in given["corrections"]}
        return tuple(
            _rule(key, articles[place], PARTLY if key == "c3" else "")
            for place, key in enumerate(("c1", "c2", "c3"))
            if key in sent_back
        )
    conclusion = ClaimDraft(
        key="c4",
        kind=ClaimKind.INTERPRETATION,
        text="Вывод сценария, который опирается на первую статью.",
        citations=(),
        depends_on=("c1",),
    )
    return (
        _rule("c1", articles[0]),
        _rule("c2", articles[1], quote=INVENTED),
        _rule("c3", articles[2], PARTLY),
        conclusion,
    )


def _analyse(given: Given) -> BaseModel:
    return legal_analyst.AnalysisOutput(claims=_claims(given), withdrawn=())


def _compare(given: Given) -> BaseModel:
    clauses = [clause["clause_id"] for clause in given["clauses"]]
    conflict = compliance.LegalFinding(
        key="f1",
        kind=FindingKind.CONFLICT_WITH_LAW,
        title="Пункт расходится со статьёй",
        explanation="Объяснение сценария: здесь агент сравнил бы пункт со статьёй.",
        clause_ids=(clauses[min(2, len(clauses) - 1)],),
        claim_keys=("c1", "c4"),
    )
    missing = compliance.LegalFinding(
        key="f2",
        kind=FindingKind.MISSING_PROVISION,
        title="В договоре чего-то не хватает",
        explanation="Объяснение сценария: здесь агент назвал бы недостающее условие.",
        clause_ids=(),
        claim_keys=("c3",),
    )
    findings = (conflict, missing) if not given["corrections"] else ()
    return compliance.ComplianceOutput(claims=_claims(given), findings=findings, withdrawn=())


def _review(given: Given) -> BaseModel:
    clauses = given["clauses"]
    duty = Obligation(party="Работодатель", duty="делает то, что написано в пункте", deadline="в срок")
    return contract_reviewer.ReviewOutput(
        reviews=tuple(
            contract_reviewer.ClauseReviewDraft(
                clause_id=clause["clause_id"],
                summary="Краткое содержание пункта, как его дал бы агент.",
                obligations=(duty,) if place == 1 else (),
            )
            for place, clause in enumerate(clauses)
        ),
        findings=(
            contract_reviewer.WordingFinding(
                kind=FindingKind.AMBIGUOUS,
                title="Формулировку можно понять по-разному",
                explanation="Объяснение сценария: здесь агент показал бы два прочтения.",
                clause_ids=(clauses[-1]["clause_id"],),
            ),
        ),
    )


def _check(given: Given) -> BaseModel:
    return fact_checker.CheckOutput(
        verdicts=tuple(
            fact_checker.VerdictDraft(
                claim_id=claim["claim_id"],
                support=Support.PARTIAL if claim["text"].startswith(PARTLY) else Support.SUPPORTED,
                reason="Слова сценария: цитата подтверждает только часть.",
                conflicts_with=(),
            )
            for claim in given["claims"]
        )
    )


def _rate(given: Given) -> BaseModel:
    levels = (RiskLevel.HIGH, RiskLevel.MEDIUM, RiskLevel.LOW)
    return risk_analyst.RiskOutput(
        risks=tuple(
            RiskAssessment(
                finding_id=finding["finding_id"],
                level=levels[place % 3],
                confidence=Confidence.MEDIUM,
                confidence_reason="Оценку поставил сценарий.",
                consequence="Последствия, как их описал бы агент.",
                lawyer_question="Что спросить у юриста?" if place % 3 == 0 else None,
            )
            for place, finding in enumerate(given["findings"])
        )
    )


def _write(given: Given) -> BaseModel:
    def section(kind: SectionKind, *blocks: legal_writer.BlockDraft) -> legal_writer.SectionDraft:
        return legal_writer.SectionDraft.model_validate({"kind": kind, "blocks": blocks})

    def about(item: Given, kind: str) -> legal_writer.BlockDraft:
        ids = {"claim_ids": (), "finding_ids": ()} | {kind: (item[kind.removesuffix("s")],)}
        return legal_writer.BlockDraft.model_validate({"text": item.get("title") or item["text"], **ids})

    known = [claim for claim in given["claims"] if not mentioned_articles(claim["text"])]
    claims = [about(claim, "claim_ids") for claim in known]
    doubtful = [about(claim, "claim_ids") for claim in known if claim.get("doubt")]
    risks = [about(finding, "finding_ids") for finding in given["findings"][:-1]]
    nothing = legal_writer.BlockDraft(text="Проверенных выводов нет.", claim_ids=(), finding_ids=())
    sections = [section(SectionKind.ANSWER, *(claims[:1] or [nothing]))]
    if claims[1:]:
        sections.append(section(SectionKind.APPLICABLE_LAW, *claims[1:]))
    if risks:
        sections.append(section(SectionKind.RISKS, *risks))
    if doubtful:
        sections.append(section(SectionKind.LIMITATIONS, *doubtful))
    return legal_writer.WritingOutput(sections=tuple(sections))
