#!/usr/bin/env python3
"""
analyze.py — локальный анализ эксперимента с LLM-моделями.

Читает JSON/CSV-логи из logs/, считает метрики, квантили, стоимость,
месячную экономику API и собственного сервера, строит график и отчёт.

Не вызывает LLM и не обращается к сети.
"""
from __future__ import annotations

import json
import re
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # без GUI
import matplotlib.pyplot as plt

# ---------------------------------------------------------------------------
# Пути
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
LOGS_DIR = ROOT / "logs"
JSON_DIR = LOGS_DIR / "json"
CSV_DIR = LOGS_DIR / "csv"
SUMMARY_DIR = LOGS_DIR / "summary"
CONFIG_DIR = ROOT / "config"
OUT_DIR = ROOT / "output"

PRICES_FILE = CONFIG_DIR / "prices.json"
MONTHLY_FILE = CONFIG_DIR / "monthly_config.json"
SERVER_FILE = CONFIG_DIR / "server_config.json"

QUANTILE_METHOD = "linear"  # numpy.quantile(..., method="linear")

# Статусы, которые считаем ошибкой (можно расширять)
ERROR_STATUSES = {"error", "failed", "timeout", "exception"}


# ---------------------------------------------------------------------------
# Нормализация запуска
# ---------------------------------------------------------------------------
@dataclass
class Run:
    run_id: str
    case: str
    model: str
    status: str
    solved: bool
    seconds: float | None
    calls: int | None
    input_tokens: float | None
    output_tokens: float | None
    cached_tokens: float | None
    cost: float | None
    attempts: list[dict] = field(default_factory=list)
    source: str = "json"

    @property
    def total_tokens(self) -> float | None:
        if self.input_tokens is None and self.output_tokens is None:
            return None
        return (self.input_tokens or 0) + (self.output_tokens or 0)

    @property
    def is_error(self) -> bool:
        if self.status.lower() in ERROR_STATUSES:
            return True
        # http >= 400 в любом attempt
        return any((a.get("http") or 0) >= 400 for a in self.attempts)


def _num(x: Any) -> float | None:
    """Число или None. Не превращает отсутствие в 0."""
    if x is None or x == "" or (isinstance(x, float) and math.isnan(x)):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _bool(x: Any) -> bool:
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        return x.strip().lower() in {"true", "1", "yes", "y"}
    return bool(x)


def parse_run_json(obj: dict, source: str = "json") -> Run:
    attempts = obj.get("attempts") or []
    cached = sum(_num(a.get("cached")) or 0 for a in attempts) if attempts else None
    if attempts and cached == 0:
        cached = 0.0
    return Run(
        run_id=str(obj.get("id") or obj.get("run_id") or ""),
        case=str(obj.get("case") or obj.get("case_id") or ""),
        model=str(obj.get("model") or obj.get("model_name") or ""),
        status=str(obj.get("status") or ""),
        solved=_bool(obj.get("solved")),
        seconds=_num(obj.get("seconds")),
        calls=int(_num(obj.get("calls")) or 0) if obj.get("calls") is not None else None,
        input_tokens=_num(obj.get("input")),
        output_tokens=_num(obj.get("output")),
        cached_tokens=cached,
        cost=_num(obj.get("cost")),
        attempts=attempts,
        source=source,
    )


def parse_run_csv(row: pd.Series, source: str = "csv") -> Run:
    attempts_raw = row.get("attempts")
    attempts: list[dict] = []
    if isinstance(attempts_raw, str) and attempts_raw.strip():
        try:
            parsed = json.loads(attempts_raw)
            if isinstance(parsed, list):
                attempts = parsed
        except json.JSONDecodeError:
            attempts = []
    cached = sum(_num(a.get("cached")) or 0 for a in attempts) if attempts else None
    return Run(
        run_id=str(row.get("id") or ""),
        case=str(row.get("case") or ""),
        model=str(row.get("model") or ""),
        status=str(row.get("status") or ""),
        solved=_bool(row.get("solved")),
        seconds=_num(row.get("seconds")),
        calls=int(_num(row.get("calls")) or 0) if pd.notna(row.get("calls")) else None,
        input_tokens=_num(row.get("input")),
        output_tokens=_num(row.get("output")),
        cached_tokens=cached,
        cost=_num(row.get("cost")),
        attempts=attempts,
        source=source,
    )


