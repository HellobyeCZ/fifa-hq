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


# The 3-letter code EA FC shows for a club in the score display. Used to pre-fill a pair's code; editable on /hq.
CLUB_CODES = {
    "manchester city": "MCI", "man city": "MCI", "arsenal": "ARS", "liverpool": "LIV", "chelsea": "CHE",
    "manchester united": "MUN", "man united": "MUN", "tottenham": "TOT", "tottenham hotspur": "TOT",
    "newcastle": "NEW", "newcastle united": "NEW", "aston villa": "AVL", "wolves": "WOL", "brighton": "BHA",
    "everton": "EVE", "west ham": "WHU", "barcelona": "BAR", "fc barcelona": "BAR", "real madrid": "RMA",
    "atletico madrid": "ATM", "atlético madrid": "ATM", "sevilla": "SEV", "espanyol": "ESP", "milan": "MIL",
    "ac milan": "MIL", "inter": "INT", "juventus": "JUV", "napoli": "NAP", "fiorentina": "FIO", "torino": "TOR",
    "roma": "ROM", "lazio": "LAZ", "bayern": "FCB", "bayern munich": "FCB", "dortmund": "BVB",
    "borussia dortmund": "BVB", "wolfsburg": "WOB", "leverkusen": "B04", "psg": "PSG", "paris saint-germain": "PSG",
    "lille": "LIL", "monaco": "MON", "marseille": "OM", "lyon": "OL", "nice": "NIC", "ogc nice": "NIC",
    "psv": "PSV", "ajax": "AJA", "feyenoord": "FEY", "fc porto": "POR", "porto": "POR", "benfica": "BEN",
    "sporting": "SCP", "galatasaray": "GAL", "fenerbahçe": "FEN", "sparta prague": "SPA",
}


def guess_code(club: str) -> str:
    """Best guess at a club's code in the score display; the first three letters if it isn't known."""
    c = canonical_club(club)
    if not c:
        return ""
    return CLUB_CODES.get(c.lower()) or "".join(ch for ch in c.upper() if ch.isalnum())[:3]
