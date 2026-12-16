"""Rule-based outfit engine and conversational fallback stylist.

The structure of every generated outfit comes from here (an LLM may only polish titles/tips), so the
output is always valid and grounded in the user's real wardrobe:

  * slots: top, bottom, one_piece, outerwear, footwear, bag, accessory
  * occasion rules: wedding, office, college, casual, party, festive, date, travel, gym
  * season/weather rules: temperature band (hot/warm/mild/cold) + rain
  * budget: split across slots that must be bought, used to pick shoppable products
  * colour harmony via `app.services.color`

Style direction (menswear / womenswear / any) is only ever what the user states — never inferred.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.ai.prompts import SENSITIVE_REFUSAL, is_sensitive_request
from app.services import color as colorsvc

SLOTS = ("top", "bottom", "one_piece", "outerwear", "footwear", "bag", "accessory")
WARDROBE_CATEGORIES = ("shirts", "t_shirts", "jeans", "trousers", "dresses", "skirts", "jackets", "coats", "shoes",
                       "bags", "watches", "accessories", "ethnic_wear", "sportswear", "other")
OCCASIONS = ("wedding", "office", "college", "casual", "party", "festive", "date", "travel", "gym")
PRESENTATIONS = ("any", "menswear", "womenswear")

CATEGORY_SLOT = {
    "shirts": "top", "t_shirts": "top", "jeans": "bottom", "trousers": "bottom", "skirts": "bottom",
    "dresses": "one_piece", "ethnic_wear": "one_piece", "jackets": "outerwear", "coats": "outerwear",
    "shoes": "footwear", "bags": "bag", "watches": "accessory", "accessories": "accessory", "sportswear": "top",
}
_SPORT_BOTTOM = re.compile(r"short|jogger|legging|track|pant|tight|bottom", re.I)

# Budget share per slot when several pieces must be bought.
SLOT_BUDGET_WEIGHT = {"one_piece": 6, "top": 3, "bottom": 3, "outerwear": 3, "footwear": 2.5, "bag": 1.5,
                      "accessory": 1}

_COLOR_SYNONYMS = {
    "gray": "grey", "off white": "ivory", "off-white": "ivory", "offwhite": "ivory", "khaki": "beige",
    "burgundy": "maroon", "wine": "maroon", "peach": "blush", "light blue": "sky blue", "dark blue": "navy",
    "golden": "gold", "light pink": "blush", "dark green": "olive", "emerald": "green", "sea green": "teal",
    "coral": "orange", "lilac": "lavender", "indigo": "denim", "mauve": "lavender", "fuchsia": "magenta",
}


def normalise_color(name: str | None) -> str | None:
    if not name:
        return None
    n = re.sub(r"\s+", " ", str(name).strip().lower().replace("_", " "))
    return _COLOR_SYNONYMS.get(n, n) or None


# ---------------------------------------------------------------- occasion rules
G = tuple[str, str]  # (generic item name, presentation: any|menswear|womenswear)


@dataclass(frozen=True)
class OccasionRule:
    label: str
    formality: int  # 1 (very casual) .. 5 (black tie / wedding)
    structures: tuple[str, ...]  # "separates" and/or "one_piece"
    categories: dict[str, tuple[str, ...]]  # slot -> wardrobe categories, best first
    generic: dict[str, tuple[G, ...]]
    footwear: tuple[G, ...]
    accessories: tuple[str, ...]
    palettes: tuple[tuple[str, ...], ...]
    tips: tuple[str, ...]
    titles: tuple[str, ...]
    needs_bag: bool = True


_A, _M, _W = "any", "menswear", "womenswear"

RULES: dict[str, OccasionRule] = {
    "wedding": OccasionRule(
        "wedding", 5, ("one_piece", "separates"),
        {"one_piece": ("ethnic_wear", "dresses"), "top": ("shirts", "ethnic_wear"), "bottom": ("trousers", "skirts"),
         "outerwear": ("jackets", "coats"), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories")},
        {"one_piece": (("embroidered kurta set", _A), ("silk saree", _W), ("lehenga set", _W),
                       ("sherwani", _M), ("anarkali set", _W), ("bandhgala suit", _M)),
         "top": (("silk kurta", _A), ("brocade shirt", _A)),
         "bottom": (("tailored churidar or trousers", _A), ("flared silk skirt", _W)),
         "outerwear": (("nehru jacket", _A), ("embroidered shrug", _W))},
        (("embroidered juttis", _A), ("mojaris", _M), ("block-heel sandals", _W), ("polished loafers", _A)),
        ("statement earrings or a brooch", "a classic watch", "a pocket square or dupatta pin"),
        (("maroon", "gold", "ivory"), ("emerald", "gold", "cream"), ("blush", "silver", "ivory"),
         ("navy", "gold", "cream")),
        ("Rich fabrics — silk, brocade, velvet — read festive in photos.",
         "Check the dress code and avoid all-white or all-black unless the hosts suggest it.",
         "Comfortable footwear matters: wedding functions run long."),
        ("Regal wedding look", "Celebration-ready ensemble", "Elegant wedding guest look"),
    ),
    "office": OccasionRule(
        "office", 4, ("separates", "one_piece"),
        {"top": ("shirts", "t_shirts"), "bottom": ("trousers", "skirts", "jeans"), "one_piece": ("dresses",),
         "outerwear": ("jackets", "coats"), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories")},
        {"top": (("crisp cotton shirt", _A), ("fine-knit polo", _A), ("silk-blend blouse", _W)),
         "bottom": (("tailored trousers", _A), ("pleated midi skirt", _W), ("chinos", _A)),
         "one_piece": (("tailored sheath dress", _W), ("shirt dress", _W)),
         "outerwear": (("unstructured blazer", _A), ("trench coat", _A))},
        (("leather loafers", _A), ("derby shoes", _M), ("pointed flats", _W), ("block-heel pumps", _W)),
        ("a minimal leather watch", "a structured tote or laptop bag", "a slim belt matching your shoes"),
        (("navy", "white", "camel"), ("charcoal", "sky blue", "white"), ("beige", "white", "brown"),
         ("olive", "cream", "tan")),
        ("Fit beats price: tailor trousers to break just above the shoe.",
         "Match belt and shoe leather for a polished finish.",
         "Keep to two or three colours for a calm, professional palette."),
        ("Polished office look", "Smart workday edit", "Boardroom-ready separates"),
    ),
    "college": OccasionRule(
        "college", 2, ("separates", "one_piece"),
        {"top": ("t_shirts", "shirts", "sportswear"), "bottom": ("jeans", "trousers", "skirts"),
         "one_piece": ("dresses",), "outerwear": ("jackets",), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories")},
        {"top": (("graphic or plain cotton tee", _A), ("oversized shirt", _A), ("crop top", _W)),
         "bottom": (("straight-fit jeans", _A), ("cargo trousers", _A), ("denim skirt", _W)),
         "one_piece": (("t-shirt dress", _W),),
         "outerwear": (("denim jacket", _A), ("zip hoodie", _A))},
        (("white sneakers", _A), ("canvas shoes", _A), ("chunky sneakers", _A)),
        ("a roomy backpack", "a cap or simple chain", "a digital or sports watch"),
        (("white", "denim", "olive"), ("black", "white", "red"), ("grey", "navy", "mustard"),
         ("cream", "denim", "rust")),
        ("Comfort first: breathable cotton and shoes you can walk in all day.",
         "One statement piece (graphic tee, bold sneakers) is enough.",
         "Layers let you go from a cold classroom to a sunny campus."),
        ("Easy campus look", "Laid-back college fit", "Class-to-café outfit"),
    ),
    "casual": OccasionRule(
        "casual", 1, ("separates", "one_piece"),
        {"top": ("t_shirts", "shirts", "sportswear"), "bottom": ("jeans", "trousers", "skirts"),
         "one_piece": ("dresses",), "outerwear": ("jackets",), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories")},
        {"top": (("relaxed cotton tee", _A), ("linen shirt", _A), ("knit top", _W)),
         "bottom": (("relaxed jeans", _A), ("linen trousers", _A), ("midi skirt", _W)),
         "one_piece": (("cotton sundress", _W), ("shirt dress", _W)),
         "outerwear": (("overshirt", _A), ("light cardigan", _A))},
        (("white sneakers", _A), ("slip-on loafers", _A), ("flat sandals", _A)),
        ("a canvas tote or crossbody bag", "sunglasses", "a simple watch"),
        (("white", "denim", "beige"), ("olive", "white", "tan"), ("navy", "white", "red"),
         ("sky blue", "white", "beige")),
        ("Roll sleeves and cuff hems for an easy, intentional look.",
         "Neutral base + one colour keeps casual outfits effortless.",
         "Natural fabrics like cotton and linen stay comfortable all day."),
        ("Effortless everyday look", "Weekend casual edit", "Relaxed day-out outfit"),
    ),
    "party": OccasionRule(
        "party", 3, ("one_piece", "separates"),
        {"one_piece": ("dresses",), "top": ("shirts", "t_shirts"), "bottom": ("trousers", "jeans", "skirts"),
         "outerwear": ("jackets",), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("accessories", "watches")},
        {"one_piece": (("satin slip dress", _W), ("sequin mini dress", _W), ("jumpsuit", _A)),
         "top": (("satin or printed shirt", _A), ("fitted black tee", _A), ("sequin top", _W)),
         "bottom": (("slim black trousers", _A), ("dark jeans", _A), ("leather-look skirt", _W)),
         "outerwear": (("leather-look jacket", _A), ("velvet blazer", _A))},
        (("chelsea boots", _A), ("strappy heels", _W), ("sleek sneakers", _A)),
        ("a statement ring or chain", "a compact clutch or sling bag", "bold earrings"),
        (("black", "silver", "red"), ("navy", "gold", "black"), ("maroon", "black", "gold"),
         ("emerald", "black", "silver")),
        ("One shine element — satin, sequins or metallic — is enough.",
         "Darker palettes photograph well under party lighting.",
         "Choose shoes you can dance in."),
        ("Night-out party look", "After-dark statement outfit", "Party-ready edit"),
    ),
    "festive": OccasionRule(
        "festive", 4, ("one_piece", "separates"),
        {"one_piece": ("ethnic_wear", "dresses"), "top": ("ethnic_wear", "shirts"), "bottom": ("trousers", "skirts"),
         "outerwear": ("jackets",), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("accessories", "watches")},
        {"one_piece": (("cotton-silk kurta set", _A), ("printed saree", _W), ("anarkali kurta", _W),
                       ("kurta pyjama set", _M), ("sharara set", _W)),
         "top": (("festive kurta", _A), ("short kurti", _W)),
         "bottom": (("churidar", _A), ("palazzo pants", _W), ("dhoti pants", _A)),
         "outerwear": (("nehru jacket", _A), ("embroidered jacket", _A))},
        (("kolhapuri chappals", _A), ("embroidered juttis", _A), ("mojaris", _M)),
        ("oxidised or gold-tone jewellery", "a potli bag", "a classic watch"),
        (("mustard", "maroon", "gold"), ("orange", "pink", "gold"), ("green", "gold", "cream"),
         ("red", "gold", "ivory")),
        ("Festive dressing loves colour — pair a bright kurta with a contrasting dupatta or jacket.",
         "Breathable cotton-silk keeps you comfortable through long celebrations.",
         "Let one element carry the embroidery; keep the rest simple."),
        ("Festive celebration look", "Colourful festive ensemble", "Traditional festive edit"),
    ),
    "date": OccasionRule(
        "date", 3, ("separates", "one_piece"),
        {"top": ("shirts", "t_shirts"), "bottom": ("trousers", "jeans", "skirts"), "one_piece": ("dresses",),
         "outerwear": ("jackets",), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories")},
        {"top": (("soft knit polo", _A), ("silk-touch shirt", _A), ("wrap top", _W)),
         "bottom": (("tailored chinos", _A), ("dark straight jeans", _A), ("satin midi skirt", _W)),
         "one_piece": (("wrap midi dress", _W), ("slip dress", _W)),
         "outerwear": (("suede-look jacket", _A), ("light blazer", _A))},
        (("suede loafers", _A), ("minimal leather sneakers", _A), ("block heels", _W)),
        ("a subtle fragrance and a fine chain", "a small crossbody bag", "a classic watch"),
        (("navy", "white", "tan"), ("blush", "cream", "gold"), ("maroon", "black", "beige"),
         ("olive", "cream", "brown")),
        ("Dress one notch above the venue — it shows intent without trying too hard.",
         "Soft textures (knit, suede, satin) feel warm and approachable.",
         "Wear something you have worn before and feel confident in."),
        ("Date-night look", "Relaxed-romantic outfit", "Dinner date edit"),
    ),
    "travel": OccasionRule(
        "travel", 1, ("separates",),
        {"top": ("t_shirts", "shirts", "sportswear"), "bottom": ("jeans", "trousers", "sportswear"),
         "outerwear": ("jackets", "coats"), "footwear": ("shoes",), "bag": ("bags",),
         "accessory": ("watches", "accessories"), "one_piece": ("dresses",)},
        {"top": (("breathable cotton tee", _A), ("easy-iron shirt", _A)),
         "bottom": (("stretch travel trousers", _A), ("comfort-fit jeans", _A), ("joggers", _A)),
         "outerwear": (("packable jacket", _A), ("zip hoodie", _A))},
        (("cushioned sneakers", _A), ("slip-on sneakers", _A)),
        ("a crossbody bag for documents", "sunglasses", "a scarf that doubles as a wrap"),
        (("navy", "grey", "white"), ("black", "olive", "beige"), ("denim", "white", "tan")),
        ("Wrinkle-resistant, stretchy fabrics survive long journeys.",
         "Slip-on shoes speed up airport security.",
         "Pack around one neutral palette so every piece mixes."),
        ("Comfortable travel outfit", "Airport-to-arrival look", "Easy travel layers"),
    ),
    "gym": OccasionRule(
        "gym", 1, ("separates",),
        {"top": ("sportswear", "t_shirts"), "bottom": ("sportswear",), "outerwear": ("jackets",),
         "footwear": ("shoes",), "bag": ("bags",), "accessory": ("watches",), "one_piece": ()},
        {"top": (("moisture-wicking tee", _A), ("sports bra or tank", _W), ("training tank", _A)),
         "bottom": (("training shorts", _A), ("leggings or joggers", _A)),
         "outerwear": (("lightweight track jacket", _A),)},
        (("cross-training shoes", _A), ("running shoes", _A)),
        ("a fitness watch", "a gym bag", "a sweat towel and bottle"),
        (("black", "grey", "teal"), ("navy", "white", "orange"), ("charcoal", "lavender", "white")),
        ("Pick moisture-wicking synthetics or merino over cotton for sweaty sessions.",
         "Supportive, activity-specific shoes help prevent injury.",
         "Fit should allow full range of movement without riding up."),
        ("Training-ready gym fit", "Performance workout look", "Gym session essentials"),
        needs_bag=False,
    ),
}

# ---------------------------------------------------------------- weather / season


@dataclass
class WeatherContext:
    band: str  # hot | warm | mild | cold
    rain: bool = False
    temp_c: float | None = None
    condition: str | None = None
    source: str = "season"

    def seasons(self) -> set[str]:
        base = {"hot": {"summer"}, "warm": {"summer", "spring", "monsoon"}, "mild": {"spring", "autumn", "winter"},
                "cold": {"winter", "autumn"}}[self.band]
        return base | ({"monsoon"} if self.rain else set())


def weather_context(weather: dict[str, Any] | None, on: date | None = None) -> WeatherContext:
    """From explicit weather ({temp_c, condition}) or, failing that, the month (Indian climate)."""
    if weather:
        temp = weather.get("temp_c")
        cond = (weather.get("condition") or "").lower() or None
        rain = bool(cond and any(w in cond for w in ("rain", "drizzle", "storm", "thunder", "shower")))
        if temp is not None:
            t = float(temp)
            band = "hot" if t >= 30 else "warm" if t >= 22 else "mild" if t >= 14 else "cold"
            return WeatherContext(band, rain, t, cond, "weather")
        if cond and "snow" in cond:
            return WeatherContext("cold", False, None, cond, "weather")
        if rain:
            return WeatherContext("warm", True, None, cond, "weather")
    month = (on or date.today()).month
    if month in (4, 5, 6):
        return WeatherContext("hot")
    if month in (7, 8, 9):
        return WeatherContext("warm", rain=True)
    if month in (12, 1):
        return WeatherContext("cold")
    return WeatherContext("mild")


def weather_tips(w: WeatherContext) -> list[str]:
    tips = {
        "hot": "It's hot — choose breathable cotton or linen in lighter colours and loose fits.",
        "warm": "Warm weather: light layers and natural fabrics keep you comfortable.",
        "mild": "Mild weather is perfect for a light layer you can take off later.",
        "cold": "It's cold — layer a warm knit or thermal under an outer layer, and pick closed shoes.",
    }
    out = [tips[w.band]]
    if w.rain:
        out.append("Rain expected: skip suede and light-coloured hems, wear quick-dry fabrics and carry an umbrella.")
    return out


# ---------------------------------------------------------------- engine
@dataclass
class OutfitRequest:
    occasion: str
    style: str | None = None
    budget_paise: int | None = None
    colors: list[str] = field(default_factory=list)
    weather: dict[str, Any] | None = None
    on_date: date | None = None
    use_wardrobe: bool = True
    presentation: str = "any"
    avoid_colors: list[str] = field(default_factory=list)
    avoid_categories: list[str] = field(default_factory=list)
    preferred_colors: list[str] = field(default_factory=list)
    style_preferences: list[str] = field(default_factory=list)


def _item_slot(item: dict[str, Any]) -> str | None:
    cat = item.get("category")
    if cat == "sportswear":
        text_ = f"{item.get('subcategory') or ''} {item.get('name') or ''}"
        return "bottom" if _SPORT_BOTTOM.search(text_) else "top"
    return CATEGORY_SLOT.get(cat or "")


def _item_color(item: dict[str, Any]) -> str | None:
    c = normalise_color(item.get("color_primary"))
    if c:
        return c
    colors = item.get("colors") or []
    return normalise_color(colors[0]) if colors else None


def _season_ok(item: dict[str, Any], w: WeatherContext) -> bool:
    seasons = {str(s).lower() for s in (item.get("seasons") or [])}
    if not seasons or seasons & {"all", "all_season", "all-season", "all season", "any"}:
        return True
    return bool(seasons & w.seasons())


def _harmony_with(colors: list[str], candidate: str | None) -> int:
    if not candidate:
        return 70
    return int(colorsvc.harmony([*colors, candidate])["score"])


def _generic_options(options: tuple[G, ...], presentation: str) -> list[str]:
    if presentation == "any":
        names = [n for n, p in options if p == "any"]
    else:
        names = [n for n, p in options if p == presentation] + [n for n, p in options if p == "any"]
    return names or [n for n, _ in options]


class OutfitEngine:
    def __init__(self, req: OutfitRequest, wardrobe: list[dict[str, Any]]) -> None:
        if req.occasion not in RULES:
            raise ValueError(f"unknown occasion {req.occasion}")
        self.req = req
        self.rule = RULES[req.occasion]
        self.weather = weather_context(req.weather, req.on_date)
        avoid_c = {normalise_color(c) for c in req.avoid_colors}
        avoid_cat = set(req.avoid_categories)
        self.wardrobe = [
            i for i in (wardrobe if req.use_wardrobe else [])
            if i.get("is_available", True) and i.get("category") not in avoid_cat and _item_color(i) not in avoid_c
            and _season_ok(i, self.weather)
        ]
        self.avoid_colors = avoid_c
        self.used: dict[int, int] = {}

    # ---- palettes
    def _palette(self, look_index: int) -> list[str]:
        requested = [c for c in (normalise_color(x) for x in self.req.colors) if c and c not in self.avoid_colors]
        preferred = [c for c in (normalise_color(x) for x in self.req.preferred_colors)
                     if c and c not in self.avoid_colors]
        base = list(self.rule.palettes[look_index % len(self.rule.palettes)])
        if requested:
            anchor = requested[look_index % len(requested)]
            extra = [c for c in colorsvc.suggest_matches(anchor) if c not in self.avoid_colors and c != anchor]
            palette = [anchor, *[c for c in requested if c != anchor], *extra]
        elif preferred and look_index == 0:
            palette = [preferred[0], *[c for c in base if c != preferred[0]]]
        else:
            palette = base
        if self.weather.band == "hot" and not requested:
            # Lighter colours first when it is hot.
            light = {"white", "ivory", "cream", "beige", "sky blue", "mint", "blush", "lavender"}
            palette = sorted(palette, key=lambda c: 0 if c in light else 1)
        return [c for c in palette if c not in self.avoid_colors] or ["navy", "white", "beige"]

    # ---- selection
    def _candidates(self, slot: str) -> list[dict[str, Any]]:
        allowed = self.rule.categories.get(slot, ())
        out = []
        for i in self.wardrobe:
            cat = i.get("category")
            if cat not in allowed:
                continue
            if cat == "sportswear" and _item_slot(i) != slot:
                continue
            out.append(i)
        return out

    def _score(self, item: dict[str, Any], slot: str, chosen_colors: list[str], look_index: int) -> float:
        allowed = self.rule.categories.get(slot, ())
        cat = item.get("category")
        score = (len(allowed) - allowed.index(cat)) * 2.0 if cat in allowed else 0.0
        occasions = {str(o).lower() for o in (item.get("occasions") or [])}
        if self.req.occasion in occasions:
            score += 3
        color = _item_color(item)
        requested = {normalise_color(c) for c in self.req.colors}
        if color and color in requested:
            score += 3
        if color and color in {normalise_color(c) for c in self.req.preferred_colors}:
            score += 1.5
        score += _harmony_with(chosen_colors, color) / 20
        score -= self.used.get(int(item["id"]), 0) * 6
        # Deterministic rotation so each look surfaces different pieces.
        score -= ((int(item["id"]) + look_index) % 3) * 0.1
        return score

    def _pick(self, slot: str, chosen_colors: list[str], look_index: int) -> dict[str, Any] | None:
        cands = self._candidates(slot)
        if not cands:
            return None
        best = max(cands, key=lambda i: self._score(i, slot, chosen_colors, look_index))
        return best

    def _generic(self, slot: str, look_index: int, chosen_colors: list[str], palette: list[str]) -> dict[str, Any]:
        options = _generic_options(self.rule.generic.get(slot, ()), self.req.presentation) or [slot.replace("_", " ")]
        name = options[look_index % len(options)]
        if self.req.style:
            name = f"{self.req.style.lower()} {name}" if len(self.req.style) <= 20 else name
        color = self._color_for(slot, chosen_colors, palette)
        return {"slot": slot, "source": "generic", "ref_id": None, "name": name, "color": color, "image_url": None,
                "category": self._category_for_slot(slot)}

    def _category_for_slot(self, slot: str) -> str | None:
        allowed = self.rule.categories.get(slot, ())
        return allowed[0] if allowed else None

    def _color_for(self, slot: str, chosen: list[str], palette: list[str]) -> str:
        if slot in ("footwear", "bag", "accessory"):
            if self.rule.formality >= 4:
                options = ["gold", "tan", "black", "brown"] if self.req.occasion in ("wedding", "festive") else \
                    ["brown", "black", "tan"]
            else:
                options = ["white", "tan", "black"]
            options = [o for o in options if o not in self.avoid_colors] or ["black"]
            return max(options, key=lambda c: _harmony_with(chosen, c))
        unused = [c for c in palette if c not in chosen] or palette
        return max(unused, key=lambda c: (_harmony_with(chosen, c), -unused.index(c)))

    def _structure(self, look_index: int) -> str:
        structures = list(self.rule.structures)
        if self.req.presentation == "menswear" and "one_piece" in structures and self.req.occasion not in (
                "wedding", "festive"):
            structures.remove("one_piece")
        has_one_piece = any(_item_slot(i) == "one_piece" and i.get("category") in self.rule.categories.get(
            "one_piece", ()) for i in self.wardrobe)
        if "one_piece" in structures and self.req.presentation == "any" and not has_one_piece and \
                self.req.occasion not in ("wedding", "festive"):
            # Dress-only generic suggestions are a style choice we don't assume.
            structures.remove("one_piece")
        return structures[look_index % len(structures)] if structures else "separates"

    def _wants_outerwear(self) -> bool:
        if self.weather.band == "cold":
            return True
        if self.weather.band == "hot":
            return False
        return self.rule.formality >= 4 or self.weather.band == "mild" and self.req.occasion in ("travel", "college")

    def build_look(self, look_index: int) -> dict[str, Any]:
        palette = self._palette(look_index)
        structure = self._structure(look_index)
        slots = ["one_piece"] if structure == "one_piece" else ["top", "bottom"]
        if self._wants_outerwear():
            slots.append("outerwear")
        slots.append("footwear")
        if self.rule.needs_bag:
            slots.append("bag")
        slots.append("accessory")

        items: list[dict[str, Any]] = []
        chosen_colors: list[str] = []
        for slot in slots:
            picked = self._pick(slot, chosen_colors, look_index)
            if picked is not None:
                self.used[int(picked["id"])] = self.used.get(int(picked["id"]), 0) + 1
                item = {"slot": slot, "source": "wardrobe", "ref_id": int(picked["id"]),
                        "name": picked.get("name") or (picked.get("category") or slot).replace("_", " "),
                        "color": _item_color(picked), "image_url": picked.get("cutout_url") or picked.get("image_url"),
                        "category": picked.get("category")}
            elif slot == "accessory":
                continue  # accessories are listed as suggestions, not required pieces
            else:
                item = self._generic(slot, look_index, chosen_colors, palette)
            if item["color"]:
                chosen_colors.append(item["color"])
            items.append(item)

        footwear_item = next((i for i in items if i["slot"] == "footwear"), None)
        if self.weather.rain and footwear_item and footwear_item["source"] == "generic":
            footwear_item["name"] = "water-resistant sneakers or sandals with grip"
        if footwear_item is not None and footwear_item["source"] == "generic":
            fw_options = _generic_options(self.rule.footwear, self.req.presentation)
            if not self.weather.rain:
                footwear_item["name"] = fw_options[look_index % len(fw_options)]
        footwear = f"{footwear_item['color'] + ' ' if footwear_item and footwear_item['color'] else ''}" \
                   f"{footwear_item['name']}" if footwear_item else ""
        accessories = [i["name"] for i in items if i["slot"] == "accessory"] + list(self.rule.accessories[:2])

        palette_used = list(dict.fromkeys(c for c in chosen_colors if c))
        harmony = colorsvc.harmony(palette_used)
        tips = [self.rule.tips[look_index % len(self.rule.tips)], *weather_tips(self.weather)[:1], harmony["tip"]]
        buy = [i for i in items if i["source"] == "generic"]
        if self.req.budget_paise is not None and buy:
            top_slot = max(buy, key=lambda i: SLOT_BUDGET_WEIGHT.get(i["slot"], 1))
            tips.append(f"With a budget of ₹{self.req.budget_paise // 100:,}, invest most in the "
                        f"{top_slot['slot'].replace('_', ' ')} and keep the rest simple.")
        elif self.req.use_wardrobe and items and not buy:
            tips.append("Every piece is already in your wardrobe — a zero-spend look.")
        title = self.rule.titles[look_index % len(self.rule.titles)]
        if self.req.style:
            title = f"{self.req.style.strip().title()} {title[0].lower()}{title[1:]}"[:80]
        return {"title": title, "items": items, "palette": palette_used, "footwear": footwear,
                "accessories": accessories[:4], "styling_tips": tips, "harmony_score": int(harmony["score"]),
                "harmony_scheme": harmony["scheme"], "structure": structure}

    def alternatives(self, looks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Per-slot swaps: other wardrobe pieces that fit, else other generic ideas."""
        out: list[dict[str, Any]] = []
        used_ids = {i["ref_id"] for look in looks for i in look["items"] if i["ref_id"]}
        slots = list(dict.fromkeys(i["slot"] for look in looks for i in look["items"]))
        for slot in slots:
            options: list[dict[str, Any]] = []
            for cand in self._candidates(slot):
                if int(cand["id"]) in used_ids:
                    continue
                options.append({"slot": slot, "source": "wardrobe", "ref_id": int(cand["id"]),
                                "name": cand.get("name") or slot, "color": _item_color(cand),
                                "image_url": cand.get("cutout_url") or cand.get("image_url"),
                                "category": cand.get("category")})
            if not options:
                pool = self.rule.footwear if slot == "footwear" else self.rule.generic.get(slot, ())
                used_names = {i["name"] for look in looks for i in look["items"]}
                for name in _generic_options(pool, self.req.presentation):
                    if name not in used_names:
                        options.append({"slot": slot, "source": "generic", "ref_id": None, "name": name,
                                        "color": None, "image_url": None, "category": self._category_for_slot(slot)})
            if options:
                out.append({"slot": slot, "options": options[:3]})
        return out

    def budget_allocation(self, looks: list[dict[str, Any]]) -> dict[str, int]:
        """Per-slot paise budget for pieces that need to be bought (first look)."""
        if self.req.budget_paise is None or not looks:
            return {}
        buy = [i["slot"] for i in looks[0]["items"] if i["source"] == "generic"]
        total_w = sum(SLOT_BUDGET_WEIGHT.get(s, 1) for s in buy) or 1
        return {s: int(self.req.budget_paise * SLOT_BUDGET_WEIGHT.get(s, 1) / total_w) for s in buy}


