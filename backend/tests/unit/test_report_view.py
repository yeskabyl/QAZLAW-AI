"""The report as a reader sees it, on the page and as a file. All legal text here is invented."""

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime

import pytest

from app.orchestration.labels import DOUBTS, HEADINGS, STATUSES, TABLES, Doubt, Heading, about_currency
from app.orchestration.markdown import as_markdown, escaped
from app.orchestration.view import ReportView, view_of
from app.schemas.base import AgentId, Language
from app.schemas.claims import Claim, ClaimKind, ClaimVerification, StatementStatus, Support
from app.schemas.contract import (
    Clause,
    ClauseReview,
    Confidence,
    Finding,
    FindingKind,
    Obligation,
    RiskAssessment,
    RiskLevel,
)
from app.schemas.legal import CitationProblem, CurrencyReason, Notice, check_currency
from app.schemas.report import ChangedArticle, Report, ReportBlock, ReportSection, SectionKind
from app.schemas.state import TaskRequest, TaskState
from tests.unit.builders import NOW, QUOTE, TEXT, TODAY, evidence, reading, rule, verdict

RU = Language.RU


CLAUSES = (
    Clause(clause_id="k1", number=None, text="Invented beginning", start=0, end=9),
    Clause(clause_id="k2", number="4.2", heading="Проверка", text="Invented clause\n- one", start=9, end=20),
    Clause(clause_id="k3", number="1", part="Приложение 1", text="Invented annex", start=20, end=30),
)


def section(kind: SectionKind, *blocks: ReportBlock) -> ReportSection:
    return ReportSection(kind=kind, blocks=blocks)


def view(
    *sections: ReportSection,
    claims: tuple[Claim, ...] = (),
    verdicts: Mapping[str, ClaimVerification] | None = None,
    findings: tuple[Finding, ...] = (),
    risks: tuple[RiskAssessment, ...] = (),
    language: Language = RU,
    source: Mapping[str, object] | None = None,
    reviews: Mapping[str, ClauseReview] | None = None,
    changed: tuple[ChangedArticle, ...] = (),
    clauses: tuple[Clause, ...] = CLAUSES,
) -> ReportView:
    state = TaskState(
        task_id="t1",
        request=TaskRequest(text="Сколько длится проверка?", reply_language=language, as_of=TODAY),
        evidence={"e1": evidence(**(source or {}))},
        claims={claim.claim_id: claim for claim in claims},
        verifications=verdicts or {claim.claim_id: verdict(claim) for claim in claims if claim.citations},
        findings={item.finding_id: item for item in findings},
        risks={item.finding_id: item for item in risks},
        clause_reviews=reviews or {},
    )
    report = Report(
        task_id="t1",
        language=language,
        as_of=TODAY,
        created_at=NOW,
        author="writer",
        sections=sections,
        limitations=("Это не консультация.",),
        changed=changed,
    )
    return view_of("r1", report, state, clauses)


def answer(text: str = "Не дольше трёх месяцев.", *claim_ids: str) -> ReportSection:
    return section(SectionKind.ANSWER, ReportBlock(text=text, claim_ids=claim_ids or ("c1",)))


def test_a_statement_comes_with_its_quote_article_link_edition_and_label() -> None:
    shown = view(answer(), claims=(rule(),))
    [block] = shown.sections[0].blocks
    [statement], [source] = shown.statements, shown.sources
    assert (statement.status, statement.label) == (
        StatementStatus.VERIFIED_FACT,
        "Проверено по тексту закона",
    )
    assert (statement.quotes[0].text, statement.quotes[0].source) == (QUOTE, source.number)
    assert block.sources == (source.number,) == (1,)
    assert (source.article, source.text, str(source.url)) == ("36", TEXT, "https://example.org/invented-act")
    assert source.edition_date == date(2026, 9, 6)
    assert "06.09.2026" in source.currency_note
    assert shown.sections[0].title == "Краткий ответ"


