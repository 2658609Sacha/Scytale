# Architecture

```
main.py  ──>  REGISTRY[source]  ──>  extractor.run()  ──>  transformer.run(records)
                                          │                        │
                                   <out>/extract/       <out>/transform/, <out>/report/
```

`main.py` creates one subcommand per entry in `REGISTRY` (`integrations/__init__.py`). With no subcommand it uses `github`. The `--output-dir`, `--format` and `--skip-extract` options are added to every source.

A registry entry is `Source(extractor class, transformer class, help text)`.

## BaseExtractor (`extract.py`)

### What it does for you

- `get(url, params)` is the only way to make a request. It returns 2xx and 404 responses. It retries network errors and 5xx responses after 2 and 4 seconds, and rate limits after the wait the server asks for, making at most three attempts. Anything else raises `requests.HTTPError`.
- `run()` calls `build_session()`, then `list_items()`, then `enrich()` for each item. It saves raw JSON along the way and returns the records.
- An item whose `enrich()` raises `requests.RequestException` is recorded in `failed_file` and skipped. No file is saved for it, so the next run tries again. An error in `list_items()` stops the run.

### Hooks you must implement

| Hook | Contract |
|---|---|
| `add_arguments(parser)` | Classmethod. Add this source's options. Don't reuse a shared option's name. |
| `from_args(args, out_dir)` | Classmethod. Build the extractor from options and environment variables. Not called with `--skip-extract`. |
| `scope` | Property. A filename-safe folder name that separates repos, projects and so on. |
| `build_session()` | Return an authenticated `requests.Session`. Raise `ValueError` naming any missing variable. |
| `paginate(url, params, items_key)` | Generator that yields items and requests a page only when it is needed. Use `self.get()`. Must always terminate. |
| `list_items()` | Return the list of items, stopping at the source's maximum. |
| `item_id(item)` | A unique, filename-safe id. |

### Optional hooks

| Hook | Default | Override when |
|---|---|---|
| `enrich(item)` | Returns the item | Each item needs extra requests |
| `rate_limit_wait(resp)` | For a 429 with `Retry-After`: that wait plus one second. Otherwise `None` | The API signals limits differently. Return `None` for anything that isn't a rate limit, such as a permission error |
| `progress_note()` | Empty | There is something useful to log every 25 items |

### Class settings

| Setting | Default | Meaning |
|---|---|---|
| `output_subdir` | `None` | Folder inside `--output-dir`. `None` means the source name. Only GitHub uses `""` (no subfolder) |
| `items_file`, `failed_file`, `items_dir` | `items.json`, `failed_items.json`, `items` | File and folder names in `extract/` |
| `id_key` | `id` | Name of the id field in `failed_file` |
| `item_noun` | `items` | Word used in log messages |
| `resume` | `True` | Reuse saved items. Set to `False` if items can change, or if there is no `enrich()` to save requests on |

## BaseTransformer (`transform.py`)

`run(records)` transforms each record, sorts the rows, and writes `transform.json` and the report. A record that raises `KeyError`, `TypeError`, `ValueError` or `AttributeError` is logged and skipped.

| Member | Required | Contract |
|---|---|---|
| `columns` | Yes | Report columns, in order |
| `transform_record(record)` | Yes | Return a dict with every column. Extra keys appear only in `transform.json`, so use them to explain results |
| `record_label(record)` | No | Identifies a record in log messages |
| `sort_key(row)` | No | Value to sort by. Default: keep the extracted order |
| `sort_reverse` | No | Default `True`, so dates are newest first |
| `summary(rows)` | No | Text added to the final log message |

## Output layout

`<out>` is `--output-dir` for GitHub, and `--output-dir/<source>` for every other source.

```
<out>/
├── extract/
│   ├── extract.json                  # all records; the input to the transform step
│   ├── <items_file>                  # the raw list
│   ├── <failed_file>                 # [{<id_key>, "error"}], [] if nothing failed
│   └── <items_dir>/<scope>/<id>.json # one record per item
├── transform/transform.json
└── report/report.csv                 # or report.parquet
```

## Mocks (`integrations/mock.py`)

- `make_response(status, body, headers)` builds a real `requests.Response`.
- `FakeSession(handler, first=[...])` replaces a session. `handler(path, params)` answers requests, `first` holds responses or exceptions to use up beforehand, and `calls` records every request.

Pass one as `session=` to an extractor, or return it from `build_session()` for a `--mock` mode.
