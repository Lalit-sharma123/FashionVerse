"""AI stylist: chat, outfit generation, outfit photo analysis, colour matching and personal style profile.

Structure always comes from deterministic code (rules engine, heuristics, model-service outputs); the
LLM (Ollama, optional) writes conversational answers and polishes titles/tips. When it is unavailable
every feature still works through the rule-based paths.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import columns_of, llm, table_exists
from app.ai import stylist_rules as rules
from app.ai.prompts import (
    ANALYSIS_DISCLAIMER,
    OUTFIT_POLISH_PROMPT,
    SENSITIVE_REFUSAL,
    STYLIST_SYSTEM_PROMPT,
    context_block,
    is_sensitive_request,
)
from app.ai.vision import analyze_outfit_photo
from app.core.exceptions import BadRequest, NotFound
from app.core.logging import get_logger
from app.core.security import utcnow
from app.db.models.ai import AIChatMessage, AIChatSession, AIGeneratedOutfit, AIStyleProfile
from app.db.models.identity import UserPreferences
from app.integrations import storage
from app.schemas.ai import ChatRequest, OutfitGenerateRequest
from app.services import ai_usage
from app.services import color as colorsvc
from app.services.ai_usage import Charge, Outcome, metered
from app.services.ai_wardrobe import load_wardrobe, wardrobe_summary
from app.services.platform_settings import get_setting
from app.services.text_moderation import moderate_text

log = get_logger(__name__)

RULES_MODEL = "fv-stylist-rules-v1"
HISTORY_MESSAGES = 20  # 10 turns


async def get_preferences(session: AsyncSession, user_id: int) -> dict[str, Any]:
    prefs = await session.get(UserPreferences, user_id)
    if prefs is None:
        return {}
    return {"fashion_interests": list(prefs.fashion_interests or []), "categories": list(prefs.categories or []),
            "favorite_brands": list(prefs.favorite_brands or []), "preferred_colors": list(prefs.preferred_colors or []),
            "style_preferences": list(prefs.style_preferences or [])}


def _moderate_or_raise(message: str) -> None:
    verdict = moderate_text(message)
    if not verdict.allowed:
        raise BadRequest("Your message can't be sent to the stylist. Please rephrase it.", code="message_blocked",
                         details={"reasons": verdict.reasons})


def _safe_output(text_: str) -> bool:
    return moderate_text(text_).allowed and not is_sensitive_request(text_)


# ---------------------------------------------------------------- chat
async def _owned_session(session: AsyncSession, user_id: int, session_id: int) -> AIChatSession:
    chat = await session.get(AIChatSession, session_id)
    if chat is None or chat.user_id != user_id:
        raise NotFound("Chat session not found")
    return chat


async def chat(session: AsyncSession, user_id: int, body: ChatRequest) -> dict[str, Any]:
    message = body.message.strip()
    _moderate_or_raise(message)
    if body.session_id is not None:
        conv = await _owned_session(session, user_id, body.session_id)
    else:
        conv = AIChatSession(user_id=user_id, title=(message[:60] + ("…" if len(message) > 60 else "")))
        session.add(conv)
        await session.flush()
    history = list(reversed((await session.execute(
        select(AIChatMessage).where(AIChatMessage.session_id == conv.id)
        .order_by(AIChatMessage.created_at.desc(), AIChatMessage.id.desc()).limit(HISTORY_MESSAGES)
    )).scalars().all()))
    prefs = await get_preferences(session, user_id)
    wardrobe = await load_wardrobe(session, user_id)

    async def _compute() -> Outcome:
        if is_sensitive_request(message):
            return Outcome({"content": SENSITIVE_REFUSAL, "meta": {"intent": "sensitive_declined"}}, "rules",
                           RULES_MODEL, False)
        messages = [{"role": "system", "content": STYLIST_SYSTEM_PROMPT},
                    {"role": "system", "content": context_block(
                        preferences=prefs, wardrobe_summary=wardrobe_summary(wardrobe),
                        extra=f"Today is {date.today().isoformat()}")}]
        messages += [{"role": m.role, "content": m.content} for m in history]
        messages.append({"role": "user", "content": message})
        reply = await llm.chat(messages)
        if reply is not None and _safe_output(reply.content):
            return Outcome({"content": reply.content, "meta": {"intent": "llm"}}, llm.provider_name(), reply.model, False)
        rule = rules.respond(message, preferences=prefs, wardrobe=wardrobe)
        return Outcome({"content": rule.text, "meta": {"intent": rule.intent, "looks": rule.looks}}, "rules",
                       RULES_MODEL, True)

    result = await metered(session, user_id=user_id, operation="chat", payload={"session": conv.id, "m": message},
                           compute=_compute, cache=False)
    session.add(AIChatMessage(session_id=conv.id, role="user", content=message, meta={}))
    assistant = AIChatMessage(session_id=conv.id, role="assistant", content=result["content"],
                              meta={**result["meta"], "provider": result["provider"]})
    session.add(assistant)
    conv.updated_at = utcnow()
    await session.flush()
    await session.refresh(assistant)
    return {"session_id": conv.id, "message": assistant, "provider": result["provider"],
            "fallback_used": result["fallback_used"]}


async def list_sessions(session: AsyncSession, user_id: int, *, limit: int, offset: int) -> tuple[list, int]:
    cond = AIChatSession.user_id == user_id
    total = (await session.execute(select(func.count()).select_from(AIChatSession).where(cond))).scalar_one()
    rows = (await session.execute(select(AIChatSession).where(cond).order_by(AIChatSession.updated_at.desc(),
                                                                            AIChatSession.id.desc())
                                  .limit(limit).offset(offset))).scalars().all()
    return list(rows), int(total)


async def get_session_detail(session: AsyncSession, user_id: int, session_id: int) -> dict[str, Any]:
    conv = await _owned_session(session, user_id, session_id)
    msgs = (await session.execute(select(AIChatMessage).where(AIChatMessage.session_id == conv.id)
                                  .order_by(AIChatMessage.created_at, AIChatMessage.id).limit(500))).scalars().all()
    return {"id": conv.id, "title": conv.title, "created_at": conv.created_at, "updated_at": conv.updated_at,
            "messages": list(msgs)}


async def delete_session(session: AsyncSession, user_id: int, session_id: int) -> None:
    conv = await _owned_session(session, user_id, session_id)
    await session.execute(delete(AIChatSession).where(AIChatSession.id == conv.id))


# ---------------------------------------------------------------- outfit generation
async def _forecast(city: str, on: date | None) -> dict[str, Any] | None:
    """Weather from the optional weather integration (`app.integrations.weather.get_forecast(city, date)`)."""
    try:
        module = importlib.import_module("app.integrations.weather")
    except ImportError:
        return None
    fn = getattr(module, "get_forecast", None)
    if fn is None:
        return None
    try:
        data = await fn(city, on or date.today())
    except Exception:
        log.warning("weather_lookup_failed", city=city)
        return None
    if not isinstance(data, dict):
        return None
    temp = data.get("temp_c", data.get("temperature", data.get("temp")))
    cond = data.get("condition") or data.get("weather") or data.get("description")
    if temp is None and cond is None:
        return None
    return {"temp_c": float(temp) if isinstance(temp, int | float) else None, "condition": str(cond) if cond else None}


async def _similar_products(session: AsyncSession, looks: list[dict[str, Any]], allocation: dict[str, int],
                            budget: int | None, presentation: str, colors: list[str]) -> list[dict[str, Any]]:
    """Shoppable picks for pieces the wardrobe could not supply, within the per-slot budget."""
    if not looks or not await table_exists(session, "products"):
        return []
    genders = {"menswear": ["men", "unisex"], "womenswear": ["women", "unisex"]}.get(presentation)
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in looks[0]["items"]:
        if item["source"] != "generic":
            continue
        slot = item["slot"]
        cats = [c for c, s in rules.CATEGORY_SLOT.items() if s == slot] or [item.get("category") or slot]
        cap = allocation.get(slot, budget)
        want = [c for c in ([item.get("color")] + colors) if c]
        rows = await session.execute(text(
            "SELECT id, name, price_paise, image_urls, product_url, category, brand_id FROM products "
            "WHERE is_active AND deleted_at IS NULL AND availability <> 'discontinued' "
            "AND lower(category) = ANY(:cats) "
            "AND (CAST(:cap AS BIGINT) IS NULL OR price_paise <= CAST(:cap AS BIGINT)) "
            "AND (CAST(:genders AS VARCHAR[]) IS NULL OR gender IS NULL OR gender = ANY(CAST(:genders AS VARCHAR[]))) "
            "ORDER BY (colors && CAST(:colors AS VARCHAR[])) DESC, id DESC LIMIT 2"),
            {"cats": cats, "cap": cap, "genders": genders, "colors": want})
        for r in rows:
            if r.id in seen:
                continue
            seen.add(r.id)
            out.append({"id": r.id, "name": r.name, "price_paise": r.price_paise,
                        "image_url": (r.image_urls or [None])[0], "product_url": r.product_url,
                        "category": r.category, "slot": slot, "brand_id": r.brand_id})
    return out[:8]


async def _polish(looks: list[dict[str, Any]], occasion: str) -> tuple[bool, str | None]:
    """Let the LLM rewrite titles/tips only. Returns (polished, model)."""
    compact = [{"title": lk["title"], "items": [f"{i['color'] or ''} {i['name']}".strip() for i in lk["items"]],
                "tips": lk["styling_tips"]} for lk in looks]
    got = await llm.chat_json([
        {"role": "system", "content": OUTFIT_POLISH_PROMPT},
        {"role": "user", "content": json.dumps({"occasion": occasion, "looks": compact})},
    ], temperature=0.6, max_tokens=900)
    if got is None:
        return False, None
    data, reply = got
    new = data.get("looks")
    if not isinstance(new, list) or len(new) != len(looks):
        return False, None
    staged: list[tuple[str, list[str]]] = []
    for entry in new:
        if not isinstance(entry, dict):
            return False, None
        title, tips = entry.get("title"), entry.get("styling_tips")
        if not isinstance(title, str) or not title.strip() or not isinstance(tips, list):
            return False, None
        tips_clean = [t.strip()[:300] for t in tips if isinstance(t, str) and t.strip()][:4]
        if not tips_clean or not all(_safe_output(t) for t in [title, *tips_clean]):
            return False, None
        staged.append((title.strip()[:80], tips_clean))
    for look, (title, tips) in zip(looks, staged, strict=True):
        look["title"], look["styling_tips"] = title, tips
    return True, reply.model


async def generate_outfits(session: AsyncSession, user_id: int, body: OutfitGenerateRequest) -> dict[str, Any]:
    prefs = await get_preferences(session, user_id)
    weather = body.weather.model_dump() if body.weather else None
    if weather is None and body.city:
        weather = await _forecast(body.city, body.on_date)
    payload = {**body.model_dump(mode="json"), "weather": weather}
    context = await ai_usage.context_version(session, user_id)

    async def _compute() -> Outcome:
        wardrobe = await load_wardrobe(session, user_id) if body.use_wardrobe else []
        p = body.preferences
        req = rules.OutfitRequest(
            occasion=body.occasion, style=body.style, budget_paise=body.budget_paise, colors=body.colors,
            weather=weather, on_date=body.on_date, use_wardrobe=body.use_wardrobe,
            presentation=p.presentation if p else "any", avoid_colors=p.avoid_colors if p else [],
            avoid_categories=p.avoid_categories if p else [], preferred_colors=prefs.get("preferred_colors", []),
            style_preferences=prefs.get("style_preferences", []))
        result = rules.generate(req, wardrobe)
        polished, model = await _polish(result["looks"], body.occasion)
        result["similar_products"] = await _similar_products(
            session, result["looks"], result["budget_allocation"], body.budget_paise, req.presentation,
            [c for c in (rules.normalise_color(x) for x in body.colors) if c])
        row = AIGeneratedOutfit(user_id=user_id, request=payload, result=result)
        session.add(row)
        await session.flush()
        result = {"generated_id": row.id, "occasion": body.occasion, **result}
        if polished:
            return Outcome(result, llm.provider_name(), model, False)
        return Outcome(result, "rules", RULES_MODEL, llm.is_configured())

    return await metered(session, user_id=user_id, operation="outfit_generate", payload=payload, compute=_compute,
                         context=context)


async def save_generated(session: AsyncSession, user_id: int, generated_id: int) -> AIGeneratedOutfit:
    row = await session.get(AIGeneratedOutfit, generated_id)
    if row is None or row.user_id != user_id:
        raise NotFound("Generated outfit not found")
    row.saved = True
    await session.flush()
    return row


async def history(session: AsyncSession, user_id: int, *, limit: int, offset: int,
                  saved_only: bool = False) -> tuple[list, int]:
    conds = [AIGeneratedOutfit.user_id == user_id]
    if saved_only:
        conds.append(AIGeneratedOutfit.saved.is_(True))
    total = (await session.execute(select(func.count()).select_from(AIGeneratedOutfit).where(*conds))).scalar_one()
    rows = (await session.execute(select(AIGeneratedOutfit).where(*conds)
                                  .order_by(AIGeneratedOutfit.created_at.desc(), AIGeneratedOutfit.id.desc())
                                  .limit(limit).offset(offset))).scalars().all()
    return list(rows), int(total)


# ---------------------------------------------------------------- analysis & colours
async def analyze_photo(session: AsyncSession, user_id: int, image: bytes, *, save: bool) -> dict[str, Any]:
    async def _compute() -> Outcome:
        res = await analyze_outfit_photo(image)
        provider, model, fallback = res.pop("provider"), res.pop("model"), res.pop("fallback_used")
        res.pop("latency_ms", None)
        return Outcome({**res, "disclaimer": ANALYSIS_DISCLAIMER}, provider, model, fallback)

    result = await metered(session, user_id=user_id, operation="outfit_analyze",
                           payload={"image": hashlib.sha256(image).hexdigest()}, compute=_compute)
    result["saved_image_url"] = None
    if save:
        stored = await storage.save_bytes_image(image, folder="ai-analysis", owner_id=user_id)
        result["saved_image_url"] = stored.url
    return result


async def color_match(session: AsyncSession, user_id: int, colors: list[str]) -> dict[str, Any]:
    advice = rules.color_advice(colors)
    await ai_usage.record(session, user_id=user_id, operation="color_match", provider="rules", model=RULES_MODEL,
                          fallback_used=False, input_hash=ai_usage.stable_hash(advice["colors"]), latency_ms=0,
                          charged=Charge("free"))
    return advice


# ---------------------------------------------------------------- personal style profile
_CATEGORY_STYLE = {"ethnic_wear": "ethnic", "sportswear": "athleisure", "shirts": "smart casual",
                   "trousers": "smart casual", "coats": "classic", "jackets": "layered", "t_shirts": "casual",
                   "jeans": "casual", "dresses": "chic", "skirts": "chic", "watches": "classic"}
_FORMAL_SHOE = ("formal", "oxford", "derby", "loafer", "brogue", "heel", "pump", "mojari", "jutti", "monk")


async def _engaged_post_signals(session: AsyncSession, user_id: int) -> tuple[dict[str, int], dict[str, int]]:
    """Categories/colours of posts the user liked or bookmarked (when the social module is installed)."""
    sources = [t for t in ("likes", "bookmarks") if await table_exists(session, t)]
    if not sources or not await table_exists(session, "posts"):
        return {}, {}
    union = " UNION ".join(f"SELECT post_id FROM {t} WHERE user_id = :u" for t in sources)
    cols = await columns_of(session, "posts")
    cats: dict[str, int] = {}
    colors: dict[str, int] = {}
    if {"categories", "colors"} <= cols:
        rows = await session.execute(text(
            f"SELECT categories, colors FROM posts WHERE id IN ({union}) AND deleted_at IS NULL LIMIT 500"),
            {"u": user_id})
        for r in rows:
            for c in r.categories or []:
                cats[c.lower()] = cats.get(c.lower(), 0) + 1
            for c in r.colors or []:
                n = rules.normalise_color(c)
                if n:
                    colors[n] = colors.get(n, 0) + 1
    rows = await session.execute(text(
        f"SELECT category, colors FROM image_embeddings WHERE entity_type = 'post_media' AND entity_id IN ({union}) "
        "LIMIT 500"), {"u": user_id})
    for r in rows:
        if r.category:
            cats[r.category] = cats.get(r.category, 0) + 1
        for c in r.colors or []:
            colors[c] = colors.get(c, 0) + 1
    return cats, colors


def _top(counter: dict[str, int], n: int) -> list[str]:
    return [k for k, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


async def compute_style_profile(session: AsyncSession, user_id: int) -> dict[str, Any]:
    prefs = await get_preferences(session, user_id)
    wardrobe = await load_wardrobe(session, user_id)
    cat_counts: dict[str, int] = {}
    color_counts: dict[str, int] = {}
    for item in wardrobe:
        cat_counts[item["category"]] = cat_counts.get(item["category"], 0) + 1
        for c in ([item.get("color_primary")] + list(item.get("colors") or []))[:3]:
            n = rules.normalise_color(c)
            if n:
                color_counts[n] = color_counts.get(n, 0) + 1
    liked_cats, liked_colors = await _engaged_post_signals(session, user_id)

    styles: dict[str, float] = {}
    for s in prefs.get("style_preferences", []):
        styles[s.lower()] = styles.get(s.lower(), 0) + 3
    for cat, n in cat_counts.items():
        if cat in _CATEGORY_STYLE:
            styles[_CATEGORY_STYLE[cat]] = styles.get(_CATEGORY_STYLE[cat], 0) + n
    for cat, n in liked_cats.items():
        key = _CATEGORY_STYLE.get(cat, cat.replace("_", " "))
        styles[key] = styles.get(key, 0) + 0.5 * n
    for c in prefs.get("preferred_colors", []):
        n_ = rules.normalise_color(c)
        if n_:
            color_counts[n_] = color_counts.get(n_, 0) + 2
    for c, n in liked_colors.items():
        color_counts[c] = color_counts.get(c, 0) + n

    palette = _top(color_counts, 5)
    dominant_styles = [k for k, _ in sorted(styles.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    slots = {rules.CATEGORY_SLOT.get(c) for c in cat_counts}
    shoes = [i for i in wardrobe if i["category"] == "shoes"]
    gaps: list[dict[str, str]] = []
    if wardrobe:
        if "footwear" not in slots:
            gaps.append({"gap": "no_footwear", "message": "No footwear in your wardrobe yet",
                         "recommendation": "Start with versatile white sneakers and one pair of neutral loafers."})
        elif not any(any(k in f"{s.get('subcategory') or ''} {s.get('name') or ''}".lower() for k in _FORMAL_SHOE)
                     for s in shoes):
            gaps.append({"gap": "no_formal_footwear", "message": "No formal footwear",
                         "recommendation": "Add one pair of formal shoes (loafers, derbies or block heels) in brown "
                                           "or black for office, weddings and events."})
        if "outerwear" not in slots:
            gaps.append({"gap": "no_outerwear", "message": "No outer layer (jacket or coat)",
                         "recommendation": "A denim jacket or an unstructured blazer layers over most outfits."})
        if "top" not in slots and "one_piece" not in slots:
            gaps.append({"gap": "no_tops", "message": "No tops", "recommendation": "Add a few neutral tees and a "
                                                                                    "crisp shirt as a base."})
        if "bottom" not in slots and "one_piece" not in slots:
            gaps.append({"gap": "no_bottoms", "message": "No bottoms",
                         "recommendation": "Straight-fit jeans and tailored trousers pair with almost everything."})
        if "ethnic_wear" not in cat_counts and len(wardrobe) >= 5:
            gaps.append({"gap": "no_festive_wear", "message": "No ethnic or festive wear",
                         "recommendation": "One versatile kurta set or saree covers festivals and weddings."})
        if "bag" not in slots:
            gaps.append({"gap": "no_bags", "message": "No bags",
                         "recommendation": "A neutral crossbody or tote finishes everyday looks."})
        if not set(color_counts) & colorsvc.NEUTRALS:
            gaps.append({"gap": "no_neutrals", "message": "Few neutral basics",
                         "recommendation": "White, black, navy or beige basics make your colourful pieces easier "
                                           "to style."})
    tops = sum(n for c, n in cat_counts.items() if rules.CATEGORY_SLOT.get(c) == "top")
    bottoms = sum(n for c, n in cat_counts.items() if rules.CATEGORY_SLOT.get(c) == "bottom")
    recommendations = [g["recommendation"] for g in gaps]
    if palette:
        matches = [c for c in colorsvc.suggest_matches(palette[0]) if c not in palette][:3]
        if matches:
            recommendations.append(f"Your palette centres on {palette[0]}; {', '.join(matches)} would pair well "
                                   "with it.")
    if not wardrobe:
        recommendations.append("Add a few wardrobe items to unlock a detailed style analysis and outfit ideas.")
    return {
        "dominant_styles": dominant_styles,
        "palette": palette,
        "palette_harmony": colorsvc.harmony(palette[:4]) if palette else None,
        "wardrobe": {"total_items": len(wardrobe), "by_category": cat_counts,
                     "outfit_combinations": tops * bottoms + cat_counts.get("dresses", 0)
                     + cat_counts.get("ethnic_wear", 0)},
        "engagement": {"liked_categories": _top(liked_cats, 5), "liked_colors": _top(liked_colors, 5)},
        "preferences": prefs,
        "gaps": gaps,
        "recommendations": recommendations[:8],
    }


async def style_profile(session: AsyncSession, user_id: int, *, refresh: bool = False) -> dict[str, Any]:
    row = await session.get(AIStyleProfile, user_id)
    ttl = timedelta(hours=int(await get_setting(session, "ai.style_profile_ttl_hours")))
    if row is not None and not refresh and row.computed_at + ttl > utcnow():
        return {"summary": row.summary, "computed_at": row.computed_at, "cached": True}
    summary = await compute_style_profile(session, user_id)
    now = utcnow()
    await session.execute(pg_insert(AIStyleProfile).values(user_id=user_id, summary=summary, computed_at=now)
                          .on_conflict_do_update(index_elements=["user_id"], set_={"summary": summary,
                                                                                   "computed_at": now}))
    await ai_usage.record(session, user_id=user_id, operation="style_profile", provider="rules", model=RULES_MODEL,
                          fallback_used=False, input_hash=None, latency_ms=0, charged=Charge("free"))
    if row is not None:
        await session.refresh(row)
    return {"summary": summary, "computed_at": now, "cached": False}
