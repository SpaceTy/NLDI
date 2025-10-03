from __future__ import annotations

from typing import Iterable, Tuple

DANGEROUS_KEYWORDS = {
    "ban",
    "kick",
    "purge",
    "bulk delete",
    "delete messages",
    "delete many",
    "wipe",
    "nuke",
    "prune",
    "remove role",
    "grant admin",
    "administrator",
    "timeout",
    "mute all",
    "dm all",
    "move all",
    "mass role",
    "role assignment",
    "add roles",
    "give everyone",
    "all members",
    "bulk role",
}


def assess_risk(plan: str, code: str) -> Tuple[bool, str, list[str]]:
    text = f"{plan}\n{code}".lower()
    hits: list[str] = []
    for term in DANGEROUS_KEYWORDS:
        if term in text:
            hits.append(term)
    requires = len(hits) > 0
    summary = "Potentially risky actions: " + ", ".join(hits) if requires else "Low risk"
    return requires, summary, hits
