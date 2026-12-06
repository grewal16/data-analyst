"""Load a daily series for forecast.py / anomalies.py from SQL (read-only) or CSV.
The SQL/CSV must return columns: day, value [, segment]."""
import pandas as pd


def load(sql=None, csv=None):
    if csv:
        df = pd.read_csv(csv)
    else:
        import db
        con = db.connect()
        try:
            df = con.execute(sql).df()
        finally:
            con.close()
    df.columns = [c.lower() for c in df.columns]
    missing = {"day", "value"} - set(df.columns)
    if missing:
        raise SystemExit(f"input must have columns day, value [, segment]; missing {sorted(missing)}")
    df["day"] = pd.to_datetime(df["day"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    if "segment" not in df:
        df["segment"] = "all"
    return df[["day", "segment", "value"]]


def daily(values, gaps="zero"):
    """Series indexed by every calendar day; gaps filled with 0 (counts) or interpolated."""
    s = values.groupby("day")["value"].sum().asfreq("D")
    return s.fillna(0) if gaps == "zero" else s.interpolate(limit_direction="both")
