# Submission

[中文交付说明](SUBMISSION.zh-CN.md)

## Run

Requires Python 3.10+ (verified with 3.12) and `uv`.

```bash
uv venv --python 3.12
uv pip install -e '.[dev]'

export KEEPSTACK_AI_ENABLED=false
export KEEPSTACK_OCR_ENABLED=false

uv run --no-sync python -m keepstack seed
uv run --no-sync python -m keepstack
```

Open http://localhost:8000 and sign in with `admin` / `admin`. The seed command creates 24 assets and 3 collections. Use the filter panel above the asset grid to select a collection, enter comma-separated include/exclude tags, change creation-time ordering, page through results, and export CSV.

## Verification

```bash
uv run --no-sync python -m pytest -q
```

Result: **25 passed, 2 skipped**. The skipped tests cover optional local vision and OCR runtimes. Existing FastAPI lifecycle and test-client deprecation warnings remain non-blocking.

The tests generate isolated temporary catalog data; no checked-in database or uploaded files are required. Added coverage includes:

- Combined keyword, collection, media type, include-all and exclude-any filters, exact tag matching, duplicate tags, and include/exclude conflicts.
- Multiple pages with identical creation timestamps in both directions.
- List/export ordering consistency, authentication, invalid pagination, empty CSV output, Chinese text, commas, quotes, and newlines.
- Search and export results after title, description, and tag edits.

A real headless Edge browser check also passed: login, loading 3 collections, filtering seeded assets with `include_tag=civic&exclude_tag=poster` to 2 results, and exporting the same 2 rows.

## Implementation notes

- No new dependencies. SQLite/FTS5, FastAPI, and vanilla JavaScript are retained.
- List and CSV export share the same SQL query builder. Tags use normalized full-name matching and `EXISTS` subqueries, avoiding row multiplication from repeated tags.
- Only active assets are returned. Creation-time ordering has an asset-ID tie-breaker for deterministic pagination. The page size is 12; invalid API pagination parameters return HTTP 422.
- The client resets to page 1 on filter/sort changes and ignores stale responses when conditions change quickly. Loading, empty, request-failure, and CSV download-failure states are shown.
- CSV endpoint: `GET /api/assets/export`, using the same filters and `sort` as the list but without pagination. It requires the existing bearer-token authentication.
- CSV columns are `uuid,title,description,filename,media_type,tags,created_at`. Tags are alphabetically ordered and joined with `|`. Output is UTF-8 with BOM, uses standard CSV quoting and CRLF rows, and always includes the header.

## Trade-offs, limitations and unfinished items

- Used `EXISTS` / `NOT EXISTS` subqueries for tag filters to avoid duplicate rows and handle include/exclude conflicts correctly.
- Page size is 12 on the client; the API supports 1–100.
- CSV joins multiple tags with `|`; tag names containing `|` would be ambiguous.
- Facet counts are global active-asset counts, not current filtered counts.
- Semantic search is hidden; only keyword search is delivered.
- List/export consistency assumes data does not change between requests; no cross-request snapshot is implemented.
- Unfinished items: none.
