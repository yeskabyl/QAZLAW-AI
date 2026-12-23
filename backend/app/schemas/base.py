"""Base model and identifiers shared by every schema.

Schemas are immutable. An agent receives data and returns new data, so no agent can change what
another agent has already produced.
"""

from datetime import timedelta, timezone
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class Schema(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# The whole country has had one time since March 2024. "Today" and the times in reports use it.
KAZAKHSTAN = timezone(timedelta(hours=5))

# How often the fact checker may send claims back before the result is shown as it is.
MAX_REWORK_CYCLES = 2

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

# The act identifier in adilet URLs, for example K1500000414 or K950001000_.
ActId = Annotated[str, StringConstraints(pattern=r"^[A-Z][0-9A-Z_]{10}$")]

# Inserted articles carry a suffix: 26-1, 146-5.
ArticleNumber = Annotated[str, StringConstraints(pattern=r"^\d+(-\d+)*$")]


class Language(StrEnum):
    """Language codes as adilet spells them."""

    KZ = "kaz"
    RU = "rus"
    EN = "eng"

    @property
    def quotable(self) -> bool:
        """English editions are marked "Unofficial translation", so quotes come from KZ or RU."""
        return self is not Language.EN


class AgentId(StrEnum):
    ORCHESTRATOR = "orchestrator"
    LEGAL_RESEARCHER = "legal_researcher"
    RETRIEVAL = "retrieval"
    LEGAL_ANALYST = "legal_analyst"
    CONTRACT_REVIEWER = "contract_reviewer"
    COMPLIANCE = "compliance"
    RISK_ANALYST = "risk_analyst"
    FACT_CHECKER = "fact_checker"
    LEGAL_WRITER = "legal_writer"
