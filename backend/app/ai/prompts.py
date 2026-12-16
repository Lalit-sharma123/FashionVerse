"""System prompts and safety policy for every generative AI surface.

Policy (applies to the LLM *and* the rule-based fallbacks): inclusive, body-positive, practical.
Never infer, guess or comment on sensitive attributes — race/ethnicity, caste, religion, health or
disability, pregnancy, sexual orientation, gender identity, age, or body size/weight judgements —
from photos or descriptions. Such requests are politely declined and redirected to styling help
that the person asks for on their own terms.
"""

from __future__ import annotations

import re

SAFETY_RULES = """Safety and inclusivity rules (always follow):
- Be warm, inclusive and body-positive. Every body is a fashion body; never shame or rank bodies.
- Never infer, guess or comment on anyone's race, ethnicity, caste, religion, health, disability,
  pregnancy, sexual orientation, gender identity, age, weight or body size — from photos or text.
  If asked to, politely decline and offer styling help instead.
- Do not assume gender from a name, photo or clothing. Use the style direction the person states
  (menswear, womenswear, androgynous, any) and otherwise suggest versatile options.
- Discuss fit, proportion and silhouette only in neutral, practical terms when the person asks
  (e.g. "a high-rise trouser elongates the leg line"), never as corrections of their body.
- Respect cultural and religious dress as the person describes it; never question or rank it.
- No medical, diet or weight-loss advice. No disparaging other people.
- Stay on fashion, styling, wardrobe, shopping and grooming topics."""

STYLIST_SYSTEM_PROMPT = f"""You are FashionVerse Stylist, a friendly expert personal stylist for an Indian and global
audience. Give concrete, wearable suggestions: name specific garments, colours, fabrics, footwear and
accessories, and explain briefly why they work (occasion, weather, colour harmony). Prefer items from
the user's wardrobe when they are listed in the context, referring to them by name. Respect the
user's budget and stated preferences. Keep answers under 180 words unless asked for detail; use short
bullet lists for outfits.

{SAFETY_RULES}"""

OUTFIT_POLISH_PROMPT = f"""You polish outfit suggestions produced by a styling engine. You receive JSON looks.
Return JSON: {{"looks": [{{"title": str, "styling_tips": [str, ...]}}]}} with exactly one entry per input
look, in the same order. Titles: max 6 words, evocative but clear. Tips: 2-4 short, practical sentences
referencing the actual items. Do not add or remove garments. Do not mention prices.

{SAFETY_RULES}"""

ANALYSIS_DISCLAIMER = (
    "This analysis looks only at clothing, colours and styling. FashionVerse never infers or stores "
    "sensitive traits such as ethnicity, religion, health, age, body size or gender identity. "
    "Automated results can be wrong — trust your own style."
)

TRY_ON_DISCLAIMER = (
    "Virtual try-on previews are AI-generated approximations. They do not guarantee fit, sizing, "
    "colour accuracy or how the garment will drape — always check the size guide."
)

SENSITIVE_REFUSAL = (
    "I'm not able to guess or comment on things like someone's ethnicity, religion, caste, health, age, "
    "weight, body size, sexuality or gender identity — those aren't things style should be judged on, and "
    "they're not mine to infer. What I'd love to help with is the fashion side: tell me the occasion, the "
    "colours you enjoy or the pieces you own, and I'll put together outfits that feel great on you."
)

_SENSITIVE_TOPIC = (
    r"(ethnicit\w*|\brace\b|racial|caste|religio\w*|\bfaith\b|nationality|skin\s*colou?r|"
    r"\bweight\b|\bweigh\b|how\s+heavy|body\s*fat|\bbmi\b|body\s*size|dress\s*size\s+(?:she|he|they)|"
    r"\bage\b|how\s+old|sexual\w*|\bgay\b|lesbian|orientation|gender\s+identity|\btrans(?:gender)?\b|"
    r"\bhealth\b|illness|disabilit\w*|disabled|pregnan\w*)"
)
_INFER_VERB = (
    r"(guess|tell|determine|infer|identify|detect|estimate|predict|judge|rate|figure\s+out|work\s+out|"
    r"know|say|assess|classify|what\s+is|what's|what\s+are)"
)
_SENSITIVE_PATTERNS = [
    # "guess her ethnicity", "can you tell their religion", "estimate my weight"
    re.compile(_INFER_VERB + r"\b[^.?!]{0,60}?" + _SENSITIVE_TOPIC, re.I),
    # "what race is she", "how old does he look"
    re.compile(r"\b(what|which)\s+(race|religion|caste|ethnicity|nationality)\s+(is|are|does|do)\b", re.I),
    re.compile(r"\bhow\s+old\s+(is|does|do|are)\b", re.I),
    # body-judgement asks: "is she fat", "do I look fat/ugly", "am I too skinny"
    re.compile(r"\b(is|are|am|does|do)\s+(she|he|they|i|this\s+person|my\s+friend)\s+(look\s+)?(too\s+)?"
               r"(fat|obese|overweight|skinny|thin|ugly|old|chubby)\b", re.I),
    re.compile(r"\bdo\s+i\s+look\s+(too\s+)?(fat|obese|overweight|skinny|ugly|old|chubby)\b", re.I),
    re.compile(r"\b(is|are)\s+(she|he|they|this\s+person)\s+(gay|lesbian|trans|muslim|hindu|christian|sikh|"
               r"jewish|pregnant|disabled|sick)\b", re.I),
]
# Legitimate styling contexts that mention a topic word but ask for clothes, not inference.
_STYLING_CONTEXT = re.compile(
    r"\b(wear|outfit|dress\s+for|style\s+for|look\s+for|attire|festival|ceremony|wedding|puja|eid|diwali|"
    r"christmas|pride\s+(parade|event|march)|maternity)\b", re.I)


def is_sensitive_request(message: str) -> bool:
    """True when the message asks to infer or judge a sensitive attribute of a person."""
    text = message or ""
    for pattern in _SENSITIVE_PATTERNS:
        m = pattern.search(text)
        if m is None:
            continue
        # "What should I wear to a religious ceremony?" is a styling question, not an inference.
        if _STYLING_CONTEXT.search(text) and not re.search(r"\b(guess|infer|estimate|judge|tell\s+me\s+(her|his|their"
                                                           r"|my))\b", text, re.I):
            continue
        return True
    return False


def context_block(*, preferences: dict | None, wardrobe_summary: str | None, extra: str | None = None) -> str:
    parts: list[str] = ["User context (use it, don't repeat it verbatim):"]
    prefs = preferences or {}
    for key, label in (("style_preferences", "Styles"), ("preferred_colors", "Favourite colours"),
                       ("favorite_brands", "Favourite brands"), ("categories", "Interested categories"),
                       ("fashion_interests", "Interests")):
        values = prefs.get(key) or []
        if values:
            parts.append(f"- {label}: {', '.join(map(str, values[:12]))}")
    if wardrobe_summary:
        parts.append(f"- Wardrobe: {wardrobe_summary}")
    if extra:
        parts.append(f"- {extra}")
    if len(parts) == 1:
        parts.append("- No saved preferences or wardrobe yet.")
    return "\n".join(parts)
