"""Every skill is loaded, reaches the right agents at the right time, and contains no law of its own."""

import re

import pytest

from app.agents.registry import SKILLS_FOLDER, agent_specs
from app.harness.contracts import Condition
from app.harness.prompt import system_prompt
from app.harness.skills import load_skills
from app.schemas.base import AgentId
from app.schemas.report import mentioned_articles

SKILLS = load_skills(SKILLS_FOLDER)
AGENTS = agent_specs("claude-opus-5-6")
QUESTION, COMPARISON, CONTRACT = (
    Condition.LEGAL_QUESTION,
    Condition.PROVISION_COMPARISON,
    Condition.CONTRACT_REVIEW,
)
ALL = {QUESTION, COMPARISON, CONTRACT}

# Skill: the agents that use it, and the kinds of task in which it is active.
EXPECTED = {
    "legal-research": ({AgentId.LEGAL_RESEARCHER}, ALL),
    "legislation-retrieval": ({AgentId.LEGAL_RESEARCHER, AgentId.COMPLIANCE}, ALL),
    "article-verification": ({AgentId.FACT_CHECKER}, ALL),
    "contract-parsing": ({AgentId.CONTRACT_REVIEWER}, {CONTRACT}),
    "contract-risk-detection": ({AgentId.CONTRACT_REVIEWER}, {CONTRACT}),
    "compliance-analysis": ({AgentId.COMPLIANCE}, {CONTRACT}),
    "legal-citation": ({AgentId.LEGAL_ANALYST, AgentId.COMPLIANCE}, ALL),
    "legal-report-generation": ({AgentId.LEGAL_WRITER}, ALL),
    "uncertainty-assessment": (
        {AgentId.LEGAL_ANALYST, AgentId.FACT_CHECKER, AgentId.RISK_ANALYST},
        ALL,
    ),
}


def test_the_nine_skills_of_the_specification_exist() -> None:
    assert SKILLS.keys() == EXPECTED.keys()


@pytest.mark.parametrize("name", EXPECTED)
def test_a_skill_reaches_its_agents_in_the_right_tasks(name: str) -> None:
    users, tasks = EXPECTED[name]
    assert {agent_id for agent_id, agent in AGENTS.items() if name in agent.skills} == users
    assert {task for task in ALL if SKILLS[name].applies(frozenset({task}))} == tasks
    for agent_id in users:
        for task in ALL:
            text = system_prompt(AGENTS[agent_id], SKILLS.values(), frozenset({task}))
            assert (f"## Skill: {name}\n" in text) == (task in tasks)


@pytest.mark.parametrize("name", EXPECTED)
def test_a_skill_needs_only_what_its_agents_have(name: str) -> None:
    for agent_id in EXPECTED[name][0]:
        agent = AGENTS[agent_id]
        assert SKILLS[name].tools <= agent.tools
        assert set(SKILLS[name].inputs) <= agent.input_model.model_fields.keys()


@pytest.mark.parametrize("name", EXPECTED)
def test_a_skill_contains_no_law(name: str) -> None:
    """A rule written into a prompt would be stated from memory and never checked against the source."""
    text = (SKILLS_FOLDER / name / "SKILL.md").read_text(encoding="utf-8")
    assert mentioned_articles(text) == set()
    assert not re.search(r"\b(?:19|20)\d\d\b|https?://|\bкодекс|\bcode of\b", text, re.I)
