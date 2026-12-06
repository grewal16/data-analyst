"""Draft datasets/<active>/config.json by sampling the raw files.
It guesses ids, date formats, numbers stored as text, measure types, units, PII and table shapes,
and lists questions for the user. Review, answer, then set "status": "confirmed".
Usage: python scripts/draft_config.py [--force]   (--force overwrites a confirmed config)
"""
import json
import re
import sys

import duckdb

import dataset
import ingest
import pii
import roles

SAMPLE_ROWS = 20000
NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")
NUMERIC_TEXT = re.compile(r"^[£$€₹]?\s?-?[\d,]+(\.\d+)?$")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")
DMY = re.compile(r"^(\d{1,2})([/.-])(\d{1,2})\2(\d{2}|\d{4})(?:[ T](\d{1,2}:\d{2})(:\d{2})?)?$")
MON = re.compile(r"^\d{1,2}-[A-Za-z]{3}-(\d{2}|\d{4})$")
YMD8 = re.compile(r"^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")


def date_format(column, values):
    """strptime format for non-ISO dates, 'ASK_USER: a | b' if day/month order is ambiguous, else None."""
    if not values or all(ISO.match(v) for v in values):
        return None
    matches = [DMY.match(v) for v in values]
    if all(matches):
        m0 = matches[0]
        sep, year = m0.group(2), "%Y" if len(m0.group(4)) == 4 else "%y"
        clock = (" %H:%M:%S" if m0.group(6) else " %H:%M") if m0.group(5) else ""
        pairs = [(int(m.group(1)), int(m.group(3))) for m in matches]
        dmy_ok = all(1 <= a <= 31 and 1 <= b <= 12 for a, b in pairs)
        mdy_ok = all(1 <= a <= 12 and 1 <= b <= 31 for a, b in pairs)
        dmy, mdy = f"%d{sep}%m{sep}{year}{clock}", f"%m{sep}%d{sep}{year}{clock}"
        if dmy_ok and mdy_ok:
            return f"ASK_USER: {dmy} | {mdy}"
        return dmy if dmy_ok else mdy if mdy_ok else None   # neither: codes like 72-39-49, not dates
    if all(MON.match(v) for v in values):
        return "%d-%b-%Y" if len(values[0].rsplit("-", 1)[1]) == 4 else "%d-%b-%y"
    if roles.has(column, roles.DATE_TOKENS) and all(YMD8.match(v) for v in values):
        return "%Y%m%d"
    return None


def draft_table(table, sample):
    """sample: {column: [non-empty string values]} -> partial config for one table."""
    out = {"id_columns": [], "date_columns": {}, "numeric_text": [], "measures": {}, "units": {},
           "pii": [], "questions": []}
    has_time = False
    for col, values in sample.items():
        distinct = len(set(values))
        if pii.is_pii(col, values[:2000]):
            out["pii"].append(col)
        fmt = date_format(col, values)
        if fmt:
            out["date_columns"][col] = fmt
            has_time = has_time or "%H" in fmt
            if fmt.startswith("ASK_USER"):
                out["questions"].append(f"{table}.{col}: day/month order is ambiguous — choose {fmt[10:]}")
            continue
        if values and all(ISO.match(v) for v in values):
            has_time = has_time or any(len(v) > 10 for v in values[:100])
            continue
        all_digits = values and all(v.isdigit() for v in values)
        if all_digits and all(YMD8.match(v) for v in values):
            out["questions"].append(f"{table}.{col}: values look like dates (YYYYMMDD) — treat as date '%Y%m%d'?")
        if roles.is_id_name(col) or (all_digits and any(len(v) > 1 and v.startswith("0") for v in values)):
            out["id_columns"].append(col)
            continue
        numeric = values and all(NUMERIC.match(v) for v in values)
        as_text = not numeric and values and \
            sum(bool(NUMERIC_TEXT.match(v)) for v in values) >= 0.98 * len(values) and \
            any(("," in v or v[:1] in "£$€₹") for v in values)
        if as_text or (numeric and roles.has(col, roles.MONEY_TOKENS)):
            out["numeric_text"].append(col)   # money: read as text, convert after load (later files may have "1,234.50")
        if (numeric or as_text) and not roles.is_code_name(col) and distinct > 20:
            out["measures"][col] = roles.measure_type(col)
    units = [c for c in sample if roles.UNIT_NAME.match(c)]
    for m in out["measures"]:
        if units and roles.has(m, roles.MONEY_TOKENS):
            out["units"][m] = units[0]
    dated = bool(out["date_columns"]) or any(values and all(ISO.match(v) for v in values)
                                             for values in sample.values())
    snapshot = any(t == "snapshot" for t in out["measures"].values())
    out["shape"] = "snapshot" if dated and snapshot else "event" if dated and has_time else \
        "event" if dated and out["measures"] else "dimension"
    if snapshot:
        out["questions"].append(f"{table}: confirm snapshot measures (never summed over time): "
                                f"{[m for m, t in out['measures'].items() if t == 'snapshot']}")
    if any(roles.has(m, roles.MONEY_TOKENS) for m in out["measures"]) and not units:
        out["questions"].append(f"{table}: money columns found but no currency column — single currency? which?")
    return out, has_time