def test_only_words_that_were_checked_carry_the_label_of_a_check() -> None:
    """The Writer names the statements behind its words. Nobody checks that the words say the same."""
    claim = rule()
    for text, retold, label in (
        ("Договор безопасен, подписывайте.", True, "Основано на проверенном по тексту закона"),
        (claim.text, False, "Проверено по тексту закона"),
    ):
        [block] = view(answer(text), claims=(claim,)).sections[0].blocks
        assert (block.retold, block.status, block.label) == (retold, StatementStatus.VERIFIED_FACT, label)
    about = ReportBlock(text=f"{FINDING.title}. {FINDING.explanation}", finding_ids=("f1",))
    risks = section(SectionKind.RISKS, about, about.model_copy(update={"text": "Всё в порядке."}))
    blocks = view(risks, claims=(claim,), findings=(FINDING,)).sections[0].blocks
    assert [(block.retold, block.label) for block in blocks] == [
        (False, "Толкование"),
        (True, "Основано на толковании"),
    ]
    notice = view(section(SectionKind.NOTICE, ReportBlock(text="Нет анализа."))).sections[0].blocks[0]
    assert (notice.retold, notice.label) == (False, None)


def test_a_paragraph_is_only_as_certain_as_its_weakest_statement() -> None:
    sure, unsure = rule("c1"), rule("c2")
    verdicts = {"c1": verdict(sure), "c2": verdict(unsure, support=Support.PARTIAL)}
    both = view(answer("Текст", "c1", "c2"), claims=(sure, unsure), verdicts=verdicts)
    assert both.sections[0].blocks[0].status is StatementStatus.UNCONFIRMED
    assert both.counts[StatementStatus.VERIFIED_FACT] == 1


def test_what_a_conclusion_builds_on_is_shown_too() -> None:
    conclusion = reading("c2", "c1")
    shown = view(
        answer("Вывод", "c2"),
        claims=(rule("c1"), conclusion),
        verdicts={"c1": verdict(rule("c1")), "c2": verdict(conclusion)},
    )
    assert [item.claim_id for item in shown.statements] == ["c2", "c1"]
    assert shown.statements[0].builds_on == ("c1",)
    assert shown.sources[0].article == "36"


@pytest.mark.parametrize(
    ("change", "doubt"),
    [
        ({"problems": (CitationProblem.CURRENCY_UNCONFIRMED,)}, Doubt.CURRENCY_UNCONFIRMED),
        ({"problems": (CitationProblem.NOT_IN_FORCE,)}, Doubt.NOT_IN_FORCE),
        ({"problems": (CitationProblem.UNOFFICIAL_LANGUAGE,)}, Doubt.UNOFFICIAL_LANGUAGE),
        ({"support": None}, Doubt.CHECK_UNFINISHED),
        ({"support": Support.PARTIAL}, Doubt.PARTIAL_SUPPORT),
        ({"conflicts_with": ("c9",)}, Doubt.CONFLICT),
    ],
)
def test_every_doubt_is_explained_in_the_language_of_the_reader(
    change: dict[str, object], doubt: Doubt
) -> None:
    claim = rule()
    checked = verdict(claim, **change)  # type: ignore[arg-type]
    for language in Language:
        [statement] = view(answer(), claims=(claim,), verdicts={"c1": checked}, language=language).statements
        assert statement.doubts == (DOUBTS[doubt][language],)
        assert statement.label == STATUSES[StatementStatus.UNCONFIRMED][language]
        # The words of the Fact Checker are shown only where they explain something.
        assert (statement.checker_note is not None) == (doubt is Doubt.PARTIAL_SUPPORT)


def test_a_statement_that_was_changed_after_its_check_counts_as_unchecked() -> None:
    old = verdict(rule(revision=1))
    [statement] = view(answer(), claims=(rule(revision=2),), verdicts={"c1": old}).statements
    assert statement.doubts == (DOUBTS[Doubt.NOT_CHECKED][RU],)


def test_a_conclusion_from_an_unconfirmed_rule_says_what_it_suffers_from() -> None:
    weak, conclusion = rule("c1"), reading("c2", "c1")
    verdicts = {"c1": verdict(weak, support=Support.PARTIAL), "c2": verdict(conclusion)}
    shown = view(answer("Вывод", "c2"), claims=(weak, conclusion), verdicts=verdicts)
    assert shown.statements[0].doubts == (DOUBTS[Doubt.BUILDS_ON_DOUBT][RU],)


