"""Hack/demo (unofficial): minimal Apache Ossie semantic model to safe SQL compiler."""

from ossie import OssieDataset, OssieField, OssieMetric, OssieSemanticModel

from .compiler import (
    CompiledQuery,
    assert_read_only,
    checked_expression,
    compile_query,
)
from .intent import (
    QueryRefused,
    SemanticQuery,
    validate_intent,
)
from .resolver import (
    AskOutcome,
    EndpointConfig,
    OpenAICompatResolver,
    ask,
    build_prompt,
    detect_endpoint,
)
from .runner import DuckDBRunner, PostgresRunner, QueryResult, QueryRunner
from .semantic import (
    OSSIE_VERSION,
    dataset_source,
    discover_model_files,
    expression_sql,
    field_named,
    is_time_field,
    load_model,
    load_models,
    metric_named,
    parse_model,
    resolve_model,
    single_dataset,
)

__all__ = [
    "AskOutcome",
    "CompiledQuery",
    "DuckDBRunner",
    "EndpointConfig",
    "OSSIE_VERSION",
    "OpenAICompatResolver",
    "OssieDataset",
    "OssieField",
    "OssieMetric",
    "OssieSemanticModel",
    "PostgresRunner",
    "QueryRefused",
    "QueryResult",
    "QueryRunner",
    "SemanticQuery",
    "ask",
    "assert_read_only",
    "build_prompt",
    "checked_expression",
    "compile_query",
    "dataset_source",
    "detect_endpoint",
    "discover_model_files",
    "expression_sql",
    "field_named",
    "is_time_field",
    "load_model",
    "load_models",
    "metric_named",
    "parse_model",
    "single_dataset",
    "resolve_model",
    "validate_intent",
]
