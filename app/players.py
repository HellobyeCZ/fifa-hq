"""One name per player across tournaments. The old spreadsheets spelled some players several ways."""

OWN_GOAL = "own goal"

# lower-cased spelling -> canonical name (canonical names map to themselves so any casing matches)
ALIASES = {
    "jakub 1": "Jakub1", "jakub1": "Jakub1",
    "jakub 2": "Jakub2", "jakub2": "Jakub2",
    "marco1": "Marco", "marco 1": "Marco", "marco": "Marco",
    "martin2": "Martin", "martin 2": "Martin", "martin": "Martin",
    OWN_GOAL: OWN_GOAL,
}


def canonical(name: str, context: dict[str, str] | None = None) -> str:
    """Canonical spelling of a player's name. `context` holds aliases valid for one tournament only."""
    n = " ".join((name or "").split())
    low = n.lower()
    if context and low in context:
        return context[low]
    return ALIASES.get(low, n)


# The spreadsheets spelled some clubs several ways. lower-cased spelling -> club name used everywhere.
CLUB_ALIASES = {
    "aston vila": "Aston Villa", "aston villa": "Aston Villa",
    "lille": "Lille", "losc lille": "Lille",
    "espanyol": "Espanyol", "rcd espanyol": "Espanyol",
    "porto": "FC Porto", "fc porto": "FC Porto",
    "marseille": "Marseille", "olympique mars": "Marseille", "olympique de marsella": "Marseille",
    "olympique de marseille": "Marseille",
    "fenerbache": "Fenerbahçe", "fenerbahce": "Fenerbahçe",
    "that team from letna": "Sparta Prague",   # Letná is Sparta's ground
}


def canonical_club(name: str) -> str:
    n = " ".join((name or "").split())
    return CLUB_ALIASES.get(n.lower(), n)
