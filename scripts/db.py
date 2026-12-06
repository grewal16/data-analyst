"""DuckDB connection for the active dataset, with retry while another process holds the lock."""
import time

import duckdb

import dataset


def connect(write=False, path=None, retries=30):
    path = path or dataset.paths().db
    if not write and not path.exists():
        raise SystemExit(f"No database for dataset '{dataset.name()}' yet. Run scripts/ingest.py first.")
    path = str(path)
    for attempt in range(retries):
        try:
            return duckdb.connect(path, read_only=not write)
        except duckdb.Error as e:
            if "lock" not in str(e).lower() or attempt == retries - 1:
                raise
            time.sleep(1)
