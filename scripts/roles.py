"""Column-name heuristics shared by draft_config.py and profile.py."""
import re

ID_TOKENS = {"id", "no", "num", "nbr", "number", "key", "uuid", "guid", "ref"}
CODE_TOKENS = {"code", "type", "flag", "status", "cat", "category", "class", "level", "tier", "grade", "year",
               "month", "quarter", "week", "branch", "region", "zone", "segment", "band"}
SNAPSHOT_TOKENS = {"balance", "bal", "outstanding", "exposure", "position", "holding", "holdings", "inventory",
                   "stock", "headcount", "limit", "aum", "nav"}
NON_ADDITIVE_TOKENS = {"rate", "ratio", "pct", "percent", "percentage", "share", "score", "avg", "average", "mean",
                       "median", "price", "age", "index", "yield"}
MONEY_TOKENS = {"amount", "amt", "value", "balance", "bal", "price", "cost", "revenue", "fee", "pnl", "exposure",
                "limit", "salary", "income"}
DATE_TOKENS = {"date", "dt", "day", "time", "timestamp", "ts"}
UNIT_NAME = re.compile(r"^(currency|ccy|currency_code|cur|unit|uom|unit_of_measure)$", re.I)

SYNONYMS = {"customer": "cust", "client": "cust", "account": "acct", "acc": "acct", "transaction": "txn",
            "trans": "txn", "number": "no", "num": "no", "nbr": "no", "identifier": "id", "employee": "emp",
            "application": "app", "platform": "plat", "product": "prod", "branch": "br"}


def split(name):
    """snake_case, kebab-case and CamelCase -> lowercase tokens."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]


def tokens(name):
    return set(split(name))


def has(name, vocabulary):
    return bool(tokens(name) & vocabulary)


def measure_type(name):
    if has(name, SNAPSHOT_TOKENS):
        return "snapshot"
    if has(name, NON_ADDITIVE_TOKENS):
        return "non_additive"
    return "additive"


def join_key(name):
    """Normalised entity name: cust_id, customer_id, CUST_NO -> 'cust'."""
    parts = [SYNONYMS.get(t, t) for t in split(name)]
    while parts and parts[-1] in ("id", "no", "key", "code", "ref"):
        parts.pop()
    return "_".join(parts)


def is_id_name(name):
    parts = split(name)
    return bool(parts) and (parts[-1] in ID_TOKENS or parts[0] == "id")


def is_code_name(name):
    parts = split(name)
    return bool(parts) and parts[-1] in CODE_TOKENS
