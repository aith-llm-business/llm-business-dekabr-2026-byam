"""One worker per installation. Only synthetic cases can enter shared results."""

import csv, io, json, sqlite3, uuid, os
from contextlib import contextmanager
from threading import Lock
from fastapi import APIRouter, HTTPException, BackgroundTasks, Response
from pydantic import BaseModel, Field
import workshop as w
from batch import summarize

router = APIRouter(prefix="/api/lab")
lock = Lock()
active = None


@contextmanager
def database():
    w.DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(w.DB, timeout=10)
    try:
        with db:
            db.execute(
                "create table if not exists jobs(id text primary key, models text, state text)"
            )
            db.execute(
                "create table if not exists runs(id text primary key, payload text not null)"
            )
            yield db
    finally:
        db.close()


class Job(BaseModel):
    models: list[str] = Field(min_length=1, max_length=5)
    paid: bool = False


class Review(BaseModel):
    solved: bool | None


def change(g, state):
    with database() as db:
        db.execute("update jobs set state=? where id=?", (state, g))


def perform(g, models):
    global active
    state = "Ошибка"
    try:
        for m in models:
            for c in w.cases:
                with database() as db:
                    if (
                        db.execute(
                            "select state from jobs where id=?", (g,)
                        ).fetchone()[0]
                        != "Запуск"
                    ):
                        state = "Остановлено"
                        return
                r = w.run(c["questionnaire"], m, c["id"], g)["run"]
                if r.get("reason") == "Quota" or (
                    r["calls"] and r["attempts"][0].get("http") in (401, 402, 403, 429)
                ):
                    state = "Лимит или отказ API"
                    return
        state = "Готово"
    finally:
        active = None
        lock.release()
        change(g, state)


@router.post("")
def start(j: Job, tasks: BackgroundTasks):
    global active
    cfg = w.config()
    if (
        not cfg["selector"]
        or set(j.models) - set(cfg["models"])
        or len(set(j.models)) != len(j.models)
    ):
        raise HTTPException(400, "Проверьте модели")
    if set(j.models) - {"local"} and not j.paid:
        raise HTTPException(400, "Подтвердите расход лимита")
    if not lock.acquire(False):
        raise HTTPException(409, "Дождитесь окончания текущего запуска")
    try:
        g = "web-" + uuid.uuid4().hex[:12]
        with database() as db:
            db.execute(
                "insert into jobs values(?,?,?)", (g, json.dumps(j.models), "Запуск")
            )
        active = g
        tasks.add_task(perform, g, j.models)
        return {"id": g}
    except Exception:
        active = None
        lock.release()
        raise


@router.get("")
def jobs():
    with database() as db:
        data = db.execute(
            "select id,models,state from jobs order by rowid desc limit 100"
        ).fetchall()
    return {
        "jobs": [
            dict(
                id=g,
                models=json.loads(m),
                state="Прервано" if s == "Запуск" and g != active else s,
                total=len(json.loads(m)) * len(w.cases),
            )
            for g, m, s in data
        ],
        "remaining": w.remaining(),
        "cases": len(w.cases),
    }


def rows(g):
    with database() as db:
        if not db.execute("select 1 from jobs where id=?", (g,)).fetchone():
            raise HTTPException(404, "Серия не найдена")
        return [
            json.loads(p)
            for (p,) in db.execute(
                """select payload from runs where json_extract(payload,'$.group')=? order by rowid""",
                (g,),
            )
        ]


@router.get("/{g}")
def results(g: str):
    return rows(g)


@router.post("/{g}/stop")
def stop(g: str):
    if g != active:
        raise HTTPException(409, "Серия уже завершена")
    change(g, "Остановка")
    return {}


@router.post("/{g}/review/{rid}")
def review(g: str, rid: str, r: Review):
    with database() as db:
        db.execute("begin immediate")
        row = db.execute(
            """select payload from runs where id=? and json_extract(payload,'$.group')=? and exists(select 1 from jobs where id=?)""",
            (rid, g, g),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Нет результата")
        d = json.loads(row[0])
        if d["status"] == "error" and r.solved:
            raise HTTPException(400, "Ошибка запроса")
        d["review"] = r.solved
        d["solved"] = d["automatic"] if r.solved is None else r.solved
        db.execute(
            "update runs set payload=? where id=?",
            (json.dumps(d, ensure_ascii=False), rid),
        )
    return d


@router.get("/{g}/file/{kind}")
def download(g: str, kind: str):
    data = rows(g)
    if not data or kind not in ["runs.json", "runs.csv", "summary.csv"]:
        raise HTTPException(404, "Нет данных")
    for d in data:
        d.pop("sample", None)
    headers = {"Content-Disposition": f'attachment; filename="{g}-{kind}"'}
    if kind == "runs.json":
        return Response(
            json.dumps(data, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers=headers,
        )
    if kind == "summary.csv":
        data = summarize(data)
    else:
        for d in data:
            for a in d["attempts"]:
                d.update({"api_" + k: v for k, v in a.items()})
            d["attempts"] = json.dumps(d["attempts"])
    f = io.StringIO()
    writer = csv.DictWriter(
        f, fieldnames=list(dict.fromkeys(k for d in data for k in d))
    )
    writer.writeheader()
    for d in data:
        writer.writerow(
            {
                k: (
                    "'" + v
                    if isinstance(v, str)
                    and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                )
                for k, v in d.items()
            }
        )
    return Response("\ufeff" + f.getvalue(), media_type="text/csv", headers=headers)
