"""Counting what a run uses, and refusing the call that would pass a limit.

Steps of one task can run side by side. So a call first reserves its worst case, in its own meter and in
the task's meter, and settles the real numbers afterwards. Otherwise two calls could each see enough
budget left and overspend it together.
"""

import time
from collections.abc import Callable
from types import TracebackType
from typing import Self

from app.schemas.run import Budget, Usage


class LimitReached(Exception):
    def __init__(self, *limits: str) -> None:
        super().__init__(", ".join(limits))
        self.limits = limits


class Meter:
    def __init__(
        self,
        budget: Budget,
        used: Usage | None = None,
        parent: "Meter | None" = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._budget = budget
        self._used = used or Usage()
        self._parent = parent
        self._clock = clock
        self._started = clock()
        self._open: dict[int, Usage] = {}

    @property
    def usage(self) -> Usage:
        return self._used.plus(Usage(seconds=max(0.0, self._clock() - self._started)))

    @property
    def seconds_left(self) -> float:
        own = self._budget.max_seconds - self.usage.seconds
        return max(0.0, own if self._parent is None else min(own, self._parent.seconds_left))

    def _chain(self) -> "tuple[Meter, ...]":
        return (self, *(self._parent._chain() if self._parent else ()))

    def reserve(self, worst: Usage) -> "Reservation":
        """Set the worst case aside, or raise ``LimitReached`` if it does not fit here or in a parent."""
        meters = self._chain()
        passed: dict[str, None] = {}
        for meter in meters:
            planned = meter.usage.plus(worst)
            for reserved in meter._open.values():
                planned = planned.plus(reserved)
            passed |= dict.fromkeys(planned.over(meter._budget))
        if passed:
            raise LimitReached(*passed)
        return Reservation(meters, worst)


class Reservation:
    """Use as ``with meter.reserve(worst) as call: call.settle(actual)``. Unsettled means nothing was used."""

    def __init__(self, meters: tuple[Meter, ...], worst: Usage) -> None:
        self._meters = meters
        self._actual = Usage()
        for meter in meters:
            meter._open[id(self)] = worst

    def settle(self, actual: Usage) -> None:
        self._actual = actual

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        for meter in self._meters:
            del meter._open[id(self)]
            meter._used = meter._used.plus(self._actual)
