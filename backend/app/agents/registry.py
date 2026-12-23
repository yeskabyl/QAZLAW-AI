"""All agents of the system in one list, checked before anything runs."""

from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from types import MappingProxyType

from app.agents import (
    compliance,
    contract_reviewer,
    fact_checker,
    legal_analyst,
    legal_researcher,
    legal_writer,
    orchestrator,
    retrieval,
    risk_analyst,
)
from app.agents.base import Desk
from app.harness.contracts import AgentSpec, SkillManifest, ToolSpec, wiring_errors
from app.harness.skills import load_skills
from app.harness.steps import StepResult
from app.schemas.base import AgentId
from app.schemas.plan import PlanStep

SKILLS_FOLDER = Path(__file__).parent.parent / "skills"

type Work = Callable[[Desk, AgentSpec, PlanStep, int], Awaitable[StepResult]]

# The agents that work on one step of a plan. The writer is not here: the workflow asks it for a draft and
# decides what is published. The Retrieval Agent works for the others, through their tools.
WORK: Mapping[AgentId, Work] = MappingProxyType(
    {
        AgentId.ORCHESTRATOR: orchestrator.work,
        AgentId.LEGAL_RESEARCHER: legal_researcher.work,
        AgentId.LEGAL_ANALYST: legal_analyst.work,
        AgentId.CONTRACT_REVIEWER: contract_reviewer.work,
        AgentId.COMPLIANCE: compliance.work,
        AgentId.FACT_CHECKER: fact_checker.work,
        AgentId.RISK_ANALYST: risk_analyst.work,
    }
)


def agent_specs(model: str) -> dict[AgentId, AgentSpec]:
    """Every agent uses the same model at first: that makes problems easier to locate."""
    specs = [
        orchestrator.spec(model),
        legal_researcher.spec(model),
        retrieval.SPEC,
        legal_analyst.spec(model),
        contract_reviewer.spec(model),
        compliance.spec(model),
        fact_checker.spec(model),
        risk_analyst.spec(model),
        legal_writer.spec(model),
    ]
    return {spec.agent_id: spec for spec in specs}


def load_configuration(
    model: str, tools: list[ToolSpec]
) -> tuple[dict[AgentId, AgentSpec], dict[str, SkillManifest]]:
    """The agents and their skills. Refuses to start with a configuration that has a mistake."""
    specs, skills = agent_specs(model), load_skills(SKILLS_FOLDER)
    errors = wiring_errors(specs.values(), tools, skills.values())
    if errors:
        raise SystemExit("The agents are not configured correctly:\n" + "\n".join(f"  {e}" for e in errors))
    return specs, skills
