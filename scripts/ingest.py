"""Load the active dataset's raw files into DuckDB, driven by datasets/<name>/config.json.

Handles: file groups (many files -> one table), ids kept as text (leading zeros), custom date formats,
numbers stored as text, encoding fallback, malformed rows (skipped and counted), fixed-width files,
incremental append for append-only tables, and change detection (unchanged files are skipped).
Usage: python scripts/ingest.py
"""
import codecs
import json
import re
import sys
import time
from collections import defaultdict
from fnmatch import fnmatch

import dataset
import db

TEXT = {".csv", ".txt", ".tsv", ".psv", ".dat"}
OTHER = {".parquet": "read_parquet", ".json": "read_json"}
CSV_KEYS = ("delim", "header", "skip", "encoding", "quote", "escape", "decimal_separator", "null_padding")
SUFFIX = re.compile(r"([_\-. ]?(19|20)\d{2}([_\-.]?\d{2}){0,2}|[_\-. ]?part[_\-]?\d+|[_\-. ]\d+)$", re.I)


# ---------- naming and grouping ----------
def table_name(text):
    name = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return name if name and not name[0].isdigit() else f"t_{name}"


def group_files(raw, cfg):
    """{table: [files]}. Explicit file_groups first, else strip date/part suffixes (txn_2025_01 -> txn)."""
    groups = defaultdict(list)
    for f in sorted(raw.iterdir()):
        if f.name.startswith(".") or f.suffix.lower() not in TEXT | OTHER.keys():
            continue
        table = next((t for t, pattern in cfg["file_groups"].items() if fnmatch(f.name, pattern)), None)
        groups[table or table_name(SUFFIX.sub("", f.stem) or f.stem)].append(f)
    return dict(groups)


def fingerprint(f):
    s = f.stat()
    return f"{s.st_size}-{s.st_mtime_ns}"


# ---------- SQL building ----------
def literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def file_list(files):
    return "[" + ", ".join(literal(str(f)) for f in files) + "]"


def csv_options(cfg, extra=None):
    opts = {k: v for k, v in cfg["csv"].items() if k in CSV_KEYS and v is not None}
    opts.update(extra or {})
    return "".join(f", {k}={literal(v)}" for k, v in opts.items())


def quote(column):
    return '"' + column.replace('"', '""') + '"'


