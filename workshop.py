"""One pipeline for the local web UI and the checkpoint runner."""

import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime

import httpx
from dotenv import load_dotenv

from src.context_builder import ROOT, ContextBuilder, read_json
from src.preprocess import as_text

load_dotenv(ROOT / ".env")
BASE = "https://disputa.ru/api/llm/v1"
MODELS = [
    "claude-haiku-5-5",
    "claude-sonnet-5-5",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "amazon/nova-micro-v1",
    "amazon/nova-lite-v1",
    "amazon/nova-2-lite-v1",
    "deepseek/deepseek-v4.1-flash",
    "google/gemini-4-hydrogen",
    "google/gemini-4-neon",
    "google/gemma-4-31b-it",
    "google/gemma-4-26b-a4b-it",
    "qwen/qwen4-35b-a3b",
    "gpt-6.1-terra",
    "gpt-6-luna",
]
DB = ROOT / "local/runs.sqlite"
builder = ContextBuilder()
stock = read_json(ROOT / "data/stock.json")
cases = read_json(ROOT / "tests/test_cases.json")
FIELDS = ["name", "story", "card", "reply"]
PROMPT = """Придумай персонажа вязаной игрушки по характеристикам из каталога. Верни только JSON на русском языке со строковыми полями name (одно придуманное имя кириллицей), story (короткая история о суперсиле, 2 предложения), card (тёплая открытка от лица монстрика с конкретной деталью, 2 предложения), reply (короткий черновик ответа мастера покупателю о характере игрушки). Не упоминай людей по имени, цены, сроки, товары, материалы и цвета. Не обещай выполнение заказа. Не добавляй Markdown."""


class Question(Exception):
    pass


def config():
    enabled = os.getenv("SHOW_MODEL_SELECTOR", "true").lower() == "true"
    allowed = [
        s.strip() for s in os.getenv("MODELS", "").split(",") if s.strip()
    ] or MODELS
    ready = (
        bool(os.getenv("OPENAI_API_KEY"))
        and os.getenv("OPENAI_BASE_URL", BASE).rstrip("/") == BASE
    )
    choices = ["local"] + ([m for m in allowed if m in MODELS] if ready else [])
    default = os.getenv("DEFAULT_MODEL") or os.getenv("OPENAI_MODEL") or "local"
    if default not in choices:
        default = "local"
    return dict(
        selector=enabled,
        models=choices if enabled else [default],
        default=default,
        ready=ready,
    )


def make_plan(q):
    ctx = builder.build(q)
    for k in ("zodiac", "palette", "eye_color"):
        if ctx[k]["status"] in ("invalid_input", "conflict"):
            raise Question(ctx[k]["reason"] + " Проверьте анкету.")
    if not ctx["archetype"]["items"]:
        raise Question(
            "Какой у получателя характер? Например, мечтательный или общительный."
        )
    if not ctx["palette"]["items"]:
        raise Question(
            "Какие цвета можно использовать? Укажите подходящий оттенок из каталога."
        )
    if q.get("eye_color") and not ctx["eye_color"]["items"]:
        raise Question("Уточните допустимый цвет глаз.")
    notes = " ".join(
        as_text(q.get(k))
        for k in ("wishes", "appearance_wishes", "interests", "personality", "occasion")
    ).lower()
    if re.search(
        r"аллерг|запре|исключ|нельзя|\bбез\b|\bне (?:хочу|добав|использ|кла|нуж|надо|дар)",
        re.sub(r"без (?:ароматическ\w* )?свеч\w*|без браслет\w*", "", notes),
    ):
        raise Question(
            "Проверьте ограничение с мастером. Запрещённые цвета укажите в отдельном поле."
        )
    a = ctx["archetype"]["items"][0]
    power = next(iter(a["superpowers"]["items"]), None)
    if not power:
        raise Question("Уточните увлечения для подбора суперсилы.")
    p = ctx["palette"]["items"][0]
    yarn = next(
        (x for x in stock if x.get("palette") == p["id"] and x["available"]), None
    )
    if not yarn:
        raise Question("Пряжи для этой палитры нет. Какую другую палитру согласовать?")
    extras = [
        x
        for x in stock
        if x["category"] == "extra"
        and x["available"]
        and x["id"] in ("A0", "A1", "A2")
        and not (x["id"] == "A2" and "без браслет" in notes)
    ]
    if not {"A0", "A1"} <= {x["id"] for x in extras}:
        raise Question("Проверьте наличие паспорта и открытки.")
    brief = {
        "архетип": a["name"],
        "характер": a["description"],
        "сила": power["name"],
        "действие": power["description"],
    }
    for k, title in [
        ("appearance_detail", "детали"),
        ("zodiac", "знак"),
        ("eye_color", "глаза"),
    ]:
        if ctx[k]["items"]:
            brief[title] = ", ".join(
                i["name"]
                for i in ctx[k]["items"][: 2 if k == "appearance_detail" else 1]
            )
    # Only fixed catalogue strings cross the provider boundary.
    return dict(
        brief=brief,
        palette=p["name"],
        colors=p["colors"],
        items=[{"id": i["id"], "name": i["name"]} for i in [yarn] + extras],
        recipient=ctx["recipient_name"],
        occasion=ctx["occasion"],
    )


