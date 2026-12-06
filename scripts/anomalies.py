"""Robust anomaly detection on daily series (one or many segments).

Usage:
  python scripts/anomalies.py --sql "SELECT CAST(ts AS DATE) AS day, platform AS segment, COUNT(*) AS value
      FROM t GROUP BY 1, 2" --out work/<dataset>/<task>/anom_<name> [--threshold 4] [--min-pct 10] [--top 15]

Baseline = median of the same weekday over the previous 8 weeks; spread = 1.4826 x MAD (floored at 1% of baseline).
Score = (actual - baseline) / spread. Days with |score| >= 3 (medium) / >= threshold (high) and a deviation of at
least min-pct % of baseline are flagged, merged into incidents (spike / dip / level_shift > 7 days), and recurring
calendar effects (month-end, same date each year) are labelled expected_seasonal.
Outputs: <out>_days.csv (flagged days), <out>_incidents.csv; prints the top incidents.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import series  # noqa: E402

WEEKS = 8
SEVEN = 7


def score(values):
    """values: daily Series (full calendar). Returns DataFrame with baseline, spread, score."""
    lags = pd.concat([values.shift(SEVEN * k) for k in range(1, WEEKS + 1)], axis=1)
    baseline = lags.median(axis=1, skipna=True)
    spread = lags.sub(baseline, axis=0).abs().median(axis=1, skipna=True) * 1.4826
    spread = np.maximum(spread, 0.01 * baseline.abs() + 1e-9)
    out = pd.DataFrame({"actual": values, "baseline": baseline, "spread": spread})
    out["score"] = (out.actual - out.baseline) / out.spread
    out.loc[lags.notna().sum(axis=1) < WEEKS // 2, "score"] = np.nan     # not enough history
    return out



def flag(scored, threshold, min_pct):
    dev = scored.actual - scored.baseline
    mask = (scored.score.abs() >= 3) & (dev.abs() >= min_pct / 100 * scored.baseline.abs())
    days = scored[mask].copy()
    days["severity"] = np.where(days.score.abs() >= threshold, "high", "medium")
    days["deviation"] = dev[mask]
    return days


def label_seasonal(days):
    """Mark month-end effects (flagged at month-end in >= 3 months) and dates flagged in >= 2 years."""
    idx = days.index
    month_end = (idx.day == 1) | (idx.days_in_month - idx.day <= 2)
    recurring_month_end = month_end.sum() >= 3 and len(set(idx[month_end].to_period("M"))) >= 3
    md = pd.Series(idx.strftime("%m-%d"), index=idx)
    yearly = md.map(md.groupby(md).apply(lambda s: s.index.year.nunique())) >= 2
    days["label"] = np.where((month_end & recurring_month_end) | yearly.values, "expected_seasonal", "anomaly")
    return days


def incidents(days, segment):
    rows, run = [], []
    for d, r in days.iterrows():
        sign = np.sign(r.deviation)
        if run and ((d - run[-1][0]).days > 1 or sign != np.sign(run[-1][1].deviation)):
            rows.append(summarise(run, segment))
            run = []
        run.append((d, r))
    if run:
        rows.append(summarise(run, segment))
    return rows


def summarise(run, segment):
    df = pd.DataFrame([r for _, r in run], index=[d for d, _ in run])
    n = len(df)
    kind = "level_shift" if n > 7 else ("spike" if df.deviation.sum() > 0 else "dip")
    peak = df.score.abs().idxmax()
    return {"segment": segment, "start": df.index[0].date(), "end": df.index[-1].date(), "days": n, "type": kind,
            "severity": "high" if (df.severity == "high").any() else "medium",
            "label": "anomaly" if (df.label == "anomaly").mean() > 0.5 else "expected_seasonal",
            "peak_day": peak.date(), "peak_score": round(float(df.score[peak]), 1),
            "actual": round(float(df.actual.sum())), "expected": round(float(df.baseline.sum())),
            "deviation": round(float(df.deviation.sum())),
            "deviation_pct": round(float(df.deviation.sum() / max(df.baseline.sum(), 1e-9) * 100), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sql")
    ap.add_argument("--csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--threshold", type=float, default=4.0)
    ap.add_argument("--min-pct", type=float, default=10.0)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--gaps", choices=["zero", "interpolate"], default="zero")
    a = ap.parse_args()

    data = series.load(a.sql, a.csv)
    all_days, all_incidents = [], []
    for segment, g in data.groupby("segment"):
        scored = score(series.daily(g, a.gaps))
        days = flag(scored, a.threshold, a.min_pct)
        if days.empty:
            continue
        days = label_seasonal(days)
        all_days.append(days.assign(segment=segment))
        all_incidents += incidents(days, segment)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    days = pd.concat(all_days) if all_days else pd.DataFrame()
    inc = pd.DataFrame(all_incidents)
    if not inc.empty:   # real anomalies first, then by size
        inc = inc.assign(_k=inc.label.ne("anomaly"), _d=-inc.deviation.abs()).sort_values(["_k", "_d"]) \
            .drop(columns=["_k", "_d"])
    days.round(2).to_csv(f"{out}_days.csv", index_label="day")
    inc.to_csv(f"{out}_incidents.csv", index=False)

    print(f"segments: {data.segment.nunique()}, flagged days: {len(days)}, incidents: {len(inc)} "
          f"({(inc.label == 'anomaly').sum() if len(inc) else 0} anomalies, rest expected_seasonal)")
    if len(inc):
        cols = ["segment", "start", "end", "days", "type", "severity", "peak_score", "actual", "expected",
                "deviation_pct"]
        real = inc[inc.label == "anomaly"]
        print(real[cols].head(a.top).to_string(index=False) if len(real) else "no anomalies")
        seasonal = inc[inc.label != "anomaly"]
        if len(seasonal):
            print(f"expected_seasonal (recurring month-end / annual): {len(seasonal)} incidents, e.g. "
                  f"{', '.join(str(x) for x in seasonal.start.head(3))} — see {Path(a.out).name}_incidents.csv")
    print(f"outputs: {out}_days.csv, {out}_incidents.csv")


if __name__ == "__main__":
    main()
