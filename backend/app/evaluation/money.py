"""A limit in dollars for measurements that ask a language model."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from app.schemas.run import Budget, Usage

# Dollars for a million input tokens, as published in December 2026. Output costs five times as much.
PRICES = {"claude-opus-5-6": 4.0, "claude-opus-5-5": 4.0, "claude-sonnet-5-6": 2.0, "claude-fable-5-2": 8.0}
# Writing to the cache costs a quarter more, and the provider can repeat a refused request on another model.
_MARGIN = 1.25


class NoMoneyLeft(Exception):
    """The worst price of the next case does not fit any more."""


@dataclass
class Bill:
    usage: Usage = field(default_factory=Usage)


class Purse:
    """The worst price of a case is set aside before the case starts. So the limit is never passed."""

    def __init__(self, limit: float, price: float) -> None:
        self.limit, self.spent = limit, 0.0
        self.was_too_small = False
        self._price = price
        self._set_aside: list[float] = []
        self._settled = asyncio.Condition()

    def price_of(self, usage: Usage) -> float:
        return _MARGIN * usage.units * self._price / 1_000_000

    @asynccontextmanager
    async def pay(self, budget: Budget) -> AsyncIterator[Bill]:
        """Wait until the worst case fits. Raises ``NoMoneyLeft`` if that cannot happen any more."""
        most = Usage(input_tokens=budget.max_input_tokens, output_tokens=budget.max_output_tokens)
        worst = self.price_of(most)
        async with self._settled:
            await self._settled.wait_for(lambda: self._has(worst) or not self._set_aside)
            if not self._has(worst):
                self.was_too_small = True
                raise NoMoneyLeft
            self._set_aside.append(worst)
        bill = Bill()
        try:
            yield bill
        finally:
            async with self._settled:
                self._set_aside.remove(worst)
                self.spent += self.price_of(bill.usage)
                self._settled.notify_all()

    def _has(self, amount: float) -> bool:
        return self.spent + sum(self._set_aside) + amount <= self.limit