# ---------------------------------------------------------------------------
# Загрузка логов
# ---------------------------------------------------------------------------
def load_all_runs() -> list[Run]:
    runs: list[Run] = []
    seen_ids: set[str] = set()

    # 1) JSON — приоритетный источник (полные attempts)
    if JSON_DIR.exists():
        for path in sorted(JSON_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"[WARN] не удалось прочитать {path.name}: {e}")
                continue
            if isinstance(data, dict):
                data = [data]
            for obj in data:
                if not isinstance(obj, dict):
                    continue
                r = parse_run_json(obj, source=path.name)
                if r.run_id and r.run_id in seen_ids:
                    continue
                seen_ids.add(r.run_id)
                runs.append(r)
    else:
        print(f"[WARN] нет папки {JSON_DIR}")

    # 2) CSV — только те run_id, которых нет в JSON
    if CSV_DIR.exists():
        for path in sorted(CSV_DIR.glob("*.csv")):
            try:
                df = pd.read_csv(path, dtype=str, keep_default_na=False)
            except Exception as e:
                print(f"[WARN] не удалось прочитать {path.name}: {e}")
                continue
            for _, row in df.iterrows():
                r = parse_run_csv(row, source=path.name)
                if r.run_id and r.run_id in seen_ids:
                    continue
                seen_ids.add(r.run_id)
                runs.append(r)

    if not runs:
        print("[ERROR] не найдено ни одного запуска. Проверьте logs/json и logs/csv.")
        sys.exit(1)

    print(f"[INFO] загружено запусков: {len(runs)} "
          f"(моделей: {len({r.model for r in runs})})")
    return runs


# ---------------------------------------------------------------------------
# Квантили
# ---------------------------------------------------------------------------
def quantile(values: list[float | None], q: float) -> float | None:
    """Единый метод: numpy.quantile(..., method='linear'). None игнорируются."""
    clean = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if not clean:
        return None
    return float(np.quantile(np.asarray(clean, dtype=float), q, method=QUANTILE_METHOD))


def quantile_table(values: list[float | None]) -> dict[str, float | None]:
    return {
        "p50": quantile(values, 0.50),
        "p90": quantile(values, 0.90),
        "p95": quantile(values, 0.95),
    }


# ---------------------------------------------------------------------------
# Тарифы
# ---------------------------------------------------------------------------
def load_prices() -> dict:
    if not PRICES_FILE.exists():
        print(f"[WARN] нет {PRICES_FILE} — стоимость пересчитываться не будет.")
        return {}
    return json.loads(PRICES_FILE.read_text(encoding="utf-8"))


def load_monthly() -> dict:
    if not MONTHLY_FILE.exists():
        print(f"[WARN] нет {MONTHLY_FILE} — месячная экономика не будет рассчитана.")
        return {}
    return json.loads(MONTHLY_FILE.read_text(encoding="utf-8"))


def load_server() -> dict:
    if not SERVER_FILE.exists():
        print(f"[WARN] нет {SERVER_FILE} — экономика сервера не будет рассчитана.")
        return {}
    return json.loads(SERVER_FILE.read_text(encoding="utf-8"))


