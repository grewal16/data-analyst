"""Build shared daily summary tables agg_<table>_daily for event/snapshot tables, so agents don't each scan the
raw fact table. Skips tables whose aggregate already exists (ingest drops agg_* when data changes).
Grain: day x low-cardinality dimensions (<= 50 values, no PII). Columns: row_count + SUM of additive/snapshot measures.
Usage: python scripts/daily_agg.py [--force]
"""
import json
import math
import sys
from datetime import datetime

import dataset
import db

MAX_CARDINALITY = 50
MAX_GROUPS = 3_000_000


def quote(c):
    return '"' + c.replace('"', '""') + '"'


def plan(table, info):
    cols = info["columns"]
    dates = [c for c in cols if c["role"] == "date" and not c.get("pii")]
    if info["shape"] not in ("event", "snapshot") or not dates:
        return None
    date = max(dates, key=lambda c: c["distinct_approx"] or 0)["name"]
    dims = sorted((c for c in cols if c["role"] in ("dimension", "id") and not c.get("pii")
                   and 1 < (c["distinct_approx"] or 0) <= MAX_CARDINALITY and c["name"].lower() != "filename"),
                  key=lambda c: c["distinct_approx"])
    d = next(c for c in cols if c["name"] == date)
    try:                                             # number of calendar days, not distinct timestamps
        days = (datetime.fromisoformat(str(d["max"])[:10]) - datetime.fromisoformat(str(d["min"])[:10])).days + 1
    except (TypeError, ValueError):
        days = d["distinct_approx"] or 1
    while dims and days * math.prod(c["distinct_approx"] for c in dims) > MAX_GROUPS:
        dims.pop()                                   # drop the highest-cardinality dimension
    measures = [c["name"] for c in cols if c["role"] == "measure" and c.get("measure_type") in ("additive", "snapshot")]
    return date, [c["name"] for c in dims], measures


def main():
    p = dataset.paths()
    catalog = json.loads(p.catalog.read_text(encoding="utf-8"))
    if catalog.get("data_version") != dataset.data_version(p):
        sys.exit("catalog is out of date: run scripts/profile.py first")
    con = db.connect(write=True)
    existing = {t for (t,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    lines = ["", "## Shared daily aggregates (use these before scanning raw tables)"]
    for table, info in catalog["tables"].items():
        spec = plan(table, info)
        if not spec:
            continue
        date, dims, measures = spec
        name = f"agg_{table}_daily"
        if name not in existing or "--force" in sys.argv:
            select = ", ".join([f"CAST({quote(date)} AS DATE) AS day"] + [quote(d) for d in dims] + ["COUNT(*) AS row_count"]
                               + [f"SUM({quote(m)}) AS {quote(m + '_sum')}" for m in measures])
            con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT {select} FROM {table} GROUP BY ALL")
        rows = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"{name:<36} {rows:>10,} rows  (day x {', '.join(dims) or '-'})")
        lines.append(f"- {name}: day ({date}) x {', '.join(dims) or '-'}; row_count"
                     + "".join(f", {m}_sum" for m in measures))
    con.close()
    summary = p.summary.read_text(encoding="utf-8").split("\n## Shared daily aggregates")[0].rstrip("\n")
    p.summary.write_text(summary + "\n" + "\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
