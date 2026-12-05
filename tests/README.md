# tests

pytest for the Python code (collector, loaders, scheduler, publication). dbt tests live in `dbt/`.

`test_pipeline.py` runs the whole chain on synthetic snapshots (raw files → `dbt build` → publication) and checks the live-board acceptance rules.
Turn the acceptance checks in [PRODUCT.md §12](../docs/PRODUCT.md#12-acceptance-checks-and-delivery-order) into tests first: they are the definition of done.