FINDING = Finding(
    finding_id="f1",
    author=AgentId.COMPLIANCE,
    kind=FindingKind.CONFLICT_WITH_LAW,
    title="Слишком долгая проверка",
    explanation="Пункт разрешает проверку дольше, чем закон.",
    clause_ids=("k2",),
    claim_ids=("c1",),
)
RISK = RiskAssessment(
    finding_id="f1",
    level=RiskLevel.HIGH,
    confidence=Confidence.LOW,
    confidence_reason="Мало данных.",
    consequence="Условие могут признать недействительным.",
    lawyer_question="Действителен ли пункт 4.2?",
)


def test_a_finding_names_the_printed_number_of_its_clause_and_keeps_risk_and_confidence_apart() -> None:
    block = ReportBlock(text="Пункт 4.2 опасен.", finding_ids=("f1",))
    shown = view(
        answer(), section(SectionKind.RISKS, block), claims=(rule(),), findings=(FINDING,), risks=(RISK,)
    )
    [finding] = shown.findings
    assert finding.clauses == ("4.2",)
    assert finding.status is StatementStatus.INTERPRETATION  # a judgement, never a fact
    assert finding.risk is not None
    assert (finding.risk.label, finding.risk.confidence_label) == ("Высокий риск", "уверенность низкая")
    assert shown.sections[1].blocks[0].sources == (1,)
    text = as_markdown(shown)
    for part in ("Высокий риск", "4.2", "Действителен ли пункт 4.2?", "Условие могут признать"):
        assert part in text


def test_the_contract_is_shown_clause_by_clause_with_what_was_found() -> None:
    duty = Obligation(party="Работник", duty="предупредить", deadline="за месяц")
    review = ClauseReview(clause_id="k2", summary="Проверка длится полгода.", obligations=(duty,))
    risks = section(SectionKind.RISKS, ReportBlock(text="Пункт 4.2 опасен.", finding_ids=("f1",)))
    shown = view(answer(), risks, claims=(rule(),), findings=(FINDING,), reviews={"k2": review})
    first, second, third = shown.clauses
    assert (first.name, second.name, third.name) == ("фрагмент 1", "4.2", "Приложение 1, 1")
    assert (first.reviewed, first.summary, first.finding_ids) == (False, None, ())
    assert (second.reviewed, second.summary, second.finding_ids) == (True, review.summary, ("f1",))
    text = as_markdown(shown)
    assert "### 4.2. Проверка\n\n> Invented clause  \n> \\- one\n\nПроверка длится полгода." in text
    assert "- Работник: предупредить (за месяц)" in text
    assert text.count("*пункт не проверен*") == 2


def test_articles_found_for_a_clause_are_named_next_to_it() -> None:
    found = ReportBlock(text="Пункт 4.2", evidence_ids=("e1",), clause_ids=("k2",))
    shown = view(section(SectionKind.SOURCES, found))
    assert [clause.sources for clause in shown.clauses] == [(), (1,), ()]
    assert shown.sections == ()  # it would say the same again
    assert "*пункт не проверен*\n\nБлизкие по смыслу статьи: \\[1\\]" in as_markdown(shown)


def test_an_article_that_changed_later_is_marked() -> None:
    later = ChangedArticle(evidence_id="e1", edition_date=date(2026, 12, 1))
    shown, same = view(answer(), claims=(rule(),), changed=(later,)), view(answer(), claims=(rule(),))
    assert (shown.sources[0].changed, same.sources[0].changed) == (True, False)
    assert "С тех пор эта статья изменилась." in as_markdown(shown)
    assert "С тех пор эта статья изменилась." not in as_markdown(same)


def test_the_exported_file_has_the_quote_the_link_and_the_limits() -> None:
    text = as_markdown(view(answer(), claims=(rule(),)))
    assert f"> {QUOTE}" in text
    assert "<https://example.org/invented-act>" in text
    assert "статья 36" in text
    assert "- Это не консультация." in text
    assert "искусственного интеллекта" in text