def local_text(b):
    names = [
        "Лучик",
        "Тишка",
        "Фырч",
        "Сонолап",
        "Шустрик",
        "Плюш",
        "Знайка",
        "Вжух",
        "Лирик",
        "Оберёжка",
    ]
    arches = [x["name"] for x in builder.knowledge_base if x["type"] == "archetype"]
    n = names[arches.index(b["архетип"])]
    return dict(
        name=n,
        story=f"{n} прячет маленькие чудеса в кармане. {b['действие']}",
        card=f"Привет! Я {n}. Моя суперсила — «{b['сила']}». Давай попробуем её вместе?",
        reply=f"Предлагаю связать игрушку по образу «{b['архетип']}». Как вам имя {n}?",
    )


def validate(q, text):
    if set(text) != set(FIELDS) or any(
        not isinstance(v, str) or not v.strip() or len(v) > 1100 for v in text.values()
    ):
        raise ValueError("Заполните все поля паспорта.")
    if not re.fullmatch(r"[А-Яа-яЁё -]{1,40}", text["name"]):
        raise ValueError("Проверьте имя монстрика.")
    body = " ".join(text.values()).lower()
    bans = builder.norm.normalize_colors(as_text(q.get("avoid_colors"))).split()
    if re.search(
        r"свеч|₽|https?://|@|\d{6}|\bрубл|\bбраслет|\bпряж|\bконфет|\bдостав", body
    ) or set(bans) & set(builder.norm.normalize_colors(body).split()):
        raise ValueError(
            "Проверьте тексты. Уберите товары, контакты, цены и исключённые цвета."
        )


def call(model, brief, attempt):
    start = time.monotonic()
    try:
        r = httpx.post(
            BASE + "/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": json.dumps(brief, ensure_ascii=False)},
                ],
                "max_tokens": 1600,
            },
            timeout=65,
            trust_env=False,
        )
        attempt["http"] = r.status_code
        r.raise_for_status()
        obj = r.json()
        u = obj.get("usage") or {}
        attempt.update(
            actual=obj.get("model"),
            input=u.get("prompt_tokens"),
            output=u.get("completion_tokens"),
            cached=(u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            cost=u.get("cost"),
            currency=u.get("currency"),
        )
        raw = obj["choices"][0]["message"]["content"].strip()
        return json.loads(re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw))
    finally:
        attempt["seconds"] = round(time.monotonic() - start, 4)


class Quota(Exception):
    pass


def remaining(reserve=False):
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.execute("create table if not exists quota(t real)")
        db.execute("begin immediate")
        now = time.time()
        db.execute("delete from quota where t<?", (now - 86400,))
        n = db.execute("select count(*) from quota").fetchone()[0]
        left = max(0, int(os.getenv("CALL_LIMIT", "60")) - n)
        if reserve:
            if not left:
                raise Quota()
            db.execute("insert into quota values(?)", (now,))
        return left


def record(row):
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute(
            "create table if not exists runs(id text primary key, payload text not null)"
        )
        db.execute(
            "insert into runs values(?,?)",
            (row["id"], json.dumps(row, ensure_ascii=False)),
        )


def run(q, model, case="manual", group="ui"):
    start = time.monotonic()
    if model not in config()["models"]:
        raise ValueError("Модель недоступна")
    row = dict(
        id=uuid.uuid4().hex,
        utc=datetime.now(UTC).isoformat(),
        group=group,
        case=case,
        model=model,
        provider="local" if model == "local" else "Disputa",
        version="1.0",
        max_tokens=1600,
        attempts=[],
    )
    result = {}
    try:
        plan = make_plan(q)
        if model == "local":
            text = local_text(plan["brief"])
        else:
            remaining(True)
            attempt = {}
            row["attempts"].append(attempt)
            text = call(model, plan["brief"], attempt)
        validate(q, text)
        result.update(plan=plan, text=text)
        row["status"] = "draft"
    except Quota:
        row.update(status="error", reason="Quota")
        result["message"] = "Исчерпан лимит обращений за 24 часа."
    except Question as e:
        row["status"] = "clarify"
        result["message"] = str(e)
    except Exception as e:
        row.update(status="error", reason=type(e).__name__)
        result["message"] = (
            str(e)
            if type(e) is ValueError and str(e).startswith(("Проверьте", "Заполните"))
            else "Не удалось получить паспорт. Проверьте подключение, модель и лимит Disputa или выберите локальный пример."
        )
    row["seconds"] = round(time.monotonic() - start, 4)
    row["calls"] = len(row["attempts"])
    for k in ["input", "output", "cost"]:
        row[k] = row["attempts"][0].get(k) if row["calls"] else 0
    row["solved"] = (
        row["status"]
        == ("clarify" if case in ["T16", "T17", "T18", "T19", "T20"] else "draft")
        if case != "manual"
        else None
    )
    if group.startswith("web-") and case != "manual":
        row.update(
            automatic=row["solved"], review=None, sample=dict(result, questionnaire=q)
        )
    record(row)
    return dict(**result, run=row)
