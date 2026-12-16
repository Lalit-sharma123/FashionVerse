"""Lightweight text moderation: spam/scam heuristics and a configurable blocklist.

Returns a verdict; callers decide whether to reject (`block`) or accept and queue for review (`flag`).
An ML moderation model can be plugged in behind `moderate_text` without changing callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_PHONE = re.compile(r"(?:\+?\d[\d\s-]{8,}\d)")
_REPEAT = re.compile(r"(.)\1{9,}")
_SCAM = re.compile(
    r"\b(free\s+followers|guaranteed\s+profit|crypto\s+giveaway|double\s+your\s+money|"
    r"send\s+(?:your\s+)?otp|share\s+(?:your\s+)?otp|lottery\s+winner|dm\s+for\s+promo)\b",
    re.I,
)
# Severe slurs/abuse terms are maintained as a deployment-configurable list; this is a minimal seed.
_BLOCKLIST = re.compile(r"\b(kill\s+yourself|kys)\b", re.I)


@dataclass
class Verdict:
    action: str  # "allow" | "flag" | "block"
    reasons: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.action != "block"


def moderate_text(text: str, *, allow_links: bool = True) -> Verdict:
    reasons: list[str] = []
    if not text:
        return Verdict("allow")
    if _BLOCKLIST.search(text):
        return Verdict("block", ["abusive_language"])
    if _SCAM.search(text):
        reasons.append("scam_pattern")
    links = _URL.findall(text)
    if links and not allow_links:
        reasons.append("links_not_allowed")
    if len(links) > 3:
        reasons.append("too_many_links")
    if _REPEAT.search(text):
        reasons.append("repeated_characters")
    if len(_PHONE.findall(text)) > 1:
        reasons.append("contact_spam")
    letters = [c for c in text if c.isalpha()]
    if len(letters) > 20 and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        reasons.append("shouting")
    if "scam_pattern" in reasons or "links_not_allowed" in reasons:
        return Verdict("block", reasons)
    return Verdict("flag" if reasons else "allow", reasons)
