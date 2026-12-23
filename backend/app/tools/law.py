"""The two tools for looking things up in the legislation. Both only read.

The date is taken from the task and not from the model, so an agent cannot look at the law of another day.
"""

from typing import Annotated, Literal

from pydantic import Field

from app.agents.retrieval import RetrievalAgent
from app.agents.views import EvidenceView
from app.harness.contracts import RetrievalQuery, SideEffect, ToolSpec
from app.harness.tools import Tool, ToolContext, ToolFailed
from app.ports import SearchUnavailable, StoreUnavailable
from app.schemas.base import ActId, ArticleNumber, Language, NonEmpty, Schema
from app.schemas.run import Failure

LawLanguage = Literal[Language.KZ, Language.RU]


class SearchInput(Schema):
    text: Annotated[NonEmpty, Field(description="What the provision regulates, in five to fifteen words.")]
    languages: Annotated[
        tuple[LawLanguage, ...],
        Field(
            min_length=1, description="Languages of the texts to search. The query may be in any language."
        ),
    ]
    act_id: Annotated[
        ActId | None, Field(description="Search only this act. Null searches all acts in the list.")
    ]
    limit: Annotated[
        int, Field(ge=1, le=10, description="How many articles to return. Five is a good start.")
    ]


class ArticleInput(Schema):
    act_id: Annotated[ActId, Field(description="ID of the act, from the list of acts or from evidence.")]
    article: Annotated[ArticleNumber, Field(description='Number of the article, such as "26" or "26-1".')]
    language: LawLanguage


class LawResult(Schema):
    results: tuple[EvidenceView, ...]
    note: str | None = None


SEARCH_LAW = ToolSpec(
    name="search_law",
    description=(
        "Searches the legislation by meaning and by words. Returns articles, the best match first, in the "
        "edition for the date of this request. Use it to find provisions on a subject. If you already know "
        "the act and the number, use get_article. Of a long article only the matching part is returned; then "
        '"complete" is false, and get_article gives the whole text.'
    ),
    input_model=SearchInput,
    output_model=LawResult,
    side_effect=SideEffect.READ,
    timeout_s=30,
    max_result_chars=80_000,
)
GET_ARTICLE = ToolSpec(
    name="get_article",
    description=(
        "Returns one article by its number, complete and with the publisher's notes, in the edition for the "
        "date of this request. Use it to read a provision that another one refers to, or to check whether an "
        "article that somebody named is in our copy."
    ),
    input_model=ArticleInput,
    output_model=LawResult,
    side_effect=SideEffect.READ,
    timeout_s=15,
    max_result_chars=80_000,
)

_NOTHING = "Nothing was found in our copy of the law. This does not prove that no such rule exists."
_NO_ARTICLE = (
    "Our copy has no such article for this date. Either the number is wrong, or the article was excluded or "
    "added later, or our copy is incomplete."
)


def law_tools(retrieval: RetrievalAgent) -> list[Tool]:
    async def find(query: RetrievalQuery, context: ToolContext, if_empty: str) -> LawResult:
        try:
            hits = await retrieval.find(context.session, context.agent, query, context.span)
        except (SearchUnavailable, StoreUnavailable) as error:
            raise ToolFailed(Failure.UNAVAILABLE, "The search is not available right now.") from error
        views = tuple(EvidenceView.of(hit.evidence, query.as_of, hit.passage) for hit in hits)
        return LawResult(results=views, note=None if views else if_empty)

    async def search(arguments: SearchInput, context: ToolContext) -> LawResult:
        query = RetrievalQuery(
            text=arguments.text,
            as_of=context.session.state.request.as_of,
            languages=arguments.languages,
            act_id=arguments.act_id,
            limit=arguments.limit,
        )
        return await find(query, context, _NOTHING)

    async def article(arguments: ArticleInput, context: ToolContext) -> LawResult:
        query = RetrievalQuery(
            text=f"article {arguments.article}",
            as_of=context.session.state.request.as_of,
            languages=(arguments.language,),
            act_id=arguments.act_id,
            article=arguments.article,
        )
        return await find(query, context, _NO_ARTICLE)

    return [Tool(SEARCH_LAW, search), Tool(GET_ARTICLE, article)]
