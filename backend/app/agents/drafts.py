"""Claims as a model writes them, and how they become claims of the task.

The Legal Analyst and the Compliance Agent share this. In a second round they get their failed claims back
and must answer for each one: correct it under the same key, or withdraw it.
"""

from collections.abc import Collection, Mapping, Sequence

from pydantic import ValidationError

from app.harness.tools import describe
from app.schemas.base import AgentId, NonEmpty, Schema
from app.schemas.claims import Claim, ClaimKind, classify
from app.schemas.legal import Citation


class ClaimDraft(Schema):
    key: NonEmpty  # a short name such as "c1", unique within this result
    kind: ClaimKind
    text: NonEmpty
    citations: tuple[Citation, ...]
    depends_on: tuple[NonEmpty, ...]  # keys of the claims it builds on


class Correction(Schema):
    """A claim that the fact checker sent back."""

    claim: ClaimDraft
    problem: NonEmpty


class Round:
    """The claims of one step in one round. ``step_id`` keeps the keys of different steps apart."""

    def __init__(self, step_id: str, author: AgentId, known: Mapping[str, Claim]) -> None:
        self._prefix = f"{step_id}."
        self._author = author
        self._known = known
        self._own = {key: claim for key, claim in known.items() if key.startswith(self._prefix)}

    def corrections(self, problems: Mapping[str, str]) -> tuple[Correction, ...]:
        return tuple(
            Correction(claim=self._draft(claim), problem=problems[key])
            for key, claim in self._own.items()
            if key in problems
        )

    def _draft(self, claim: Claim) -> ClaimDraft:
        return ClaimDraft(
            key=claim.claim_id.removeprefix(self._prefix),
            kind=claim.kind,
            text=claim.text,
            citations=claim.citations,
            depends_on=tuple(key.removeprefix(self._prefix) for key in claim.depends_on),
        )

    def problems(
        self,
        drafts: Sequence[ClaimDraft],
        withdrawn: Sequence[str],
        corrections: Sequence[Correction],
        evidence_ids: Collection[str],
    ) -> list[str]:
        """What is structurally wrong with a result. Whether the claims are true is not decided here."""
        keys = [draft.key for draft in drafts]
        found = [f"the key {key} is used more than once" for key in sorted(set(keys)) if keys.count(key) > 1]
        found += [f"{key} is both returned and withdrawn" for key in sorted(set(keys) & set(withdrawn))]
        own = {key.removeprefix(self._prefix) for key in self._own}
        found += [f"{key} cannot be withdrawn: there is no such claim" for key in sorted({*withdrawn} - own)]
        answered = {*keys, *withdrawn}
        found += [
            f"{item.claim.key} was sent back: correct it or withdraw it"
            for item in corrections
            if item.claim.key not in answered
        ]
        for draft in drafts:
            unknown = sorted({item.evidence_id for item in draft.citations} - set(evidence_ids))
            if unknown:
                found.append(f"{draft.key}: unknown evidence IDs {unknown}")
            try:
                self._claim(draft)
            except ValidationError as error:
                found += [f"{draft.key}: {problem}" for problem in describe(error)]
        if not found:
            try:
                classify(
                    {**self._known, **{claim.claim_id: claim for claim in self.claims(drafts)}}.values(), {}
                )
            except ValueError as error:
                found.append(str(error).replace(self._prefix, ""))
        return found

    def claims(self, drafts: Sequence[ClaimDraft], withdrawn: Sequence[str] = ()) -> tuple[Claim, ...]:
        taken_back = (self._own[self._prefix + key] for key in withdrawn)
        return (
            *map(self._claim, drafts),
            *(
                claim.model_copy(update={"revision": claim.revision + 1, "withdrawn": True})
                for claim in taken_back
            ),
        )

    def _claim(self, draft: ClaimDraft) -> Claim:
        claim_id = self._prefix + draft.key
        before = self._own.get(claim_id)
        return Claim(
            claim_id=claim_id,
            revision=before.revision + 1 if before else 1,
            author=self._author,
            kind=draft.kind,
            text=draft.text,
            citations=draft.citations,
            depends_on=tuple(self._prefix + key for key in draft.depends_on),
        )