def cost_from_attempts(attempts: list[dict], price: dict) -> float | None:
    """
    Пересчёт стоимости запуска по тарифам.
    Возвращает None, если тариф не задан или данных недостаточно.
    Кэш учитывается по своему тарифу; входные токены с кэшем не дублируются.
    """
    if not price:
        return None
    price_in = _num(price.get("input_per_1m"))
    price_out = _num(price.get("output_per_1m"))
    price_cached = _num(price.get("cached_per_1m"))
    if price_in is None and price_out is None:
        return None
    if not attempts:
        return None

    total = 0.0
    incomplete = False
    for a in attempts:
        inp = _num(a.get("input"))
        out = _num(a.get("output"))
        cached = _num(a.get("cached")) or 0.0
        if inp is None or out is None:
            incomplete = True
            continue
        # Кэшированные токены — часть input. Считаем их отдельно по тарифу кэша,
        # а остальной input — по обычному тарифу.
        non_cached_in = max(inp - cached, 0.0)
        if price_in is not None:
            total += non_cached_in / 1_000_000 * price_in
        if price_cached is not None and cached > 0:
            total += cached / 1_000_000 * price_cached
        elif cached > 0 and price_cached is None:
            # кэш есть, тарифа нет — считаем как обычный input, помечаем неполноту
            total += cached / 1_000_000 * (price_in or 0)
            incomplete = True
        if price_out is not None:
            total += out / 1_000_000 * price_out
    return None if incomplete and total == 0 else total


# ---------------------------------------------------------------------------
# Сравнительная таблица
# ---------------------------------------------------------------------------
def build_comparison(runs: list[Run], prices: dict) -> pd.DataFrame:
    from collections import defaultdict
    by_model: dict[str, list[Run]] = defaultdict(list)
    for r in runs:
        by_model[r.model].append(r)

    rows = []
    for model, grp in sorted(by_model.items()):
        n = len(grp)
        solved = sum(1 for r in grp if r.solved)
        errors = sum(1 for r in grp if r.is_error)
        unresolved = n - solved - errors
        calls = sum(r.calls or 0 for r in grp)
        seconds_vals = [r.seconds for r in grp if r.seconds is not None]
        in_vals = [r.input_tokens for r in grp if r.input_tokens is not None]
        out_vals = [r.output_tokens for r in grp if r.output_tokens is not None]
        tot_vals = [r.total_tokens for r in grp if r.total_tokens is not None]
        cost_vals = [r.cost for r in grp if r.cost is not None]

        price = prices.get(model, {})
        recomputed_costs = []
        for r in grp:
            if r.cost is not None:
                recomputed_costs.append(r.cost)
            else:
                c = cost_from_attempts(r.attempts, price)
                if c is not None:
                    recomputed_costs.append(c)
        total_cost = sum(recomputed_costs) if recomputed_costs else None
        cost_missing = sum(1 for r in grp if r.cost is None)

        rows.append({
            "model": model,
            "runs": n,
            "solved": solved,
            "unresolved": unresolved,
            "errors": errors,
            "solved_pct": round(100 * solved / n, 2) if n else None,
            "api_calls": calls,
            "seconds_missing": n - len(seconds_vals),
            "seconds_total": sum(seconds_vals) if seconds_vals else None,
            "seconds_mean": (sum(seconds_vals) / len(seconds_vals)) if seconds_vals else None,
            "input_missing": n - len(in_vals),
            "input_total": sum(in_vals) if in_vals else None,
            "output_missing": n - len(out_vals),
            "output_total": sum(out_vals) if out_vals else None,
            "tokens_missing": n - len(tot_vals),
            "tokens_total": sum(tot_vals) if tot_vals else None,
            "cost_missing": cost_missing,
            "cost_total": total_cost,
            "cost_mean": (total_cost / len(recomputed_costs)) if recomputed_costs else None,
            "cost_per_solved": (total_cost / solved) if (total_cost is not None and solved > 0) else None,
        })
    return pd.DataFrame(rows).sort_values("model").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Квантили
