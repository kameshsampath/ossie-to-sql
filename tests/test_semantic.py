from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ossie_to_sql.semantic import (
    OSSIE_VERSION,
    is_time_field,
    load_model,
    load_models,
    parse_model,
    resolve_model,
    single_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = REPO_ROOT / "semantic" / "coffee_orders.yaml"


def test_loads_repository_model() -> None:
    model = load_model(MODEL_PATH)
    ds = single_dataset(model)
    assert model.version == OSSIE_VERSION
    assert model.name == "coffee_shop"
    assert ds.source == "orders"
    assert ds.primary_key == ["order_id"]
    assert [m.name for m in (ds.metrics or ())] == [
        "order_count",
        "total_revenue",
        "average_order_value",
        "largest_order",
        "total_items",
        "average_discount_cents",
        "total_discount_cents",
    ]
    assert [f.name for f in (ds.fields or ()) if is_time_field(f)] == ["ordered_at"]


def test_rejects_duplicate_yaml_keys(tmp_path: Path) -> None:
    bad = tmp_path / "dup.yaml"
    bad.write_text(
        'version: "0.3.0.dev0"\nname: dup\nname: dup2\ndatasets: []\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate key"):
        load_model(bad)


def test_rejects_broken_shapes_and_namespace_collisions() -> None:
    base_dataset: dict[str, Any] = {
        "name": "orders",
        "source": "orders",
        "fields": [{"name": "city", "expression": {"sql": "city"}, "description": "city"}],
        "metrics": [{"name": "order_count", "expression": {"sql": "COUNT(*)"}, "description": "n"}],
    }
    base: dict[str, Any] = {
        "version": OSSIE_VERSION,
        "name": "x",
        "datasets": [base_dataset],
    }

    with pytest.raises(ValueError, match="at least 1 item"):
        parse_model({**base, "datasets": []})

    with pytest.raises(ValueError, match="exactly one dataset"):
        parse_model({**base, "datasets": [base_dataset, {**base_dataset, "name": "stores"}]})

    with pytest.raises(ValueError, match="no metrics"):
        parse_model({**base, "datasets": [{**base_dataset, "metrics": []}]})

    with pytest.raises(ValueError, match="no fields"):
        parse_model({**base, "datasets": [{**base_dataset, "fields": []}]})

    clash: dict[str, Any] = {
        **base,
        "datasets": [
            {
                **base_dataset,
                "metrics": [
                    {"name": "city", "expression": {"sql": "COUNT(*)"}, "description": "clash"}
                ],
            }
        ],
    }
    with pytest.raises(ValueError, match="both a field and a metric"):
        parse_model(clash)


def test_loads_multiple_models_and_resolves_by_name(tmp_path: Path) -> None:
    model_a = """
version: "0.3.0.dev0"
name: orders_model
datasets:
  - name: orders
    source: orders
    fields:
      - name: city
        expression: { sql: city }
    metrics:
      - name: order_count
        expression: { sql: COUNT(*) }
"""
    model_b = """
version: "0.3.0.dev0"
name: stores_model
datasets:
  - name: stores
    source: stores
    fields:
      - name: region
        expression: { sql: region }
    metrics:
      - name: store_count
        expression: { sql: COUNT(*) }
"""
    (tmp_path / "a.yaml").write_text(model_a, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(model_b, encoding="utf-8")

    models = load_models(tmp_path)
    assert set(models.keys()) == {"orders_model", "stores_model"}

    path, resolved = resolve_model("stores_model", tmp_path)
    assert path.name == "b.yaml"
    assert single_dataset(resolved).source == "stores"

    # Reject duplicate model names across files
    (tmp_path / "dup.yaml").write_text(model_a, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate model name"):
        load_models(tmp_path)
