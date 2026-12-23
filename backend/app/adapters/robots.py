"""Reads robots.txt the way large search engines do: among the rules that match, the longest one wins.

Python's own ``urllib.robotparser`` takes the first match and does not know ``*`` and ``$``. The file of
adilet.zan.kz needs both.
"""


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
    """``*`` stands for any characters. As a regular expression, a line with many stars could take forever."""
    first, *others = pattern.removesuffix("$").split("*")
    if not path.startswith(first):
        return False
    last = others.pop() if others and pattern.endswith("$") else None
    position = len(first)
    for part in others:
        found = path.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    if last is not None:
        return path.endswith(last) and len(path) - len(last) >= position
    return not pattern.endswith("$") or position == len(path)
