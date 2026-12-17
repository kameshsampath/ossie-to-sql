# ossie-to-sql

> [!WARNING]
> **Unofficial educational demo.** This repository is a personal experiment—not an official Apache Ossie implementation or production runtime. For the official specification, validator, and Python SDK, see [`apache/ossie`](https://github.com/apache/ossie).

A minimal, vendor-neutral **Apache Ossie (`0.3.0.dev0`)** semantic-model-to-SQL compiler in Python, DuckDB, PostgreSQL, and SQLGlot.

Define one Apache Ossie YAML file. Validate it against the standard. Compile closed-vocabulary JSON intents into read-only SQL—with or without an LLM.

> Read the full walkthrough on [Medium](https://medium.com/@kameshsampath/stop-asking-llms-to-write-sql-intent-driven-analytics-with-apache-ossie-a7fd6304bacc) or watch the 80-second end-to-end demo (DuckDB -> PostgreSQL 17 + local 3B LLM):

[![Watch the end-to-end demo: Apache Ossie on DuckDB & PostgreSQL 17](https://img.youtube.com/vi/7jMa6tLfxeI/maxresdefault.jpg)](https://youtu.be/7jMa6tLfxeI)

## Why This Demo Exists

Most "AI + Semantic Layer" demos paste YAML into a prompt and still ask an LLM to write SQL. This demo uses a **closed-vocabulary** pattern instead: the LLM can only choose from the fixed list of metric and dimension names declared in the Apache Ossie YAML. It never writes SQL, never sees physical table names, and cannot invent columns or formulas—a deterministic compiler validates the intent and builds read-only SQL from those approved names.

Think of the Apache Ossie YAML as a portable descriptor: define it once, validate it against the standard, and plug it into any consumer.

```mermaid
flowchart TB
    YAML["semantic/coffee_orders.yaml<br/>(Apache Ossie 0.3.0.dev0 + ai_context)"]
    VAL["Official Apache Ossie Validator<br/>(validate.py)"]
    NL["User Question<br/>(optional)"]
    LLM["Local / Hosted LLM<br/>(picks names only, no SQL)"]
    INTENT["Closed-Vocabulary<br/>JSON Intent (intent.py)"]
    COMP["Deterministic Compiler + SQLGlot<br/>(compiler.py)"]
    DB["DuckDB / PostgreSQL (read-only)<br/>(runner.py)"]
    OTHER["Other Apache Ossie Consumers<br/>(Snowflake, dbt, Apache Polaris, ...)"]

    YAML -. "validated by" .-> VAL
    YAML --> LLM
    YAML --> INTENT
    YAML --> COMP
    YAML -. "portable contract" .-> OTHER
    NL --> LLM --> INTENT --> COMP --> DB
```

## Prerequisites

- **[mise](https://mise.jdx.dev/)** — manages Python `3.14`, `uv`, `.venv` auto-activation, and project tasks. Run `mise trust && mise install` after cloning.
- **Optional (for natural-language `mise run ask`):**
  - **[LM Studio](https://lmstudio.ai/)** with the `lms` CLI enabled (default: `qwen/qwen2.5-3b`), **or**
  - **[Ollama](https://ollama.com/download)** (set `LLM_PROVIDER=ollama` and `LLM_MODEL=qwen2.5:3b` in `.env`), **or**
  - Any OpenAI-compatible `/v1/chat/completions` endpoint (see [`.env.example`](.env.example); set `OPENAI_API_KEY` when required).

## Quick Start (Zero LLM Required)

```sh
# 1. Install toolchain and sync dependencies
mise install
mise run sync

# 2. Validate semantic/coffee_orders.yaml with Apache Ossie's official validator
mise run validate

# 3. Run the deterministic sample query against data/orders.csv in DuckDB
mise run demo

# 4. Run from example intent JSON files
uv run ossie-to-sql run --intent-file examples/revenue_by_city.json
uv run ossie-to-sql run --intent-file examples/daily_orders.json
uv run ossie-to-sql run --intent-file examples/espresso_by_channel.json

# 5. Compile to another SQL dialect via SQLGlot (postgres, snowflake, bigquery, ...)
uv run ossie-to-sql compile --intent-file examples/daily_orders.json --dialect postgres

# 6. Run official validation and the full test suite
mise run verify
```

## Natural-Language Queries (Optional)

`mise.toml` defaults to LM Studio with `qwen/qwen2.5-3b`.

```sh
# 1. Start LM Studio and load qwen/qwen2.5-3b
mise run llm-setup

# 2. Verify toolchain and model server
mise run env-check

# 3. Ask a question interactively or inline
mise run run-sql
mise run ask "What is total revenue and average order value by city?"

# 4. Ask something the model does not declare (honest refusal, zero SQL)
mise run ask "What is our profit margin by city?"
```

To use Ollama or a hosted OpenAI-compatible endpoint, copy [`.env.example`](.env.example) to `.env` and set `LLM_PROVIDER`, `LLM_MODEL`, or `OPENAI_BASE_URL` / `OPENAI_API_KEY`.

### How a Query Flows

```mermaid
sequenceDiagram
    actor User
    participant CLI as ossie-to-sql (CLI)
    participant Model as Apache Ossie YAML
    participant LLM as Local / Hosted LLM
    participant Compiler as intent.py + compiler.py
    participant DB as DuckDB / PostgreSQL (read-only)

    User->>CLI: Natural-language question
    CLI->>Model: Load declared metrics, dimensions, and ai_context
    CLI->>LLM: System prompt (names + ai_context, no SQL/tables) + question
    LLM-->>CLI: JSON intent (or {"refuse": "..."})

    alt Model refuses (undeclared metric/entity)
        CLI-->>User: Honest refusal (zero SQL executed)
    else JSON intent returned
        CLI->>Compiler: validate_intent() + compile_query()
        opt Invalid name on turn 1
            Compiler-->>CLI: QueryRefused (lists allowed names)
            CLI->>LLM: CORRECTION: retry with allowed names (1 retry)
            LLM-->>CLI: Corrected JSON intent
            CLI->>Compiler: validate_intent() + compile_query()
        end
        Compiler-->>CLI: Read-only SQL + LIMIT
        CLI->>DB: assert_read_only() + execute
        DB-->>CLI: Result rows
        CLI-->>User: Compiled SQL + formatted table
    end
```

### Sample Semantic Queries to Try

Run `mise run ask` (or `mise run ask "<question>"`) to see Apache Ossie's `ai_context` disambiguate business jargon, filter values, and default rules:

| What It Exercises | Prompt to Try | Model Definition |
|---|---|---|
| **Grouping & ordering** | `What is total revenue and average order value by city, highest revenue first?` | [`city`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L39-L48), [`total_revenue` / `average_order_value`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L82-L95) |
| **Jargon → `ai_context.synonyms`** | `What is our AOV by platform?` | [`platform`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L54-L56), [`AOV`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L94-L95) |
| **Filter value → `ai_context.examples`** | `Show mobile units sold by market.` | [`examples`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L54-L56), [`units sold`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L106-L107) |
| **Ambiguity rule → `ai_context.instructions`** | `How much did we give in discounts by city?` *(defaults to `total_discount_cents`)* | [`instructions`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L16-L23), [`total_discount_cents`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L115-L121) |
| **Channel breakdown** | `Show order count, total items, and average discount cents by channel.` | [`channel`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L49-L56), [`average_discount_cents`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L108-L114) |
| **Category + largest order** | `Which product category has the largest single order and highest total revenue?` | [`category`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L57-L64), [`largest_order`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L96-L100) |
| **Time bucketing (`is_time`)** | `Show daily order count and gross sales.` | [`ordered_at` (`is_time`)](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L65-L73) |
| **Multi-dimension split** | `Break down total sales by city and product type.` | [`city`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L39-L48), [`category`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L57-L64) |
| **Honest refusal (hallucinated-math trap)** | `What is our profit margin by city?` | [`ai_context.instructions`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L16-L23) |
| **Honest refusal (missing entity)** | `Which customers placed the most orders or requested refunds?` | [`dataset.description`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L30-L32), [`instructions`](https://github.com/kameshsampath/ossie-to-sql/blob/main/semantic/coffee_orders.yaml#L16-L23) |

## Running Against PostgreSQL (Optional)

The same compiled SQL runs against PostgreSQL via `PostgresRunner` (`SET TRANSACTION READ ONLY` and `statement_timeout`). Use the included [`docker-compose.yml`](docker-compose.yml) to start PostgreSQL 17 preloaded with `data/orders.csv`:

```sh
# 1. Start PostgreSQL with data/orders.csv preloaded
docker compose up -d

# 2. Run any command against PostgreSQL via OSSIE_PG_DSN or --pg-dsn
export OSSIE_PG_DSN="postgresql://ossie:ossie@localhost:5432/coffee_shop"
uv run --extra postgres ossie-to-sql run --intent-file examples/revenue_by_city.json
uv run --extra postgres ossie-to-sql ask "What is our AOV by platform?"
```

Leave `OSSIE_PG_DSN` unset to use the default local DuckDB runner.

## Scope and Honest Limits

This demo intentionally handles **one dataset, no joins (`relationships`), and single-column aggregates** (`COUNT`, `AVG`, `SUM`, `MAX`, `MIN`). It uses Apache Ossie's official Python SDK (`apache-ossie`) for loading and validation, paired with a minimal read-only SQL compiler.

> [!IMPORTANT]
> **Apache Ossie version:** Pinned to **Apache Ossie `0.3.0.dev0`** via unmodified upstream schema and validator files in [`vendor/ossie/`](vendor/ossie/README.md). To upgrade:
> 1. Re-fetch the vendored files following [`vendor/ossie/README.md`](vendor/ossie/README.md#re-pinning-to-a-newer-apache-ossie-revision).
> 2. Update `version:` in [`semantic/coffee_orders.yaml`](semantic/coffee_orders.yaml).
> 3. Run `mise run verify`.

## References

- **Apache Ossie** — [GitHub](https://github.com/apache/ossie)
- **DuckDB** — [Website](https://duckdb.org/) · [GitHub](https://github.com/duckdb/duckdb)
- **PostgreSQL** — [Website](https://www.postgresql.org/) · [psycopg](https://www.psycopg.org/psycopg3/)
- **SQLGlot** — [Website](https://sqlglot.com/) · [GitHub](https://github.com/tobymao/sqlglot)
- **Pydantic** — [Docs](https://docs.pydantic.dev/) · [GitHub](https://github.com/pydantic/pydantic)
- **Click** — [Docs](https://click.palletsprojects.com/) · [GitHub](https://github.com/pallets/click)
- **LM Studio** — [Website](https://lmstudio.ai/) · **Ollama** — [Website](https://ollama.com/)
- **mise** — [Website](https://mise.jdx.dev/) · **uv** — [Docs](https://docs.astral.sh/uv/)

## License and Attribution

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) and [CITATION.cff](CITATION.cff) for attribution details.