# ---------- loading ----------
def encoding_of(f):
    """None for valid UTF-8, else 'latin-1' (fallback that never fails to decode)."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            try:
                decoder.decode(chunk)
            except UnicodeDecodeError:
                return "latin-1"
    return None


def file_encoding(f, cfg):
    return cfg["csv"].get("encoding") or encoding_of(f)


def sniff_columns(con, files, cfg, encoding=None):
    """Column names of the first file."""
    extra = {"encoding": encoding} if encoding else {}
    sql = f"DESCRIBE SELECT * FROM read_csv({file_list(files[:1])}, all_varchar=true{csv_options(cfg, extra)})"
    return [r[0] for r in con.execute(sql).fetchall()]


def forced_text(columns, cfg):
    """Columns read as VARCHAR first: ids (leading zeros) and anything converted after load."""
    wanted = dataset.lower_set(cfg["id_columns"]) | dataset.lower_set(cfg["date_columns"]) | \
        dataset.lower_set(cfg["numeric_text"])
    return [c for c in columns if c.lower() in wanted]


def rejects(con):
    """Distinct rejected lines so far (reject_errors has one row per error, not per line)."""
    try:
        return con.execute("SELECT COUNT(*) FROM (SELECT DISTINCT scan_id, file_id, line FROM reject_errors)").fetchone()[0]
    except Exception:
        return 0


def sniffed_dialect(con, f, cfg, encoding):
    """Dialect DuckDB detects on the first file, pinned so the tolerant pass does not re-sniff broken files."""
    try:
        extra = {"encoding": encoding} if encoding else {}
        row = con.execute(f"SELECT Delimiter, Quote, Escape, HasHeader, NewLineDelimiter FROM "
                          f"sniff_csv({literal(str(f))}{csv_options(cfg, extra)})").fetchone()
    except Exception:
        return {}
    pinned = {"delim": row[0], "quote": row[1], "escape": row[2], "header": row[3], "new_line": row[4]}
    return {k: v for k, v in pinned.items() if k not in cfg["csv"] and v not in (None, "")}


def read_text(con, target, files, cfg, encoding, multi):
    """Read files sharing an encoding into target.
    1) one fast multi-file read; 2) same with full-file type detection;
    3) tolerant: file by file with the pinned dialect, skipping and counting malformed lines
       (DuckDB cannot store rejects while combining files with union_by_name)."""
    columns = sniff_columns(con, files, cfg, encoding)
    base = {"encoding": encoding} if encoding else {}
    if multi:
        base["filename"] = True
    text_cols = forced_text(columns, cfg)
    types = (", types={" + ", ".join(f"{literal(c)}: 'VARCHAR'" for c in text_cols) + "}") if text_cols else ""

    def source(fs, opts):
        return f"read_csv({file_list(fs)}{csv_options(cfg, opts)}{types})"

    strict = {**base, "union_by_name": True} if multi else base
    errors = []
    for opts in (strict, {**strict, "sample_size": -1}):
        try:
            con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT * FROM {source(files, opts)}")
            return columns, []
        except Exception as e:
            errors.append(e)

    before = rejects(con)
    tolerant = {**base, **sniffed_dialect(con, files[0], cfg, encoding),
                "sample_size": -1, "store_rejects": True, "strict_mode": False}
    try:
        for i, f in enumerate(files):
            verb = f"CREATE OR REPLACE TABLE {target} AS" if i == 0 else f"INSERT INTO {target} BY NAME"
            con.execute(f"{verb} SELECT * FROM {source([f], tolerant)}")
    except Exception as e:
        raise RuntimeError(f"could not read {target}: {e}\nfirst error was: {errors[0]}") from e
    skipped = rejects(con) - before
    return columns, [f"{skipped:,} malformed lines skipped (e.g. header/trailer lines); first error: "
                     f"{str(errors[0]).splitlines()[0][:150]}"] if skipped else []


def load_text(con, target, files, cfg):
    """Files are grouped by encoding (UTF-8 vs latin-1) and combined into one table."""
    by_encoding = defaultdict(list)
    for f in files:
        by_encoding[file_encoding(f, cfg)].append(f)
    warnings, columns = [], []
    for i, (encoding, group) in enumerate(by_encoding.items()):
        dest = target if i == 0 else "_enc_stage"
        cols, w = read_text(con, dest, group, cfg, encoding, multi=len(files) > 1)
        columns += [c for c in cols if c not in columns]
        warnings += w
        if encoding and not cfg["csv"].get("encoding"):
            warnings.append(f"{len(group)} file(s) not UTF-8, read as {encoding}: {', '.join(f.name for f in group[:3])}")
        if i:
            con.execute(f"INSERT INTO {target} BY NAME SELECT * FROM _enc_stage")
            con.execute("DROP TABLE _enc_stage")
    return warnings + convert(con, target, columns, cfg)


def load_fixed(con, target, files, spec, cfg):
    cols = ", ".join(f"TRY_CAST(trim(substr(line, {start}, {length})) AS {typ}) AS {quote(name)}"
                     for name, start, length, typ in spec)
    skip = int(cfg["csv"].get("skip", 0))
    con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT {cols} FROM read_csv({file_list(files)}, "
                f"delim='\x01', header=false, quote='', escape='', auto_detect=false, skip={skip}, "
                f"columns={{'line': 'VARCHAR'}})")
    return convert(con, target, [s[0] for s in spec], cfg)


def null_count(con, table, column):
    return con.execute(f"SELECT COUNT(*) FROM {table} WHERE {quote(column)} IS NULL").fetchone()[0]


def convert(con, table, columns, cfg):
    """Apply configured date formats and numeric-text cleaning. Reports values that failed to convert."""
    warnings, by_lower = [], {c.lower(): c for c in columns}
    jobs = []
    for col, fmt in dataset.lower_map(cfg["date_columns"]).items():
        if col in by_lower and not str(fmt).startswith("ASK_USER"):
            target = "TIMESTAMP" if "%H" in fmt else "DATE"
            jobs.append((by_lower[col], target,
                         f"try_strptime(CAST({quote(by_lower[col])} AS VARCHAR), {literal(fmt)})::{target}"))
    for col in dataset.lower_set(cfg["numeric_text"]):
        if col in by_lower:
            c = quote(by_lower[col])
            jobs.append((by_lower[col], "DOUBLE",
                         f"TRY_CAST(NULLIF(regexp_replace(CAST({c} AS VARCHAR), '[^0-9.\\-]', '', 'g'), '') AS DOUBLE)"))
    for column, target, expr in jobs:
        before = null_count(con, table, column)
        con.execute(f"ALTER TABLE {table} ALTER {quote(column)} TYPE {target} USING {expr}")
        failed = null_count(con, table, column) - before
        if failed:
            warnings.append(f"{column}: {failed:,} values could not be converted to {target} (now NULL)")
    return warnings


def load(con, target, table, files, cfg):
    if table in cfg["fixed_width"]:
        return load_fixed(con, target, files, cfg["fixed_width"][table], cfg)
    ext = files[0].suffix.lower()
    if ext in OTHER:
        con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT * FROM {OTHER[ext]}({file_list(files)})")
        return []
    return load_text(con, target, files, cfg)


# ---------- orchestration ----------
def main():
    p = dataset.paths()
    cfg = dataset.config(p)
    old = json.loads(p.state.read_text(encoding="utf-8")) if p.state.exists() else {}
    state, changed = {}, False
    con = db.connect(write=True)
    existing = {t for (t,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}

    for table, files in group_files(p.raw, cfg).items():
        current = {f.name: fingerprint(f) for f in files}
        previous = old.get(table, {}).get("files", {})
        if previous == current and table in existing:
            state[table] = old[table]
            print(f"skip     {table:<24} (unchanged)")
            continue
        start = time.time()
        warnings = []
        if len({f.suffix.lower() for f in files}) > 1:
            warnings.append("files with different extensions were combined; check file_groups in config")
        new_files = [f for f in files if f.name not in previous]
        if (table in cfg["append_only"] and table in existing and previous and new_files
                and all(current.get(k) == v for k, v in previous.items())):
            warnings += load(con, "_stage", table, new_files, cfg)
            con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM _stage")
            con.execute("DROP TABLE _stage")
            action = "appended"
        else:
            warnings += load(con, table, table, files, cfg)
            action = "loaded"
        rows = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        state[table] = {"files": current, "warnings": warnings}
        print(f"{action:<8} {table:<24} {rows:>12,} rows  {len(files)} file(s)  ({time.time() - start:.1f}s)")
        for w in warnings:
            print(f"         WARNING: {w}")
        changed = True

    for table in set(old) - set(state):
        con.execute(f"DROP TABLE IF EXISTS {table}")
        print(f"dropped  {table:<24} (files removed)")
        changed = True

    if changed:
        for (t,) in con.execute("""SELECT table_name FROM information_schema.tables
                                   WHERE starts_with(table_name, 'agg_')""").fetchall():
            con.execute(f"DROP TABLE {t}")
        print("data changed -> agg_* tables cleared; next: scripts/profile.py")
    con.close()
    p.state.write_text(json.dumps(state, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
