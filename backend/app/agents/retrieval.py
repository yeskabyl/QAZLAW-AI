"""The Retrieval Agent: finds provisions in our copy of the law. It is code and uses no language model.

It is the only one that may add evidence to a task. So whatever another agent cites was really found, in the
edition for the date of the request, and its number, link and dates come from the database.
"""

from app.harness.contracts import AgentSpec, RetrievalQuery, RunResult
from app.harness.session import TaskSession
from app.harness.trace import OpenSpan
from app.ports import LawIndex
from app.schemas.base import AgentId, NonEmpty, Schema
from app.schemas.legal import SearchHit
from app.schemas.run import Budget, Outcome, Usage
from app.schemas.state import EvidenceFound

ROLE = "Search the legislation and return articles as evidence, each in the edition for the requested date."


class RetrievalResult(Schema):
    evidence_ids: tuple[NonEmpty, ...]


SPEC = AgentSpec(
    agent_id=AgentId.RETRIEVAL,
    role=ROLE,
    model=None,
    input_model=RetrievalQuery,
    output_model=RetrievalResult,
    budget=Budget(max_turns=1, max_tool_calls=0, max_input_tokens=0, max_output_tokens=0, max_seconds=30),
    reads_untrusted=False,
)


class RetrievalAgent:
    def __init__(self, law: LawIndex) -> None:
        self._law = law

    async def find(
        self, session: TaskSession, sender: AgentId, query: RetrievalQuery, caller: OpenSpan | None = None
    ) -> tuple[SearchHit, ...]:
        """Answer one query and record what was found. A query with an article number is an exact lookup."""
        question = await session.send(sender, AgentId.RETRIEVAL, query)
        async with session.tracer.span(
            "agent_run", AgentId.RETRIEVAL.value, agent=AgentId.RETRIEVAL, parent=caller
        ):
            hits = await self._look_up(query) if query.article else tuple(await self._law.search(query))
            new = tuple(
                hit.evidence for hit in hits if hit.evidence.evidence_id not in session.state.evidence
            )
            seqs = await session.record((AgentId.RETRIEVAL, EvidenceFound(evidence=new))) if new else ()
        answer = RunResult(outcome=Outcome.COMPLETED, usage=Usage(), event_seqs=seqs)
        await session.send(AgentId.RETRIEVAL, sender, answer, in_reply_to=question)
        # The recorded version counts, also if the source was checked again in the meantime.
        known = session.state.evidence
        return tuple(hit.model_copy(update={"evidence": known[hit.evidence.evidence_id]}) for hit in hits)

    async def _look_up(self, query: RetrievalQuery) -> tuple[SearchHit, ...]:
        if query.act_id is None or query.article is None:
            raise ValueError("an exact lookup needs an act and an article")
        found = [
            await self._law.article(query.act_id, query.article, language, query.as_of)
            for language in query.languages
        ]
        return tuple(SearchHit(evidence=item) for item in found if item is not None)
