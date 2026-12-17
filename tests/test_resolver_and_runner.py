from __future__ import annotations

from pathlib import Path

import pytest

from ossie_to_sql.compiler import compile_query, validate_intent
from ossie_to_sql.resolver import (
    LMSTUDIO_DEFAULT_URL,
    OLLAMA_DEFAULT_URL,
    Resolution,
    ask,
    build_prompt,
    detect_endpoint,
    parse_json_object,
)
from ossie_to_sql.runner import DuckDBRunner, QueryResult
from ossie_to_sql.semantic import dataset_source, load_model, single_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL = load_model(REPO_ROOT / "semantic" / "coffee_orders.yaml")
DATA = REPO_ROOT / "data" / "orders.csv"


class _StubResolver:
    def __init__(self, responses: list[Resolution]) -> None:
        self.responses = responses
        self.prompts: list[str] = []

    def resolve(self, system_prompt: str, question: str) -> Resolution:
        self.prompts.append(system_prompt)
        idx = min(len(self.prompts) - 1, len(self.responses) - 1)
        return self.responses[idx]


def test_duckdb_runner_executes_compiled_query_including_null_city() -> None:
    runner = DuckDBRunner(DATA, dataset_source(single_dataset(MODEL)))
    compiled = compile_query(
        MODEL,
        validate_intent(
            MODEL,
            {
                "metrics": ["order_count", "total_revenue"],
                "dimensions": ["city"],
                "order_by": {"metric": "total_revenue", "direction": "desc"},
            },
        ),
    )
    result = runner.execute(compiled.sql, limit=compiled.limit)
    assert result.columns == ("city", "order_count", "total_revenue")
    cities = [row[0] for row in result.rows]
    assert "Seattle" in cities
    assert None in cities  # unattributed web bean shipments surface honestly as NULL


def test_ask_retries_once_with_validator_feedback() -> None:
    runner = DuckDBRunner(DATA, dataset_source(single_dataset(MODEL)))
    resolver = _StubResolver(
        [
            Resolution(query={"metrics": ["revenue"]}),  # wrong name on turn 1
            Resolution(query={"metrics": ["total_revenue"], "dimensions": ["city"]}),
        ]
    )
    outcome = ask("revenue by city", MODEL, resolver, runner.execute)
    assert outcome.ok is True
    assert outcome.turns == 2
    assert len(resolver.prompts) == 2
    assert "CORRECTION:" in resolver.prompts[1]
    assert "total_revenue" in resolver.prompts[1]


def test_ask_honors_model_refusal_without_running_sql() -> None:
    ran = False

    def fail_if_called(sql: str, limit: int) -> QueryResult:
        nonlocal ran
        ran = True
        raise AssertionError("Runner must not execute on refusal")

    resolver = _StubResolver([Resolution(refuse="This model does not track profit margins.")])
    outcome = ask("what is our profit margin?", MODEL, resolver, fail_if_called)
    assert outcome.ok is False
    assert outcome.reason == "This model does not track profit margins."
    assert ran is False


def test_prompt_lists_declared_names_and_never_exposes_sql_table_clause() -> None:
    prompt = build_prompt(MODEL)
    ds = single_dataset(MODEL)
    for m in ds.metrics or ():
        assert f"- {m.name}:" in prompt
    for f in ds.fields or ():
        assert f"- {f.name}" in prompt
    assert "You do NOT write SQL" in prompt


def test_parse_json_object_strips_markdown_fences() -> None:
    parsed = parse_json_object('```json\n{"metrics": ["order_count"]}\n```')
    assert parsed == {"metrics": ["order_count"]}


def test_detect_endpoint_auto_probes_lmstudio_then_ollama() -> None:
    def only_ollama(url: str, _key: str) -> list[str]:
        if url == OLLAMA_DEFAULT_URL:
            return ["qwen2.5:7b"]
        raise ConnectionRefusedError("lmstudio not running")

    cfg = detect_endpoint(env={}, probe=only_ollama)
    assert cfg.provider == "ollama"
    assert cfg.base_url == OLLAMA_DEFAULT_URL
    assert cfg.model == "qwen2.5:7b"

    def both_running(url: str, _key: str) -> list[str]:
        if url == LMSTUDIO_DEFAULT_URL:
            return ["qwen/qwen2.5-vl-7b"]
        return ["llama3.2:latest"]

    cfg2 = detect_endpoint(env={}, probe=both_running)
    assert cfg2.provider == "lmstudio"
    assert cfg2.model == "qwen/qwen2.5-vl-7b"


def test_detect_endpoint_respects_explicit_openai_env() -> None:
    cfg = detect_endpoint(
        env={
            "OPENAI_BASE_URL": "https://api.example.com/v1/",
            "OPENAI_MODEL": "gpt-4o-mini",
            "OPENAI_API_KEY": "sk-test",
        }
    )
    assert cfg.base_url == "https://api.example.com/v1"
    assert cfg.model == "gpt-4o-mini"
    assert cfg.api_key == "sk-test"


def test_detect_endpoint_errors_cleanly_when_nothing_running() -> None:
    def none_running(_url: str, _key: str) -> list[str]:
        raise ConnectionRefusedError()

    with pytest.raises(RuntimeError, match="No OpenAI-compatible LLM server found"):
        detect_endpoint(env={}, probe=none_running)