def test_the_exported_file_says_what_every_conclusion_and_finding_is_based_on() -> None:
    """The page shows it in the margin. A file has none, and a conclusion does not quote the law itself."""
    conclusion = reading("c2", "c1")
    shown = view(
        answer("Вывод.", "c2"),
        claims=(rule("c1"), conclusion),
        verdicts={"c1": verdict(rule("c1")), "c2": verdict(conclusion)},
        findings=(FINDING.model_copy(update={"claim_ids": ("c1", "c2")}),),
    )
    assert shown.sections[0].blocks[0].sources == (1,)
    text = as_markdown(shown)
    assert "Вывод. \\[1\\]" in text
    assert f"{FINDING.explanation}\n\n*Основано на утверждениях: 1, 2*" in text
    assert f"1. {conclusion.text}  \n   *Толкование*\n\n   *Основано на утверждениях: 2*\n\n2. " in text


def test_a_quote_of_several_lines_stays_one_quote() -> None:
    law = "Проверка не нужна:\n1) при переводе;\n\n2) после обучения."
    text = as_markdown(view(answer(), claims=(rule(quote=law),), source={"text": law}))
    assert (
        "   > Проверка не нужна:  \n   > 1\\) при переводе;  \n   >   \n   > 2\\) после обучения. \\[1\\]\n"
    ) in text


def test_what_the_author_of_the_text_leaves_out_is_still_shown() -> None:
    named, behind_a_risk, wrong, alone = (rule(key) for key in ("c1", "c2", "c3", "c4"))
    verdicts = {item.claim_id: verdict(item) for item in (named, behind_a_risk, alone)}
    verdicts["c3"] = verdict(wrong, support=Support.CONTRADICTED)
    risky = FINDING.model_copy(update={"claim_ids": ("c2",)})
    refuted = FINDING.model_copy(update={"finding_id": "f2", "claim_ids": ("c3",)})
    taken_back = FINDING.model_copy(update={"finding_id": "f3", "claim_ids": ("c2",), "withdrawn": True})
    shown = view(
        answer("Всё в порядке.", "c1"),
        claims=(named, behind_a_risk, wrong, alone),
        verdicts=verdicts,
        findings=(risky, refuted, taken_back),
        risks=(RISK,),
    )
    assert [item.finding_id for item in shown.findings] == ["f1"]
    assert [item.claim_id for item in shown.statements] == ["c1", "c2", "c4"]
    assert shown.clauses[1].finding_ids == ("f1",)
    assert "Высокий риск" in as_markdown(shown)


UNBACKED = "Так сказано в статье 999."
WITHHELD = HEADINGS[Heading.WITHHELD][RU]


@pytest.mark.parametrize("text", [UNBACKED, "Подробнее: https://evil.example/x", "См. www.evil.example."])
def test_no_agent_can_bring_an_article_or_a_link_of_its_own_into_a_report(text: str) -> None:
    unsure = rule("c1", text=text)
    duty = Obligation(party=text, duty=text, deadline=text)
    shown = view(
        answer(),
        claims=(unsure,),
        verdicts={"c1": verdict(unsure, support=Support.PARTIAL, reason=text)},
        findings=(FINDING.model_copy(update={"title": text, "explanation": text}),),
        risks=(
            RISK.model_copy(
                update={"confidence_reason": text, "consequence": text, "lawyer_question": text},
            ),
        ),
        reviews={"k2": ClauseReview(clause_id="k2", summary=text, obligations=(duty,))},
    )
    assert text not in shown.model_dump_json()
    [statement], [finding], clause = shown.statements, shown.findings, shown.clauses[1]
    assert (statement.text, statement.checker_note) == (WITHHELD, WITHHELD)
    assert (finding.title, finding.explanation) == (WITHHELD, WITHHELD)
    assert finding.risk is not None
    assert finding.risk.level is RiskLevel.HIGH, "the risk itself stays visible"
    risk = finding.risk
    assert {risk.confidence_reason, risk.consequence, risk.lawyer_question} == {WITHHELD}
    assert clause.summary == WITHHELD
    assert clause.obligations == (Obligation(party=WITHHELD, duty=WITHHELD, deadline=WITHHELD),)


