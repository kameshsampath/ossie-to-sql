"""Command-line entry point for the ossie-to-sql hack/demo.

Subcommands follow the progressive story of the demo:
  1. `models`   — list discovered Apache Ossie semantic models in `semantic/`
  2. `validate` — verify YAML model(s) with Apache Ossie's official validator
  3. `compile`  — deterministic intent JSON -> safe DuckDB SQL (no LLM needed)
  4. `run`      — compile + execute against DuckDB over `data/<source>.csv`
  5. `run-sql`  — execute read-only SQL (from `--sql` or stdin) in DuckDB
  6. `probe`    — check for a running LM Studio / Ollama / OpenAI-compatible server
  7. `ask`      — resolve a natural-language question via LLM -> compiler -> DuckDB
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import click
from ossie import OssieSemanticModel
from rich.console import Console
from rich.markdown import Markdown

from .compiler import QueryRefused, assert_read_only, compile_query, validate_intent
from .resolver import (
    LMSTUDIO_DEFAULT_URL,
    OLLAMA_DEFAULT_URL,
    OpenAICompatResolver,
    detect_endpoint,
    list_models,
)
from .resolver import ask as ask_model
from .runner import DuckDBRunner, PostgresRunner, QueryRunner
from .semantic import (
    dataset_source,
    discover_model_files,
    load_model,
    resolve_model,
    single_dataset,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "semantic"
DATA_DIR = REPO_ROOT / "data"
DEFAULT_MODEL = MODELS_DIR / "coffee_orders.yaml"
VENDOR_VALIDATOR = REPO_ROOT / "vendor" / "ossie" / "validation" / "validate.py"


@dataclass(frozen=True)
class CliContext:
    """Shared CLI options passed from the root Click group to subcommands."""

    model: str | None
    data: Path | None
    pg_dsn: str | None = None


def _build_runner(ctx: CliContext, data_path: Path, model: OssieSemanticModel) -> QueryRunner:
    """Return a `PostgresRunner` when `--pg-dsn`/`OSSIE_PG_DSN` is set, else `DuckDBRunner`."""
    if ctx.pg_dsn:
        return PostgresRunner(ctx.pg_dsn)
    return DuckDBRunner(data_path, dataset_source(single_dataset(model)))


def _resolve_model_and_data(ctx: CliContext) -> tuple[Path, Path, OssieSemanticModel]:
    model_spec: str | Path = ctx.model if ctx.model is not None else DEFAULT_MODEL
    model_path, model = resolve_model(model_spec, MODELS_DIR)
    if ctx.data is not None:
        data_path = ctx.data
    else:
        source = dataset_source(single_dataset(model))
        csv_path = DATA_DIR / f"{source}.csv"
        parquet_path = DATA_DIR / f"{source}.parquet"
        data_path = csv_path if csv_path.is_file() else parquet_path
    return model_path, data_path, model


def _echo_markdown(text: str) -> None:
    """Render Markdown in interactive terminals, or print raw Markdown when piped."""
    if sys.stdout.isatty():
        Console().print(Markdown(text))
    else:
        click.echo(text)


def _render_table(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    if not columns:
        return "(no columns)"
    formatted_rows = [["—" if cell is None else str(cell) for cell in row] for row in rows]
    widths = [
        max([len(col)] + [len(row[i]) for row in formatted_rows]) for i, col in enumerate(columns)
    ]
    header = "| " + " | ".join(col.ljust(widths[i]) for i, col in enumerate(columns)) + " |"
    sep = "| " + " | ".join("-" * w for w in widths) + " |"
    body = [
        "| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(columns))) + " |"
        for row in formatted_rows
    ]
    return "\n".join([header, sep, *body]) if body else f"{header}\n{sep}\n(0 rows)"


@click.group(
    help="Hack/demo (unofficial): compile Apache Ossie semantic queries into safe DuckDB SQL."
)
@click.option(
    "--model",
    default=None,
    help="Model name (e.g. coffee_shop) or path to an Apache Ossie YAML.",
)
@click.option(
    "--data",
    type=click.Path(path_type=Path),
    default=None,
    help="Path to CSV/Parquet file (defaults to data/<dataset.source>.csv).",
)
@click.option(
    "--pg-dsn",
    envvar="OSSIE_PG_DSN",
    default=None,
    help="PostgreSQL connection DSN (or set OSSIE_PG_DSN). Uses DuckDB when omitted.",
)
@click.pass_context
def cli(ctx: click.Context, model: str | None, data: Path | None, pg_dsn: str | None) -> None:
    """Root Click command group storing shared model, data, and backend options."""
    ctx.obj = CliContext(model=model, data=data, pg_dsn=pg_dsn)


@cli.command("models")
def cmd_models() -> None:
    """List all discovered Apache Ossie semantic models in semantic/."""
    files = discover_model_files(MODELS_DIR)
    rows: list[list[object]] = []
    for path in files:
        model = load_model(path)
        ds = single_dataset(model)
        rows.append(
            [
                model.name,
                path.name,
                dataset_source(ds),
                len(ds.fields or ()),
                len(ds.metrics or ()),
            ]
        )
    click.echo(_render_table(["model", "file", "source", "fields", "metrics"], rows))


@cli.command("validate")
@click.option("--report", is_flag=True, help="Include Apache Ossie portability report.")
@click.pass_obj
def cmd_validate(ctx: CliContext, report: bool) -> None:
    """Validate Apache Ossie YAML model(s) with Apache Ossie's official validator."""
    if ctx.model is not None:
        model_path, _ = resolve_model(ctx.model, MODELS_DIR)
        targets = [model_path]
    else:
        targets = discover_model_files(MODELS_DIR)

    exit_code = 0
    for target in targets:
        cmd = [sys.executable, str(VENDOR_VALIDATOR), str(target)]
        if report:
            cmd.append("--report")
        code = subprocess.call(cmd)
        if code != 0:
            exit_code = code
    if exit_code != 0:
        raise SystemExit(exit_code)


