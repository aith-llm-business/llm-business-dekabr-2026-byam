import math
import pytest
import numpy as np
import pandas as pd

from analyze import quantile, cost_from_attempts, build_monthly_costs


def test_quantile_basic():
    vals = [1, 2, 3, 4, 5]
    assert quantile(vals, 0.5) == pytest.approx(3.0)
    assert quantile(vals, 0.9) == pytest.approx(np.quantile(vals, 0.9, method="linear"))


def test_quantile_ignores_none():
    vals = [1, None, 3, 5]
    assert quantile(vals, 0.5) == pytest.approx(3.0)


def test_quantile_empty():
    assert quantile([None, None], 0.5) is None


def test_cost_from_attempts_with_cache():
    price = {"input_per_1m": 1.0, "output_per_1m": 2.0, "cached_per_1m": 0.5}
    attempts = [{"input": 1_000_000, "output": 500_000, "cached": 200_000}]
    # non_cached_in = 800k * 1 + cached 200k * 0.5 + out 500k * 2
    expected = 0.8 + 0.1 + 1.0
    assert cost_from_attempts(attempts, price) == pytest.approx(expected)


def test_cost_from_attempts_no_price():
    assert cost_from_attempts([{"input": 100, "output": 100}], {}) is None


def test_monthly_budget_api():
    comparison = pd.DataFrame([{
        "model": "m1", "cost_per_solved": 0.01,
    }])
    monthly = {"tasks_per_month": 1000, "fixed_monthly_costs": 50, "currency": "USD"}
    df = build_monthly_costs(comparison, monthly, {}, {})
    row = df.iloc[0]
    assert row["variable_monthly"] == pytest.approx(10.0)
    assert row["total_monthly"] == pytest.approx(60.0)
    assert row["cost_per_solved_task"] == pytest.approx(0.06)


def test_monthly_budget_no_load():
    comparison = pd.DataFrame([{"model": "m1", "cost_per_solved": 0.01}])
    monthly = {"tasks_per_month": None, "fixed_monthly_costs": 50, "currency": "USD"}
    df = build_monthly_costs(comparison, monthly, {}, {})
    row = df.iloc[0]
    # Отсутствие нагрузки — это не 0, а None; фиксированные расходы всё равно известны.
    assert row["total_monthly"] is None
    assert row["cost_per_solved_task"] is None
    assert row["tasks_per_month"] is None