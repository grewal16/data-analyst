"""Profile the active dataset -> catalog.json (full) + catalog_summary.md (compact, read first).
Roles: id / date / measure / dimension / text, with config overrides. PII columns are flagged and their
values are never stored. Joins are verified by value coverage, not just by column names.
Usage: python scripts/profile.py
"""
import json
from datetime import datetime

import dataset
import db
import pii
import roles

NUMERIC = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
           "UBIGINT", "FLOAT", "DOUBLE", "DECIMAL", "REAL")
MIN_JOIN_COVERAGE = 0.9


def classify(name, ctype, distinct, rows, cfg):
    n = name.lower()
    if n in dataset.lower_set(cfg["measures"]):
        return "measure"
    if n in dataset.lower_set(cfg["id_columns"]):
        return "id"
    if n in dataset.lower_set(cfg["date_columns"]) or ctype.startswith(("DATE", "TIMESTAMP")):
        return "date"
    if roles.is_id_name(name) or (rows > 1000 and distinct >= 0.95 * rows):
        return "id"
    if ctype.startswith(NUMERIC):
        return "dimension" if roles.is_code_name(name) or distinct <= 20 else "measure"
    return "dimension" if distinct <= 1000 else "text"


def text_sample(con, table, columns):
    if not columns:
        return {}
    rows = con.execute(f"SELECT {', '.join(quote(c) for c in columns)} FROM {table} LIMIT 2000").fetchall()
    return {c: [r[i] for r in rows] for i, c in enumerate(columns)}


def quote(column):
    return '"' + column.replace('"', '""') + '"'


def profile_table(con, table, cfg):
    stats = con.execute(f"""SELECT column_name, column_type, min, max, approx_unique, null_percentage, count
                            FROM (SUMMARIZE {table})""").fetchall()
    rows = stats[0][6] if stats else 0
    pii_cfg = dataset.lower_set(cfg["pii"])
    samples = text_sample(con, table, [s[0] for s in stats if s[1] == "VARCHAR"])
    measure_types = dataset.lower_map(cfg["measures"])
    units = dataset.lower_map(cfg["units"])
    columns = []
    for name, ctype, lo, hi, distinct, nulls, _ in stats:
        role = classify(name, ctype, distinct or 0, rows, cfg)
        col = {"name": name, "type": ctype, "role": role, "distinct_approx": distinct, "null_pct": nulls}
        if name.lower() in pii_cfg or pii.is_pii(name, samples.get(name, ())):
            col["pii"] = True
        else:
            col.update(min=lo, max=hi)
            if role == "dimension":
                q = f"SELECT {quote(name)} FROM {table} GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 5"
                col["top_values"] = [str(v) for (v,) in con.execute(q).fetchall()]
        if role == "measure":
            col["measure_type"] = measure_types.get(name.lower(), roles.measure_type(name))
            if name.lower() in units:
                col["unit"] = units[name.lower()]
        columns.append(col)
    shape = cfg["tables"].get(table, {}).get("shape") or \
        ("event" if any(c["role"] == "date" for c in columns) and rows > 10000 else "dimension")
    return {"rows": rows, "shape": shape, "columns": columns}


def find_joins(con, catalog):
    """Candidate pairs = id columns with the same normalised key (cust_id ~ customer_no).
    The one-side must be exactly unique (approx counts can be ~5% off), and >= 90% of the
    many-side values must exist on the one-side."""
    keys = [(t, c["name"], roles.join_key(c["name"])) for t, v in catalog.items() for c in v["columns"]
            if c["role"] == "id"]
    unique_cache = {}

    def unique(table, col):
        if (table, col) not in unique_cache:
            distinct, total = con.execute(f"SELECT COUNT(DISTINCT {quote(col)}), COUNT({quote(col)}) "
                                          f"FROM {table}").fetchone()
            unique_cache[table, col] = total > 0 and distinct >= 0.999 * total
        return unique_cache[table, col]

    joins = []
    for i, (t1, c1, k1) in enumerate(keys):
        for t2, c2, k2 in keys[i + 1:]:
            if t1 == t2 or not k1 or k1 != k2:
                continue
            u1, u2 = unique(t1, c1), unique(t2, c2)
            if not (u1 or u2):
                continue
            (mt, mc), (ot, oc) = ((t2, c2), (t1, c1)) if u1 else ((t1, c1), (t2, c2))
            coverage = con.execute(f"""
                SELECT COUNT(o.k)::DOUBLE / NULLIF(COUNT(*), 0) FROM
                  (SELECT DISTINCT CAST({quote(mc)} AS VARCHAR) AS k FROM {mt} WHERE {quote(mc)} IS NOT NULL) m
                LEFT JOIN (SELECT DISTINCT CAST({quote(oc)} AS VARCHAR) AS k FROM {ot}) o ON m.k = o.k
            """).fetchone()[0] or 0
            if coverage >= MIN_JOIN_COVERAGE:
                joins.append({"from": f"{mt}.{mc}", "to": f"{ot}.{oc}",
                              "type": "1:1" if u1 and u2 else "many:1", "coverage": round(coverage, 4)})
    return joins


def summary(p, catalog, joins, warnings):
    lines = [f"# Catalog summary — {p.name}",
             f"generated {datetime.now():%Y-%m-%d %H:%M} · data_version {dataset.data_version(p)} · full detail: catalog.json",
             ""]
    for t, v in catalog.items():
        by_role = {}
        for c in v["columns"]:
            label = c["name"] + (f" ({c['measure_type']}" + (f", unit={c['unit']}" if c.get("unit") else "") + ")"
                                 if c["role"] == "measure" else "") + (" [PII]" if c.get("pii") else "")
            by_role.setdefault(c["role"], []).append(label)
        lines.append(f"## {t} — {v['rows']:,} rows, {v['shape']}")
        lines += [f"- {role}: {', '.join(cols)}" for role, cols in by_role.items()]
        lines.append("")
    lines += ["## Joins (verified)"] + [f"- {j['from']} → {j['to']} ({j['type']}, {j['coverage']:.1%} match)"
                                        for j in joins]
    if warnings:
        lines += ["", "## Ingest warnings"] + [f"- {t}: {w}" for t, ws in warnings.items() for w in ws]
    return "\n".join(lines) + "\n"


def main():
    p = dataset.paths()
    cfg = dataset.config(p)
    con = db.connect()
    tables = [t for (t,) in con.execute("""SELECT table_name FROM information_schema.tables
                                           WHERE NOT starts_with(table_name, 'agg_') ORDER BY 1""").fetchall()]
    catalog = {t: profile_table(con, t, cfg) for t in tables}
    joins = find_joins(con, catalog)
    con.close()
    state = json.loads(p.state.read_text(encoding="utf-8")) if p.state.exists() else {}
    warnings = {t: s.get("warnings") for t, s in state.items() if s.get("warnings")}
    p.catalog.write_text(json.dumps({"dataset": p.name, "data_version": dataset.data_version(p),
                                     "config_status": cfg["status"], "timezone": cfg["timezone"],
                                     "tables": catalog, "joins": joins, "ingest_warnings": warnings},
                                    indent=2, default=str), encoding="utf-8")
    p.summary.write_text(summary(p, catalog, joins, warnings), encoding="utf-8")
    print(f"profiled {len(catalog)} tables, {len(joins)} verified joins -> {p.summary.name}, {p.catalog.name}")
    if cfg["status"] != "confirmed":
        print("WARNING: config.json is still a draft — answer its questions and set status to confirmed")


if __name__ == "__main__":
    main()