def _load_intent(intent: str | None, intent_file: Path | None) -> object:
    """Parse an intent from --intent-file, or from --intent (inline JSON or file path)."""
    if intent is not None and intent_file is not None:
        raise click.ClickException("Pass either --intent or --intent-file, not both.")
    if intent_file is not None:
        raw = intent_file.read_text(encoding="utf-8")
    elif intent is not None:
        candidate = Path(intent)
        raw = candidate.read_text(encoding="utf-8") if candidate.is_file() else intent
    else:
        raise click.ClickException("Provide --intent '<json>' or --intent-file <path>.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"Invalid intent JSON: {exc}") from exc


@cli.command("compile")
@click.option("--intent", default=None, help="JSON query intent string or path to a JSON file.")
@click.option(
    "--intent-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to a JSON query intent file.",
)
@click.option(
    "--dialect",
    default="duckdb",
    show_default=True,
    help="Target sqlglot SQL dialect (e.g. duckdb, postgres, snowflake, bigquery).",
)
@click.pass_obj
def cmd_compile(
    ctx: CliContext, intent: str | None, intent_file: Path | None, dialect: str
) -> None:
    """Compile a JSON intent into safe SQL (no LLM needed)."""
    _, _, model = _resolve_model_and_data(ctx)
    structured = validate_intent(model, _load_intent(intent, intent_file))
    compiled = compile_query(model, structured, dialect=dialect)
    assert_read_only(compiled.sql, dialect=dialect)
    click.echo(compiled.sql)


@cli.command("run")
@click.option("--intent", default=None, help="JSON query intent string or path to a JSON file.")
@click.option(
    "--intent-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to a JSON query intent file.",
)
@click.pass_obj
def cmd_run(ctx: CliContext, intent: str | None, intent_file: Path | None) -> None:
    """Compile and execute a JSON intent in DuckDB (no LLM needed)."""
    _, data_path, model = _resolve_model_and_data(ctx)
    structured = validate_intent(model, _load_intent(intent, intent_file))
    dialect = "postgres" if ctx.pg_dsn else "duckdb"
    compiled = compile_query(model, structured, dialect=dialect)
    assert_read_only(compiled.sql, dialect=dialect)
    runner = _build_runner(ctx, data_path, model)
    result = runner.execute(compiled.sql, limit=compiled.limit)
    md = (
        f"### Compiled SQL ({dialect})\n\n"
        f"```sql\n{compiled.sql}\n```\n\n"
        f"### Result\n\n"
        f"{_render_table(result.columns, result.rows)}"
    )
    _echo_markdown(md)


@cli.command("run-sql")
@click.option("--sql", default=None, help="Read-only SQL string (reads stdin if omitted).")
@click.option("--limit", type=int, default=200, show_default=True, help="Max rows to display.")
@click.pass_obj
def cmd_run_sql(ctx: CliContext, sql: str | None, limit: int) -> None:
    """Execute read-only SQL (from --sql or stdin) against the dataset in DuckDB."""
    query = (sql if sql is not None else sys.stdin.read()).strip()
    if not query:
        raise click.ClickException("No SQL provided. Pass --sql '...' or pipe SQL on stdin.")
    _, data_path, model = _resolve_model_and_data(ctx)
    dialect = "postgres" if ctx.pg_dsn else "duckdb"
    assert_read_only(query, dialect=dialect)
    runner = _build_runner(ctx, data_path, model)
    result = runner.execute(query, limit=limit)
    click.echo(f"-- Dialect: {dialect} --")
    click.echo(_render_table(result.columns, result.rows))


@cli.command("probe")
def cmd_probe() -> None:
    """Check running local LM Studio / Ollama / OpenAI-compatible servers."""
    found = False
    for name, url in (("lmstudio", LMSTUDIO_DEFAULT_URL), ("ollama", OLLAMA_DEFAULT_URL)):
        try:
            models = list_models(url)
            found = True
            click.echo(f"[ok]   {name:10s} {url}  models={models}")
        except Exception:
            click.echo(f"[down] {name:10s} {url}")
    try:
        chosen = detect_endpoint()
        click.echo(
            f"\nSelected endpoint: {chosen.provider} ({chosen.base_url}) -> model={chosen.model}"
        )
    except RuntimeError as exc:
        if not found:
            click.echo(f"\n{exc}", err=True)
        raise SystemExit(1) from exc


@cli.command("ask")
@click.argument("question", required=False, default=None)
@click.pass_obj
def cmd_ask(ctx: CliContext, question: str | None) -> None:
    """Ask a natural-language question via an OpenAI-compatible LLM (prompts if omitted)."""
    prompt_text = question
    if not prompt_text:
        if sys.stdin.isatty():
            try:
                prompt_text = click.prompt("Ask", prompt_suffix=" > ").strip()
            except (click.Abort, EOFError):
                return
        else:
            prompt_text = sys.stdin.read().strip()
    if not prompt_text:
        raise click.ClickException("No question provided.")

    _, data_path, model = _resolve_model_and_data(ctx)
    dialect = "postgres" if ctx.pg_dsn else "duckdb"
    endpoint = detect_endpoint()
    click.echo(f"[llm] {endpoint.provider} ({endpoint.base_url}) model={endpoint.model}\n")
    resolver = OpenAICompatResolver(endpoint)
    runner = _build_runner(ctx, data_path, model)
    outcome = ask_model(prompt_text, model, resolver, runner.execute)

    if not outcome.ok:
        click.echo(f"Refused / failed (turns={outcome.turns}): {outcome.reason}", err=True)
        if outcome.sql:
            click.echo(f"\n-- Last SQL --\n{outcome.sql}", err=True)
        raise SystemExit(1)

    sections: list[str] = []
    if outcome.intent is not None:
        pretty_intent = json.dumps(outcome.intent, indent=2)
        sections.append(f"### Intent\n\n```json\n{pretty_intent}\n```")
    sections.append(f"### Compiled SQL ({dialect})\n\n```sql\n{outcome.sql}\n```")
    sections.append(f"### Result\n\n{_render_table(outcome.columns, outcome.rows)}")
    _echo_markdown("\n\n".join(sections))


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `ossie-to-sql` CLI and return a process exit code."""
    try:
        cli.main(
            args=list(argv) if argv is not None else None,
            prog_name="ossie-to-sql",
            standalone_mode=False,
        )
        return 0
    except click.ClickException as exc:
        exc.show()
        return exc.exit_code
    except click.Abort:
        return 130
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    except (QueryRefused, ValueError, RuntimeError, FileNotFoundError) as exc:
        click.echo(f"Error: {exc}", err=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