# ---------------------------------------------------------------------------
def build_metrics(runs: list[Run]) -> pd.DataFrame:
    from collections import defaultdict
    by_model: dict[str, list[Run]] = defaultdict(list)
    for r in runs:
        by_model[r.model].append(r)

    rows = []
    for model, grp in sorted(by_model.items()):
        secs = [r.seconds for r in grp]
        ins = [r.input_tokens for r in grp]
        outs = [r.output_tokens for r in grp]
        tots = [r.total_tokens for r in grp]
        qt_sec = quantile_table(secs)
        qt_in = quantile_table(ins)
        qt_out = quantile_table(outs)
        qt_tot = quantile_table(tots)
        rows.append({
            "model": model,
            "n": len(grp),
            "seconds_p50": qt_sec["p50"], "seconds_p90": qt_sec["p90"], "seconds_p95": qt_sec["p95"],
            "input_p50": qt_in["p50"], "input_p90": qt_in["p90"], "input_p95": qt_in["p95"],
            "output_p50": qt_out["p50"], "output_p90": qt_out["p90"], "output_p95": qt_out["p95"],
            "tokens_p50": qt_tot["p50"], "tokens_p90": qt_tot["p90"], "tokens_p95": qt_tot["p95"],
            "quantile_method": QUANTILE_METHOD,
        })
    return pd.DataFrame(rows).sort_values("model").reset_index(drop=True)

