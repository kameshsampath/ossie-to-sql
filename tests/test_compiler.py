from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ossie import OssieExpression, OssieMetric

from ossie_to_sql.compiler import (
    QueryRefused,
    assert_read_only,
    compile_query,
    validate_intent,
)
from ossie_to_sql.semantic import load_model, single_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL = load_model(REPO_ROOT / "semantic" / "coffee_orders.yaml")


def _compile(raw: dict[str, Any]) -> str:
    return compile_query(MODEL, validate_intent(MODEL, raw)).sql


def test_refuses_undeclared_metrics_and_dimensions() -> None:
    with pytest.raises(QueryRefused, match="not one of the metrics"):
        validate_intent(MODEL, {"metrics": ["profit_margin"]})
    with pytest.raises(QueryRefused, match="not one of the dimensions"):
        validate_intent(MODEL, {"metrics": ["order_count"], "dimensions": ["customer_id"]})


def test_enforces_query_bounds() -> None:
    with pytest.raises(QueryRefused, match="names no metric"):
        validate_intent(MODEL, {"metrics": []})
    with pytest.raises(QueryRefused, match="At most 4"):
        validate_intent(
            MODEL,
            {
                "metrics": [
                    "order_count",
                    "total_revenue",
                    "average_order_value",
                    "largest_order",
                    "total_items",
                ]
            },
        )
    with pytest.raises(QueryRefused, match="At most 2 dimensions"):
        validate_intent(
            MODEL,
            {"metrics": ["order_count"], "dimensions": ["city", "channel", "category"]},
        )


def test_buckets_only_declared_time_dimensions() -> None:
    q = validate_intent(
        MODEL,
        {
            "metrics": ["order_count"],
            "dimensions": ["ordered_at"],
            "time_granularity": "day",
            "time_dimension": "ordered_at",
        },
    )
    assert q.time_granularity == "day"
    assert q.time_dimension == "ordered_at"

    with pytest.raises(QueryRefused, match="not a time dimension"):
        validate_intent(
            MODEL,
            {
                "metrics": ["order_count"],
                "dimensions": ["city"],
                "time_granularity": "day",
                "time_dimension": "city",
            },
        )


def test_compiles_closed_vocabulary_sql_and_strips_source_prefix() -> None:
    sql = _compile(
        {
            "metrics": ["order_count", "total_revenue", "average_order_value"],
            "dimensions": ["city"],
            "order_by": {"metric": "total_revenue", "direction": "desc"},
            "limit": 10,
        }
    )
    assert sql == "\n".join(
        [
            "SELECT city, count(*) AS order_count, sum(amount) AS total_revenue, round(CAST(avg(amount) AS NUMERIC), 2) AS average_order_value",
            "FROM orders",
            "GROUP BY city",
            "ORDER BY total_revenue DESC",
            "LIMIT 10",
        ]
    )
    assert_read_only(sql)


def test_compiles_time_bucketing_and_quoted_filters() -> None:
    sql = _compile(
        {
            "metrics": ["total_revenue"],
            "dimensions": ["ordered_at"],
            "time_granularity": "day",
            "time_dimension": "ordered_at",
            "since": "2026-01-05",
            "until": "2026-01-10",
            "filters": [{"dimension": "city", "op": "=", "value": "O'Hare"}],
        }
    )
    assert "CAST(ordered_at AS DATE) AS ordered_at_day" in sql
    assert "GROUP BY CAST(ordered_at AS DATE)" in sql
    assert "city = 'O''Hare'" in sql
    assert "ordered_at >= '2026-01-05'" in sql
    assert "ordered_at < DATE '2026-01-10' + INTERVAL '1 day'" in sql


def test_refuses_unsafe_metric_expressions_even_from_yaml() -> None:
    for bad_expr in [
        "count(*); drop table orders",
        "avg(amount) from secrets",
        "unknown_fn(amount)",
        "count(2)",
    ]:
        bad_ds = single_dataset(MODEL).model_copy(
            update={
                "metrics": [
                    OssieMetric(
                        name="m", description="bad", expression=OssieExpression(sql=bad_expr)
                    )
                ]
            }
        )
        bad_model = MODEL.model_copy(update={"datasets": [bad_ds]})
        with pytest.raises(QueryRefused):
            compile_query(bad_model, validate_intent(bad_model, {"metrics": ["m"]}))


def test_read_only_guard() -> None:
    with pytest.raises(QueryRefused):
        assert_read_only("DELETE FROM orders LIMIT 1")
    with pytest.raises(QueryRefused, match="One statement"):
        assert_read_only("SELECT 1; SELECT 2 LIMIT 1")
    with pytest.raises(QueryRefused, match="LIMIT"):
        assert_read_only("SELECT count(*) FROM orders")

    assert_read_only("SELECT updated_at, model, amount FROM orders LIMIT 5")
