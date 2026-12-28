"""Offline summaries. A paid batch always needs an explicit model list and opt-in."""

import argparse
import csv
import json
import sqlite3
import uuid
from contextlib import closing

import numpy as np

import workshop as w


def export(group):
    with closing(sqlite3.connect(w.DB)) as db:
        rows = [
            json.loads(r[0])
            for r in db.execute(
                'select payload from runs where json_extract(payload, "$.group")=? order by rowid',
                (group,),
            )
        ]
    if not rows:
        raise SystemExit("Нет такой группы")
    output = w.DB.parent / group
    output.mkdir(exist_ok=True)
    (output / "runs.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    summary = summarize(rows)
    with (output / "summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for s in summary for k in s))
        )
        writer.writeheader()
        writer.writerows(summary)
    print(output)


def summarize(rows):
    summary = []
    for model in sorted({r["model"] for r in rows}):
        data = [r for r in rows if r["model"] == model]
        stats = dict(
            model=model,
            n=len(data),
            solved=sum(r["solved"] is True for r in data),
            errors=sum(r["status"] == "error" for r in data),
            calls=sum(r["calls"] for r in data),
        )
        for r in data:
            r["tokens"] = (
                r["input"] + r["output"]
                if None not in [r["input"], r["output"]]
                else None
            )
        for k in ["seconds", "input", "output", "tokens"]:
            v = [r[k] for r in data if r[k] is not None]
            stats[k + "_missing"] = len(data) - len(v)
            for p in (50, 90, 95):
                stats[f"{k}_p{p}"] = (
                    round(float(np.percentile(v, p, method="linear")), 5) if v else None
                )
        currencies = {a.get("currency") for r in data for a in r["attempts"]}
        stats["cost_missing"] = sum(r["cost"] is None for r in data)
        if (
            len(currencies) == 1
            and None not in currencies
            and not stats["cost_missing"]
        ):
            stats["currency"] = currencies.pop()
            stats["total_cost"] = sum(float(r["cost"]) for r in data)
            if stats["solved"]:
                stats["per_solved"] = stats["total_cost"] / stats["solved"]
        summary.append(stats)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--export", type=str)
    p.add_argument("--models", nargs="+", default=["local"])
    p.add_argument("--allow-paid", action="store_true")
    args = p.parse_args()
    if args.export:
        if not args.export.replace("-", "").isalnum():
            p.error("Недопустимый ID")
        export(args.export)
    else:
        if set(args.models) - set(w.config()["models"]):
            p.error("Модель недоступна")
        if set(args.models) - {"local"} and not args.allow_paid:
            p.error("Для расходов требуется --allow-paid")
        group = "batch-" + uuid.uuid4().hex[:12]
        print(group, flush=True)
        for m in dict.fromkeys(args.models):
            for c in w.cases:
                row = w.run(c["questionnaire"], m, c["id"], group)["run"]
                print(m, c["id"], row["status"], flush=True)
                if (
                    row.get("reason") == "Quota"
                    or row["calls"]
                    and row["attempts"][0].get("http")
                    in (
                        401,
                        402,
                        403,
                        429,
                    )
                ):
                    export(group)
                    raise SystemExit("Остановка по лимиту или доступу")
        export(group)