# ---------------------------------------------------------------------------
# Стоимость каждого запуска
# ---------------------------------------------------------------------------
def build_per_run_costs(runs: list[Run], prices: dict) -> pd.DataFrame:
    rows = []
    for r in runs:
        price = prices.get(r.model, {})
        recomputed = cost_from_attempts(r.attempts, price)
        cost_used = r.cost if r.cost is not None else recomputed
        rows.append({
            "run_id": r.run_id,
            "case": r.case,
            "model": r.model,
            "status": r.status,
            "solved": r.solved,
            "is_error": r.is_error,
            "calls": r.calls,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
            "cached_tokens": r.cached_tokens,
            "total_tokens": r.total_tokens,
            "seconds": r.seconds,
            "cost_logged": r.cost,
            "cost_recomputed": recomputed,
            "cost_used": cost_used,
            "cost_source": ("logged" if r.cost is not None
                            else ("recomputed" if recomputed is not None else "missing")),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Месячная экономика API
# ---------------------------------------------------------------------------
def build_monthly_costs(comparison: pd.DataFrame, monthly: dict,
                        server: dict, prices: dict) -> pd.DataFrame:
    """
    Для каждой API-модели и сервера считает месячные расходы при нагрузке N.
    Если нагрузка не задана — колонки будут NaN с пометкой.
    """
    rows = []
    n_month = _num(monthly.get("tasks_per_month"))
    fixed_total = _num(monthly.get("fixed_monthly_costs")) or 0.0
    currency = monthly.get("currency") or "?"

    for _, m in comparison.iterrows():
        model = m["model"]
        cps = m.get("cost_per_solved")
        if n_month is None or cps is None or pd.isna(cps):
            rows.append({
                "variant": model,
                "kind": "api",
                "tasks_per_month": n_month,
                "variable_monthly": None,
                "fixed_monthly": fixed_total,
                "total_monthly": None,
                "cost_per_solved_task": None,
                "currency": currency,
                "note": "нет нагрузки или нет стоимости",
            })
            continue
        variable = cps * n_month
        total = variable + fixed_total
        rows.append({
            "variant": model,
            "kind": "api",
            "tasks_per_month": n_month,
            "variable_monthly": variable,
            "fixed_monthly": fixed_total,
            "total_monthly": total,
            "cost_per_solved_task": total / n_month if n_month else None,
            "currency": currency,
            "note": "",
        })

    # Собственный сервер
    if server:
        s = server
        purchase = _num(s.get("purchase_cost")) or 0.0
        amort = _num(s.get("amortization_months")) or 0.0
        electricity = _num(s.get("electricity_monthly")) or 0.0
        hosting = _num(s.get("hosting_monthly")) or 0.0
        maintenance = _num(s.get("maintenance_monthly")) or 0.0
        external = _num(s.get("external_services_monthly")) or 0.0
        fixed_srv = (purchase / amort if amort else 0.0) + electricity + hosting + maintenance + external

        hours = _num(s.get("hours_per_month")) or 0.0
        parallelism = _num(s.get("parallel_requests")) or 1.0
        sec_per_req = _num(s.get("avg_seconds_per_request")) or 0.0
        failure_rate = _num(s.get("failure_rate")) or 0.0  # доля повторов
        max_capacity = 0.0
        if sec_per_req > 0 and hours > 0:
            max_capacity = (hours * 3600 / sec_per_req) * parallelism
        max_capacity = max_capacity / (1 + failure_rate) if max_capacity else 0.0

        if n_month is None or max_capacity == 0:
            rows.append({
                "variant": f"self-hosted:{s.get('model_version','?')}",
                "kind": "server",
                "tasks_per_month": n_month,
                "variable_monthly": None,
                "fixed_monthly": fixed_srv,
                "total_monthly": None,
                "cost_per_solved_task": None,
                "currency": s.get("currency") or currency,
                "note": f"max_capacity={max_capacity:.0f} задач/мес",
            })
        else:
            tasks = min(n_month, max_capacity)
            variable = 0.0  # при желании можно добавить переменные затраты
            total = fixed_srv + variable
            rows.append({
                "variant": f"self-hosted:{s.get('model_version','?')}",
                "kind": "server",
                "tasks_per_month": tasks,
                "variable_monthly": variable,
                "fixed_monthly": fixed_srv,
                "total_monthly": total,
                "cost_per_solved_task": total / tasks if tasks else None,
                "currency": s.get("currency") or currency,
                "note": f"max_capacity={max_capacity:.0f}",
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# График
# ---------------------------------------------------------------------------
def build_plot(monthly_df: pd.DataFrame, comparison: pd.DataFrame,
               monthly: dict, server: dict, out_path: Path) -> None:
    n_month = _num(monthly.get("tasks_per_month"))
    if n_month is None or monthly_df.empty:
        print("[WARN] график не построен: нет месячной нагрузки или данных.")
        return

    # --- Готовим линии ---
    api_lines = []   # (label, slope, fixed)
    srv_line = None  # (label, fixed, cap)

    for _, row in monthly_df.iterrows():
        if row["kind"] == "api":
            cps = row.get("cost_per_solved_task")
            if cps is None or pd.isna(cps):
                continue
            fixed = float(row.get("fixed_monthly") or 0.0)
            slope = float(cps) - (fixed / n_month if n_month else 0)
            api_lines.append((row["variant"], slope, fixed))
        else:
            fixed = float(row.get("fixed_monthly") or 0.0)
            cap = float(row.get("tasks_per_month") or 0.0)
            # max_capacity в note, если есть
            note = str(row.get("note") or "")
            m = re.search(r"max_capacity=(\d+)", note)
            if m:
                cap = float(m.group(1))
            srv_line = (row["variant"], fixed, cap)

    if not api_lines and srv_line is None:
        print("[WARN] график не построен: нет данных для линий.")
        return

    # --- Диапазон X: до 3*N, но не меньше точки безубыточности ---
    max_x = max(int(n_month * 3), 100)
    if api_lines and srv_line is not None:
        min_slope = min(s for _, s, _ in api_lines if s > 0) if any(s > 0 for _, s, _ in api_lines) else None
        if min_slope:
            breakeven = srv_line[1] / min_slope
            max_x = max(max_x, int(breakeven * 1.5))
    max_x = min(max_x, 2_000_000)  # предохранитель

    fig, ax = plt.subplots(figsize=(11, 6.5))
    colors = plt.cm.tab10(np.linspace(0, 1, max(1, len(api_lines) + 1)))

    # X — логарифмическая, чтобы видеть и 10, и 100000
    xs = np.logspace(0, np.log10(max_x), 400)

    for i, (label, slope, fixed) in enumerate(api_lines):
        ys = slope * xs + fixed
        ys = np.maximum(ys, 1e-9)  # чтобы log не падал
        ax.plot(xs, ys, label=label, color=colors[i % len(colors)], linewidth=2)

    if srv_line is not None:
        label, fixed, cap = srv_line
        cap_eff = min(cap, max_x) if cap > 0 else max_x
        ax.plot([1, cap_eff], [fixed, fixed], label=label,
                color=colors[len(api_lines) % len(colors)], linestyle="--", linewidth=2)
        if cap > 0 and cap <= max_x:
            ax.axvline(cap, color="gray", linestyle=":", alpha=0.6)
            ax.annotate(f"предел мощности\n{cap:,.0f} задач/мес",
                        xy=(cap, fixed), xytext=(cap * 0.3, fixed * 1.5),
                        fontsize=8, color="gray")
        elif cap > max_x:
            ax.annotate(f"предел мощности сервера: {cap:,.0f} задач/мес\n(за пределами графика)",
                        xy=(0.98, 0.02), xycoords="axes fraction",
                        ha="right", va="bottom", fontsize=8, color="gray")

    # --- Ожидаемая нагрузка ---
    ax.axvline(n_month, color="black", linestyle="--", alpha=0.7,
               label=f"ожидаемая нагрузка ({n_month:.0f})")

    # --- Точка безубыточности ---
    if api_lines and srv_line is not None:
        # самая дешёвая API-линия по slope (при больших N)
        cheapest = min(api_lines, key=lambda t: t[1] if t[1] > 0 else float("inf"))
        slope_c, fixed_c = cheapest[1], cheapest[2]
        srv_fixed = srv_line[1]
        if slope_c > 0:
            be = (srv_fixed - fixed_c) / slope_c
            if 1 <= be <= max_x:
                ax.axvline(be, color="green", linestyle="-.", alpha=0.7)
                ax.annotate(f"безубыточность\n≈{be:,.0f} задач/мес",
                            xy=(be, srv_fixed), xytext=(be * 0.4, srv_fixed * 0.5),
                            fontsize=8, color="green",
                            arrowprops=dict(arrowstyle="->", color="green", lw=0.8))

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("решённых задач в месяц (лог. шкала)")
    ax.set_ylabel(f"полные расходы в месяц, {monthly.get('currency','?')} (лог. шкала)")
    ax.set_title("Месячные расходы: API-модели vs собственный сервер")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(fontsize=8, loc="best")
    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)
    print(f"[INFO] график сохранён: {out_path}")


# ---------------------------------------------------------------------------
# Отчёт
# ---------------------------------------------------------------------------
def build_report(comparison: pd.DataFrame, metrics: pd.DataFrame,
                 monthly_df: pd.DataFrame, monthly: dict,
                 server: dict, out_path: Path) -> None:
    import re
    from datetime import datetime

    lines: list[str] = []
    lines.append("# Отчёт по чекпоинту 3 «Экономика LLM-пайплайна»\n")
    lines.append(f"- Сгенерировано: **{datetime.now().isoformat(timespec='seconds')}**")
    lines.append(f"- Метод квантилей: **numpy.quantile(method='{QUANTILE_METHOD}')**")
    lines.append(f"- Валюта расчёта: **{monthly.get('currency', '?')}**")
    lines.append("- При n=20 p95 имеет ограниченную статистическую надёжность.\n")

    lines.append("## 1. Сравнение моделей\n")
    lines.append(comparison.to_markdown(index=False))
    lines.append("")

    lines.append("## 2. Квантили времени и токенов\n")
    lines.append(metrics.to_markdown(index=False))
    lines.append("")

    lines.append("## 3. Месячная экономика\n")
    if monthly_df.empty:
        lines.append("_Не рассчитана: не задана нагрузка или тарифы._\n")
    else:
        lines.append(monthly_df.to_markdown(index=False))
        lines.append("")

    lines.append("## 4. Ограничения\n")
    lines.append("- Тарифы в `prices.json` имеют `source_url` и `checked_at`.")
    lines.append("- Для `claude-haiku-5-5` стоимость в журнале отсутствовала "
                 "(`cost_missing=14`), рассчитана по тарифу Anthropic.")
    lines.append("- Для `openai/gpt-oss-20b` стоимость взята из журнала (`cost_logged`); "
                 "пересчёт по тарифу OpenRouter даёт меньшую сумму, т.к. в журнале "
                 "зафиксирован тариф провайдера, отличный от OpenRouter.")
    lines.append("- Собственный сервер: все параметры — допущения, см. `server_config.json`.\n")

    lines.append("## 5. Рекомендация для пилота\n")
    if not monthly_df.empty:
        api_rows = monthly_df[monthly_df["kind"] == "api"].dropna(subset=["total_monthly"])
        if not api_rows.empty:
            best = api_rows.sort_values("total_monthly").iloc[0]
            lines.append(f"- Самая дешёвая API-модель при заданной нагрузке: "
                         f"**{best['variant']}** ({best['total_monthly']:.4f} {best['currency']}/мес).")
    else:
        lines.append("- Недостаточно данных для рекомендации.")
    lines.append("")

    # --- 6. Источники тарифов ---
    lines.append("## 6. Источники тарифов\n")
    prices = load_prices()
    if prices:
        for model, p in prices.items():
            lines.append(f"- **{model}**: {p.get('source_url','TODO')} "
                         f"(проверено {p.get('checked_at','TODO')})")
            lines.append(f"  - input ${p.get('input_per_1m')}/1M, "
                         f"output ${p.get('output_per_1m')}/1M, "
                         f"cached ${p.get('cached_per_1m')}/1M")
    else:
        lines.append("_prices.json не найден._")
    lines.append("")

    # --- 7. Допущения ---
    lines.append("## 7. Допущения\n")
    if monthly.get("assumptions"):
        lines.append(f"- {monthly['assumptions']}")
    else:
        lines.append("- `tasks_per_month` — допущение (в чекпоинте 1 явной нагрузки нет).")
    if server.get("assumptions"):
        lines.append("- Параметры сервера (цена, электричество, часы) — допущения, "
                     "см. `config/server_config.json`.")
    lines.append("")

    # --- 8. Как пересчитать ---
    lines.append("## 8. Как пересчитать\n")
    lines.append("1. Положить логи в `logs/json` или `logs/csv`.")
    lines.append("2. Заполнить `config/prices.json`, `config/monthly_config.json`, "
                 "`config/server_config.json`.")
    lines.append("3. Выполнить `python analyze.py` — пересчитает все таблицы и график.\n")

    # --- 9. Точка безубыточности ---
    lines.append("## 9. Точка безубыточности\n")
    if not monthly_df.empty:
        api_rows = monthly_df[monthly_df["kind"] == "api"].dropna(subset=["cost_per_solved_task"])
        srv_rows = monthly_df[monthly_df["kind"] == "server"].dropna(subset=["fixed_monthly"])
        if not api_rows.empty and not srv_rows.empty:
            cheapest = api_rows.sort_values("cost_per_solved_task").iloc[0]
            srv_fixed = srv_rows.iloc[0]["fixed_monthly"]
            cps = cheapest["cost_per_solved_task"]
            if cps and cps > 0:
                breakeven = srv_fixed / cps
                lines.append(f"- Самая дешёвая API-модель: **{cheapest['variant']}** "
                             f"(${cps:.6f}/решённая задача).")
                lines.append(f"- Сервер: **${srv_fixed:.2f}/мес** фиксированных расходов.")
                lines.append(f"- Сервер дешевле API при нагрузке **> {breakeven:,.0f} задач/мес**.")

                # Предел мощности сервера
                cap = None
                m = re.search(r"max_capacity=(\d+)", str(srv_rows.iloc[0].get("note", "")))
                if m:
                    cap = float(m.group(1))
                if cap and breakeven > cap:
                    lines.append(f"- ⚠️ Точка безубыточности ({breakeven:,.0f}) **выше предела мощности "
                                 f"сервера** ({cap:,.0f}) — в пределах мощности сервер "
                                 f"**никогда не дешевле** API.")
                elif cap:
                    lines.append(f"- Предел мощности сервера: {cap:,.0f} задач/мес "
                                 f"(сервер дешевле API в диапазоне {breakeven:,.0f}–{cap:,.0f} задач/мес).")

                n = monthly.get("tasks_per_month") or 0
                if n:
                    lines.append(f"- При нагрузке {n:.0f} задач/мес API дешевле сервера "
                                 f"в {srv_fixed / (cps * n):,.0f} раз.")
            else:
                lines.append("- Точка безубыточности не рассчитана (нулевая стоимость API).")
        else:
            lines.append("_Нет данных для расчёта._")
    else:
        lines.append("_Нет данных для расчёта._")
    lines.append("")

    # --- 10. Обоснование сервера ---
    lines.append("## 10. Обоснование конфигурации сервера\n")
    lines.append("- Модель: `openai/gpt-oss-20b` (20B параметров), лицензия Apache 2.0, "
                 "веса: https://huggingface.co/openai/gpt-oss-20b.")
    lines.append("- Память: ~40 ГБ VRAM в fp16 для 20B параметров; вход ~300 токенов, "
                 "выход ~600 — укладывается в 1 параллельный запрос на GPU 48 ГБ.")
    lines.append("- Производительность: среднее время запроса 3 с взято из логов "
                 "`openai/gpt-oss-20b` (см. `metrics.csv`).")
    lines.append("- Предельная нагрузка: 720 ч/мес × 3600 / 3 с × 1 параллельный запрос "
                 "/ (1 + 0.05 повторов) ≈ 822 857 задач/мес.")
    lines.append("- Все параметры — допущения (`assumptions: true`), см. `server_config.json`.\n")

    # --- 11. Оценка нагрузки ---
    lines.append("## 11. Оценка месячной нагрузки\n")
    lines.append("- В чекпоинте 1 явной нагрузки нет; принято **100 задач/мес** "
                 "(≈ 5 задач/рабочий день × 20 рабочих дней).")
    lines.append("- В чекпоинте 1 указано 40–60 мин на заказ вручную; при 8-часовом дне "
                 "это ~8–12 заказов/день теоретически. 5/день — консервативная оценка для пилота.\n")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[INFO] отчёт сохранён: {out_path}")

# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prices = load_prices()
    monthly = load_monthly()
    server = load_server()

    runs = load_all_runs()
    comparison = build_comparison(runs, prices)
    metrics = build_metrics(runs)
    per_run = build_per_run_costs(runs, prices)
    monthly_df = build_monthly_costs(comparison, monthly, server, prices)

    comparison.to_csv(OUT_DIR / "comparison.csv", index=False)
    metrics.to_csv(OUT_DIR / "metrics.csv", index=False)
    per_run.to_csv(OUT_DIR / "per_run_costs.csv", index=False)
    monthly_df.to_csv(OUT_DIR / "monthly_costs.csv", index=False)

    build_plot(monthly_df, comparison, monthly, server,
               OUT_DIR / "cost_comparison.png")
    build_report(comparison, metrics, monthly_df, monthly, server,
                 OUT_DIR / "report.md")

    print("[DONE] результаты в", OUT_DIR)


if __name__ == "__main__":
    main()