def generate(req: OutfitRequest, wardrobe: list[dict[str, Any]], n_looks: int = 3) -> dict[str, Any]:
    engine = OutfitEngine(req, wardrobe)
    looks = [engine.build_look(i) for i in range(n_looks)]
    w = engine.weather
    return {
        "looks": looks,
        "alternatives": engine.alternatives(looks),
        "budget_allocation": engine.budget_allocation(looks),
        "weather_used": {"band": w.band, "rain": w.rain, "temp_c": w.temp_c, "condition": w.condition,
                         "source": w.source},
    }


# ---------------------------------------------------------------- colour advice
def color_advice(colors: list[str]) -> dict[str, Any]:
    names = [c for c in (normalise_color(x) for x in colors) if c]
    harmony = colorsvc.harmony(names)
    suggestions = {n: colorsvc.suggest_matches(n) for n in dict.fromkeys(names)}
    known = [n for n in names if n in colorsvc.PALETTE]
    return {"colors": names, "harmony": harmony, "suggestions": suggestions,
            "palette_hex": {n: colorsvc.to_hex(colorsvc.PALETTE[n]) for n in known},
            "unknown_colors": [n for n in names if n not in colorsvc.PALETTE]}


# ---------------------------------------------------------------- conversational fallback
OCCASION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "wedding": ("wedding", "shaadi", "sangeet", "mehendi", "mehndi", "reception", "haldi", "engagement", "baraat"),
    "office": ("office", "work", "interview", "meeting", "presentation", "corporate", "formal", "job"),
    "college": ("college", "class", "campus", "university", "school", "lecture", "fresher"),
    "party": ("party", "club", "clubbing", "cocktail", "birthday", "night out", "nightout", "concert"),
    "festive": ("festive", "diwali", "eid", "holi", "navratri", "durga puja", "pongal", "onam", "christmas",
                "rakhi", "karwa", "festival", "puja", "garba", "lohri", "ugadi", "bihu"),
    "date": ("date", "dinner", "anniversary", "romantic"),
    "travel": ("travel", "trip", "flight", "airport", "vacation", "holiday", "road trip", "beach", "trek"),
    "gym": ("gym", "workout", "yoga", "running", "run", "exercise", "training", "pilates"),
    "casual": ("casual", "brunch", "weekend", "hangout", "coffee", "everyday", "errands", "mall", "movie"),
}
_WEATHER_WORDS = {
    "rain": ("rain", "rainy", "monsoon", "drizzle", "wet"),
    "cold": ("cold", "winter", "chilly", "freezing", "snow", "cool evening"),
    "hot": ("hot", "summer", "heat", "humid", "sweaty", "sunny"),
}
_GREETING = re.compile(r"^\s*(hi|hello|hey|namaste|hola|good (morning|afternoon|evening))\b[\s!.,]*$", re.I)
_COLOR_Q = re.compile(r"\b(match|matches|goes? with|pair|combine|colou?rs?|shade|clash)\b", re.I)
_WEAR_Q = re.compile(r"\b(wear|outfit|look|dress|style me|what should i|suggest|recommend|ideas?)\b", re.I)
_WARDROBE_Q = re.compile(r"\b(my wardrobe|my closet|what do i (own|have))\b", re.I)


