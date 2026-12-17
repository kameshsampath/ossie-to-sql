# Vendored Apache Ossie schema and validator

These two files are unmodified copies from [apache/ossie](https://github.com/apache/ossie),
pinned to spec version `0.3.0.dev0`. (The shared YAML loader `ossie._loading` is
provided by the installed `apache-ossie` Python package.)

| File | Upstream path | Purpose |
|---|---|---|
| `core-spec/ossie-schema.json` | `core-spec/ossie-schema.json` | JSON Schema (Draft 2020-12) for one semantic model |
| `validation/validate.py` | `validation/validate.py` | Official Apache Ossie validator (schema + semantic + `sqlglot` expression rules) |

Keeping upstream's directory layout under `vendor/ossie/` lets `validate.py` find
`core-spec/ossie-schema.json` automatically:

```sh
mise run validate
```

## Re-pinning to a newer Apache Ossie revision

```sh
BASE=https://raw.githubusercontent.com/apache/ossie/main
curl -fsSL "$BASE/core-spec/ossie-schema.json" -o vendor/ossie/core-spec/ossie-schema.json
curl -fsSL "$BASE/validation/validate.py"      -o vendor/ossie/validation/validate.py
```

Licence: Apache-2.0 (see <https://github.com/apache/ossie>).
