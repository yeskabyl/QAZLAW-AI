"""Reads robots.txt the way large search engines do: among the rules that match, the longest one wins.

Python's own ``urllib.robotparser`` takes the first match and does not know ``*`` and ``$``. The file of
adilet.zan.kz needs both.
"""

import re


class RobotRules:
    """The rules for robots that the file does not name."""

    def __init__(self, text: str) -> None:
        self._rules = _general_rules(text)

    def allows(self, path: str) -> bool:
        """``path`` includes the query, because rules can refer to it."""
        matching = [(len(pattern), allow) for pattern, allow in self._rules if _matches(pattern, path)]
        return max(matching, default=(0, True))[1]  # equally long: "allow" wins


def _general_rules(text: str) -> list[tuple[str, bool]]:
    rules: list[tuple[str, bool]] = []
    agents: set[str] = set()
    group_is_open = False  # several "User-agent" lines in a row share one group of rules
    for line in text.splitlines():
        name, separator, value = line.split("#", 1)[0].partition(":")
        name, value = name.strip().lower(), value.strip()
        if not separator:
            continue
        if name == "user-agent":
            if not group_is_open:
                agents = set()
            agents.add(value)
            group_is_open = True
        elif name in ("allow", "disallow"):
            group_is_open = False
            if "*" in agents and value:  # an empty value forbids nothing
                rules.append((value, name == "allow"))
    return rules


def _matches(pattern: str, path: str) -> bool:
    ends = pattern.endswith("$")
    expression = ".*".join(re.escape(part) for part in pattern.removesuffix("$").split("*"))
    return re.match(expression + ("$" if ends else ""), path) is not None
