"""Deterministic rules; zodiac motifs are fictional creative hints."""
from datetime import date
from .preprocess import as_text

def section(status, items=None, reason=None):
    value = {"status": status, "items": list(items or [])}
    if reason:
        value["reason"] = reason
    return value

def select_zodiac(questionnaire, records):
    raw = questionnaire.get("birth_date")
    given = questionnaire.get("zodiac_sign")
    sign = as_text(given).strip().lower().replace("ё","е")
    wanted = next((r for r in records if r["name"].lower().replace("ё","е")==sign),None) if sign else None
    if given not in (None, "") and not wanted:
        return section("invalid_input", reason="Неизвестный знак зодиака.")
    if raw not in (None, ""):
        try:
            if not isinstance(raw, str) or len(raw) != 10:
                raise ValueError
            d = date.fromisoformat(raw)
            if d.isoformat() != raw:
                raise ValueError
        except (ValueError,TypeError):
            return section("invalid_input",reason="Дата должна быть существующей календарной датой YYYY-MM-DD.")
        md = d.strftime("%m-%d")
        def contains(r):
            start,end=r["date_start"],r["date_end"]
            return start<=md<=end if start<=end else (md>=start or md<=end)
        matched = [r for r in records if contains(r)]
        if len(matched)!=1:
            return section("invalid_input",reason="Некорректный диапазон в каталоге.")
        if wanted and wanted["id"]!=matched[0]["id"]:
            return section("conflict",reason="Указанный знак не совпадает с датой рождения.")
        return section("ok",[matched[0]])
    if wanted:
        return section("ok",[wanted])
    return section("insufficient_data",reason="Дата и знак не указаны.")

def compatible_power_ids(archetype_id, records):
    return {r["id"] for r in records if archetype_id in r["compatible_archetypes"]}

def normalized_terms(normalizer,value):
    return set(normalizer.normalize_colors(as_text(value)).split())

def palette_filter(records, query, avoid_terms, normalizer):
    positive = set(query.split())
    if positive & avoid_terms:
        return "conflict", set()
    allowed = set()
    for r in records:
        colors = {w for color in r["colors"] for w in normalizer.normalize_colors(color["name"]).split()}
        tags = {w for tag in r["tags"] for w in normalizer.normalize_colors(tag).split()}
        if colors & avoid_terms:
            continue
        if positive & tags:
            allowed.add(r["id"])
    return "ok", allowed

def eye_filter(records, query, avoid_terms, normalizer):
    positive=set(query.split())
    if positive & avoid_terms:
        return "conflict", set()
    allowed=set()
    for r in records:
        terms=set(normalizer.normalize_colors(" ".join([r["name"],*r["tags"]])).split())
        if not terms & avoid_terms and positive & terms:
            allowed.add(r["id"])
    return "ok",allowed