def sample_table(con, files, cfg):
    encoding = ingest.file_encoding(files[0], cfg)
    extra = {"encoding": encoding} if encoding else {}
    res = con.execute(f"SELECT * FROM read_csv({ingest.file_list(files[:1])}, all_varchar=true"
                      f"{ingest.csv_options(cfg, extra)}) LIMIT {SAMPLE_ROWS}")
    names = [d[0] for d in res.description]
    rows = res.fetchall()
    return {c: [r[i].strip() for r in rows if r[i] and r[i].strip()] for i, c in enumerate(names)}, extra


def main():
    p = dataset.paths()
    cfg = dataset.config(p)
    if cfg["status"] == "confirmed" and "--force" not in sys.argv:
        sys.exit(f"{p.config} is confirmed. Use --force to redraft.")
    con = duckdb.connect()
    draft = {**cfg, "id_columns": [], "date_columns": {}, "numeric_text": [], "measures": {}, "units": {},
             "pii": [], "tables": {}, "questions": [], "status": "draft"}
    any_time = False
    for table, files in ingest.group_files(p.raw, cfg).items():
        if table in cfg["fixed_width"] or files[0].suffix.lower() in ingest.OTHER:
            draft["tables"][table] = {"shape": "unknown"}
            continue
        sample, _ = sample_table(con, files, cfg)
        if len(sample) == 1 and any(len(v) > 40 for v in next(iter(sample.values()))[:50]):
            draft["questions"].append(f"{table}: looks like a fixed-width file — provide column positions "
                                      f"in fixed_width (column, start, length, type)")
        part, has_time = draft_table(table, sample)
        any_time = any_time or has_time
        for key in ("id_columns", "numeric_text", "pii", "questions"):
            draft[key] += [v for v in part[key] if v not in draft[key]]
        for key in ("date_columns", "measures", "units"):
            draft[key].update(part[key])
        draft["tables"][table] = {"shape": part["shape"]}
        if len(files) > 1:
            draft["questions"].append(f"{table}: {len(files)} files combined into one table — correct?")
    if any_time and not draft.get("timezone"):
        draft["questions"].append("Which timezone are the timestamps stored in (e.g. Europe/London)?")
    if draft["pii"]:
        draft["questions"].append(f"PII detected (values will be masked): {draft['pii']} — complete/correct?")
    draft["questions"].append("Is this data approved for analysis with Claude under your organisation's data policy?")
    p.config.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"draft written: {p.config}\n\nQuestions for the user:")
    for q in draft["questions"]:
        print(f"- {q}")


if __name__ == "__main__":
    main()