def test_articles_that_the_law_or_the_contract_names_itself_may_be_repeated() -> None:
    law = f"{TEXT} Исключения перечислены в статье 41, на www.example.org/list, а также отдельно."
    claim = rule("c1", text="Исключения есть в статье 41, см. www.example.org/list.")
    conclusion = reading("c2", "c1").model_copy(update={"text": "По статье 36 срок короче."})
    contract = Clause(clause_id="k2", number="4.2", text="Стороны применяют ст. 77 Кодекса", start=9, end=20)
    finding = FINDING.model_copy(update={"title": "Пункт ссылается на статью 77, а не на статью 36"})
    review = ClauseReview(clause_id="k2", summary="Пункт ссылается на статью 77.")
    shown = view(
        answer(),
        claims=(claim, conclusion),
        verdicts={"c1": verdict(claim), "c2": verdict(conclusion)},
        findings=(finding,),
        source={"text": law},
        reviews={"k2": review, "k3": review.model_copy(update={"clause_id": "k3"})},
        clauses=(CLAUSES[0], contract, CLAUSES[2]),
    )
    assert [item.text for item in shown.statements] == [claim.text, conclusion.text]
    assert shown.findings[0].title == finding.title
    assert [item.summary for item in shown.clauses] == [None, review.summary, WITHHELD]


HOSTILE = (
    "![x](https://evil.example/pixel) [нажмите](javascript:alert(1)) <script>alert(1)</script> "
    "**важно** `код`\n# Заголовок\n1. Список\n- пункт\n> цитата\n---\n| a | b |"
)


def test_times_in_a_report_are_those_of_kazakhstan() -> None:
    late = datetime(2026, 12, 22, 23, 30, tzinfo=UTC)
    shown = view(answer(), claims=(rule(),)).model_copy(update={"created_at": late})
    assert "23.12.2026 04:30 (UTC+5)" in as_markdown(shown)


def test_text_from_a_model_cannot_become_a_link_a_picture_or_a_heading() -> None:
    shown = view(answer(HOSTILE), claims=(rule(),))
    ours = as_markdown(view(answer("Обычный текст."), claims=(rule(),)))
    text = as_markdown(shown)
    active = re.compile(r"(?<!\\)(?:[\[\]<>*`#|!~]|^\d+[.)]\s|^[-+]\s|^---)", re.MULTILINE)
    added = sorted(set(active.findall(text.replace("\\\\", ""))) - set(active.findall(ours)))
    assert added == []
    assert len(active.findall(text)) == len(active.findall(ours))


def test_escaping_changes_nothing_in_ordinary_text() -> None:
    plain = "Срок – не больше 3 (трёх) месяцев; см. пункт 2. Штраф: 10 % в день, «особый случай»."
    assert escaped(plain) == plain


def test_every_name_exists_in_three_languages_with_the_same_fields() -> None:
    for table in TABLES:
        for key, names in table.items():
            assert names.keys() == set(Language), key
            assert all(text.strip() for text in names.values()), key
            assert len({frozenset(re.findall(r"\{(\w+)\}", text)) for text in names.values()}) == 1, key
    codes = [StatementStatus, Doubt, RiskLevel, Confidence, FindingKind, SectionKind, CurrencyReason]
    known = {key for table in TABLES for key in table}
    assert {item for code in codes for item in code} <= known


def test_the_reason_for_a_doubt_about_the_edition_names_the_date_or_the_condition() -> None:
    notice = Notice(text="применяется только в городах")
    conditional = check_currency(evidence(notices=(notice,)), TODAY)
    assert "применяется только в городах" in about_currency(conditional, RU)
    later = check_currency(evidence(next_edition_date=date(2026, 12, 1)), TODAY)
    for language in Language:
        assert "01.12.2026" in about_currency(later, language)


def test_a_missing_fact_is_not_presented_as_a_doubtful_one() -> None:
    missing = Claim(
        claim_id="c1", author=AgentId.LEGAL_ANALYST, kind=ClaimKind.MISSING_INFORMATION, text="Нет даты."
    )
    [statement] = view(answer(), claims=(missing,)).statements
    assert (statement.status, statement.doubts) == (StatementStatus.MISSING_INFORMATION, ())
