# tests

pytest for the Python code (collector, loaders, scheduler, publication). dbt tests live in `dbt/`.

CI (`.github/workflows/ci.yml`) runs this suite on every push; it needs no key and no network.

28 tests (`uv run pytest`, about 20 s; `make test` lints first):

| File | Tests | Covers |
|---|---|---|
| `test_skeleton.py` | 7 | every component imports; settings defaults; stack versions |
| `test_collector.py` | 4 | snapshot saved byte for byte and named by `last_updated`; same snapshot twice is `unchanged`; a fetch error is logged, not raised; an index without the polled feeds waits instead of crashing |
| `test_loaders.py` | 4 | zip → all-text Parquet keeps every CSV and text IDs; a month lands once with its zip and manifest; the weather archive never asks beyond today; weather saved byte for byte |
| `test_pipeline.py` | 10 | the whole chain on synthetic snapshots (raw files → `dbt build` → publication): out-of-scope station off the board; station removed from the feed leaves the board; station missing from the newest feed is `UNKNOWN`; first snapshot already empty → start unknown; change timed with `last_reported`; stale station is `UNKNOWN`, not empty; the publication carries its limits and table list; lost trips use the baseline; no baseline → estimate unavailable; the LT dbt unit tests pass |
| `test_status.py` | 3 | `make status` exits 0 only when a publication exists and its data is fresh |
Turn the acceptance checks in [PRODUCT.md §12](../docs/PRODUCT.md#12-acceptance-checks-and-delivery-order) into tests first: they are the definition of done.