@dataclass
class RuleReply:
    text: str
    intent: str
    looks: list[dict[str, Any]] = field(default_factory=list)


def _find_colors(message: str) -> list[str]:
    msg = f" {message.lower()} "
    found: list[tuple[int, str]] = []
    names = sorted(set(colorsvc.PALETTE) | set(_COLOR_SYNONYMS), key=len, reverse=True)
    taken: list[tuple[int, int]] = []
    for name in names:
        for m in re.finditer(rf"\b{re.escape(name)}\b", msg):
            span = m.span()
            if any(s < span[1] and span[0] < e for s, e in taken):
                continue
            taken.append(span)
            found.append((span[0], normalise_color(name) or name))
    return list(dict.fromkeys(n for _, n in sorted(found)))


def _find_occasion(message: str) -> str | None:
    msg = message.lower()
    best: tuple[int, str] | None = None
    for occ, words in OCCASION_KEYWORDS.items():
        for w in words:
            m = re.search(rf"\b{re.escape(w)}\b", msg)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), occ)
    return best[1] if best else None


def _find_weather(message: str) -> dict[str, Any] | None:
    msg = message.lower()
    for kind, words in _WEATHER_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", msg) for w in words):
            return {"rain": {"condition": "rain", "temp_c": 26}, "cold": {"temp_c": 8, "condition": "clear"},
                    "hot": {"temp_c": 35, "condition": "clear"}}[kind]
    return None


