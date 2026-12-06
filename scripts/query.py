"""Run SQL on the active dataset: read-only, max 100 rows, PII masked, every statement logged.
Usage: python scripts/query.py "<SQL>" [--write]   (--write only for agg_* tables)
"""
import json
import re
import sys
from datetime import datetime

import dataset
import db
import pii

MAX_ROWS = 100
WRITE_OK = re.compile(r"^\s*(create\s+(or\s+replace\s+)?table|drop\s+table(\s+if\s+exists)?)\s+agg_\w+", re.I)
STAR = re.compile(r"\bselect\s+\*", re.I)
LIMIT = re.compile(r"\blimit\s+\d+", re.I)


def top_level(sql):
    """SQL with all parenthesised parts (subqueries, CTE bodies) removed."""
    while re.search(r"\([^()]*\)", sql):
        sql = re.sub(r"\([^()]*\)", "", sql)
    return sql


def check(sql, write):
    """Return an error message if the statement is not allowed."""
    if write and not WRITE_OK.match(sql):
        return "--write only allows CREATE/DROP TABLE agg_<name>."
    outer = top_level(sql)
    if STAR.search(outer) and not LIMIT.search(outer):
        return "SELECT * needs a LIMIT. Select only the columns you need."
    return None


def log(sql, write):
    path = dataset.ROOT / "work" / dataset.name() / "query_log.sql"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(f"-- {datetime.now():%Y-%m-%d %H:%M:%S}{' [write]' if write else ''}\n{sql.strip()};\n\n")


def pii_columns():
    p = dataset.paths()
    cols = dataset.lower_set(dataset.config(p)["pii"])
    if p.catalog.exists():
        for table in json.loads(p.catalog.read_text(encoding="utf-8"))["tables"].values():
            cols |= {c["name"].lower() for c in table["columns"] if c.get("pii")}
    return cols


def render(cursor):
    names = [d[0] for d in cursor.description]
    rows = cursor.fetchmany(MAX_ROWS + 1)
    hidden = pii_columns()
    masked = [i for i, n in enumerate(names) if n.lower() in hidden or pii.NAME.match(n)]
    table = [names] + [["NULL" if v is None else str(pii.MASK if i in masked else pii.mask(v))
                        for i, v in enumerate(r)] for r in rows[:MAX_ROWS]]
    widths = [max(len(r[i]) for r in table) for i in range(len(names))]
    for k, r in enumerate(table):
        print(" | ".join(v.ljust(w) for v, w in zip(r, widths)))
        if k == 0:
            print("-+-".join("-" * w for w in widths))
    note = f"({min(len(rows), MAX_ROWS)} rows{', truncated at ' + str(MAX_ROWS) if len(rows) > MAX_ROWS else ''})"
    if masked:
        note += f"  PII masked: {', '.join(names[i] for i in masked)}"
    print(note)


def run(sql, write=False):
    error = check(sql, write)
    if error:
        sys.exit(f"REFUSED: {error}")
    log(sql, write)
    con = db.connect(write=write)
    try:
        cursor = con.execute(sql)
        if cursor.description:
            render(cursor)
        else:
            print("OK")
    except Exception as e:  # duckdb errors: short message, no traceback
        sys.exit(f"SQL ERROR: {e}")
    finally:
        con.close()


if __name__ == "__main__":
    args = sys.argv[1:]
    write = "--write" in args
    run(" ".join(a for a in args if a != "--write") or sys.stdin.read(), write)
