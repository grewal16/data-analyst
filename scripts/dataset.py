"""Active dataset: paths and config. Each dataset lives in datasets/<name>/."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
DATASETS = ROOT / "datasets"
ACTIVE = DATASETS / "ACTIVE"

DEFAULT_CONFIG = {
    "status": "draft",        # draft -> confirmed (by the user)
    "description": "",
    "timezone": None,         # timezone of stored timestamps, e.g. "Europe/London"
    "csv": {},                # read_csv options: delim, header, skip, encoding, quote, escape, decimal_separator
    "file_groups": {},        # table -> filename glob, e.g. {"transactions": "txn_*.txt"}
    "fixed_width": {},        # table -> [[column, start (1-based), length, type], ...]
    "id_columns": [],         # always loaded as text (keeps leading zeros)
    "date_columns": {},       # column -> strptime format, e.g. "%d/%m/%Y"
    "numeric_text": [],       # text columns converted to numbers ("1,234.50", "£500")
    "measures": {},           # column -> additive | snapshot | non_additive
    "units": {},              # measure -> unit column (e.g. "currency") or fixed unit (e.g. "GBP")
    "tables": {},             # table -> {"shape": "event" | "snapshot" | "dimension"}
    "pii": [],                # columns whose values are never shown
    "append_only": [],        # tables loaded incrementally when new files arrive
    "questions": [],          # open questions for the user (while draft)
}


def name():
    return ACTIVE.read_text(encoding="utf-8").strip()


def paths(ds=None):
    d = DATASETS / (ds or name())
    return SimpleNamespace(
        name=d.name, dir=d, raw=d / "raw", config=d / "config.json", db=d / "analyst.duckdb",
        state=d / "ingest_state.json", catalog=d / "catalog.json", summary=d / "catalog_summary.md",
        semantic=d / "semantic.md", examples=d / "examples.md", golden=d / "golden.json")


def config(p=None):
    p = p or paths()
    stored = json.loads(p.config.read_text(encoding="utf-8")) if p.config.exists() else {}
    return {**DEFAULT_CONFIG, **stored}


def lower_set(values):
    return {str(v).lower() for v in values}


def lower_map(mapping):
    return {str(k).lower(): v for k, v in mapping.items()}


def data_version(p=None):
    """Short hash of the loaded files' fingerprints; changes whenever ingest loads something new."""
    p = p or paths()
    return hashlib.sha1(p.state.read_bytes()).hexdigest()[:12] if p.state.exists() else None