def _presentation_from_text(message: str, default: str) -> str:
    msg = message.lower()
    if re.search(r"\b(menswear|men's|mens|for men|for a man|for my husband|for my boyfriend)\b", msg):
        return "menswear"
    if re.search(r"\b(womenswear|women's|womens|for women|for a woman|for my wife|for my girlfriend)\b", msg):
        return "womenswear"
    return default


def describe_look(look: dict[str, Any]) -> str:
    lines = [f"**{look['title']}**"]
    for item in look["items"]:
        origin = " (from your wardrobe)" if item["source"] == "wardrobe" else ""
        color = f"{item['color']} " if item.get("color") and item["source"] != "wardrobe" else ""
        lines.append(f"• {item['slot'].replace('_', ' ').title()}: {color}{item['name']}{origin}")
    if look.get("accessories"):
        lines.append(f"• Finish with: {', '.join(look['accessories'][:3])}")
    lines.append(f"Why it works: {look['styling_tips'][-1] if look['styling_tips'] else ''}".strip())
    if look["styling_tips"]:
        lines.append(f"Tip: {look['styling_tips'][0]}")
    return "\n".join(lines)


def respond(message: str, *, preferences: dict[str, Any] | None, wardrobe: list[dict[str, Any]],
            presentation: str = "any", on_date: date | None = None) -> RuleReply:
    """Deterministic stylist answer used when the LLM is unavailable. Never returns empty text."""
    prefs = preferences or {}
    text_ = (message or "").strip()
    if is_sensitive_request(text_):
        return RuleReply(SENSITIVE_REFUSAL, "sensitive_declined")
    if _GREETING.match(text_):
        return RuleReply(
            "Hi! I'm your FashionVerse stylist. Tell me the occasion (office, wedding, college, date, festive, "
            "party, travel, gym or casual), the weather, or colours you're unsure about — I'll build outfits "
            "from your wardrobe and suggest what to add.", "greeting")
    presentation = _presentation_from_text(text_, presentation)
    colors = _find_colors(text_)
    occasion = _find_occasion(text_)
    weather = _find_weather(text_)

    if _WARDROBE_Q.search(text_) and not occasion:
        if not wardrobe:
            return RuleReply("Your wardrobe is empty so far. Add a few pieces (photos work best) and I'll start "
                             "building outfits from what you own.", "wardrobe")
        counts: dict[str, int] = {}
        for i in wardrobe:
            counts[i.get("category") or "other"] = counts.get(i.get("category") or "other", 0) + 1
        top = ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in sorted(counts.items(), key=lambda x: -x[1])[:6])
        return RuleReply(f"You have {len(wardrobe)} pieces: {top}. Ask me for an outfit for any occasion and "
                         "I'll mix them for you.", "wardrobe")

    if colors and _COLOR_Q.search(text_) and not occasion:
        advice = color_advice(colors)
        first = advice["colors"][0]
        matches = ", ".join(advice["suggestions"][first][:6])
        parts = [f"{first.title()} pairs beautifully with {matches}."]
        if len(advice["colors"]) > 1:
            h = advice["harmony"]
            parts.append(f"Together, {', '.join(advice['colors'])} score {h['score']}/100 for harmony "
                         f"({h['scheme']}): {h['tip']}")
        parts.append("Rule of thumb: build on neutrals and let one colour lead, repeating it once in an "
                     "accessory to tie the look together.")
        return RuleReply(" ".join(parts), "color")

    if occasion or weather or _WEAR_Q.search(text_) or colors:
        occ = occasion or "casual"
        req = OutfitRequest(occasion=occ, colors=colors, weather=weather, on_date=on_date, use_wardrobe=True,
                            presentation=presentation, preferred_colors=list(prefs.get("preferred_colors") or []),
                            style_preferences=list(prefs.get("style_preferences") or []))
        result = generate(req, wardrobe, n_looks=1)
        look = result["looks"][0]
        intro = {
            "wedding": "Weddings call for rich fabrics and a little sparkle.",
            "office": "For the office, aim for clean lines and a calm palette.",
            "college": "For college, comfort and one fun statement piece work best.",
            "party": "For a party, go for one shine element and darker tones.",
            "festive": "Festive dressing is all about colour and celebration.",
            "date": "For a date, dress one notch above the venue in soft textures.",
            "travel": "For travel, prioritise comfort, stretch and easy layers.",
            "gym": "For the gym, performance fabrics and supportive shoes come first.",
            "casual": "Here's an easy, put-together casual idea.",
        }[occ]
        weather_line = " ".join(weather_tips(weather_context(weather, on_date))) if weather else ""
        closing = "Want another variation, a budget version, or shoppable picks for the missing pieces? Just ask."
        text_out = "\n\n".join(p for p in (intro, describe_look(look), weather_line, closing) if p)
        return RuleReply(text_out, f"outfit:{occ}", [look])

    return RuleReply(
        "I can help with outfit ideas for any occasion, colour matching, dressing for the weather, and making the "
        "most of your wardrobe. Try: \"What should I wear to an office party?\", \"What goes with olive?\" or "
        "\"Rainy-day college outfit\".", "help")
