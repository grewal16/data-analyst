"""Backtested daily forecast with calibrated intervals.

Usage:
  python scripts/forecast.py --sql "SELECT CAST(ts AS DATE) AS day, COUNT(*) AS value FROM t GROUP BY 1" \
      --horizon 90 --out work/<dataset>/<task>/fc_events [--anomalies 2025-03-18,2026-02-09] \
      [--holidays 2024-11-01,2025-12-24..2026-01-01] [--train-from 2025-06-01] [--gaps zero|interpolate] [--title "..."]

Candidates: seasonal naive (weekly baseline), Holt-Winters (log additive, damped/undamped; multiplicative),
SARIMAX on log with month-boundary + holiday regressors (2 small orders).
Rolling-origin backtest (4 folds x horizon) -> MAPE, sMAPE, MASE; the lowest mean MASE wins.
Intervals are calibrated from the chosen model's backtest errors (model-based intervals under-cover over long
horizons). Outputs: <out>_forecast.csv, <out>_backtest.csv, <out>_summary.json, <out>.svg
"""
import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import series  # noqa: E402

warnings.filterwarnings("ignore")
SEASON = 7
FOLDS = 4
# Student-t quantiles (0.90, 0.975) by degrees of freedom, for the horizon-total interval
T_QUANTILES = {1: (3.078, 12.706), 2: (1.886, 4.303), 3: (1.638, 3.182), 4: (1.533, 2.776), 5: (1.476, 2.571),
               6: (1.440, 2.447), 7: (1.415, 2.365), 8: (1.397, 2.306), 9: (1.383, 2.262), 10: (1.372, 2.228)}


# ---------- features ----------
def parse_dates(text):
    """'2025-01-26,2025-12-24..2026-01-01' -> list of Timestamps (ranges inclusive)."""
    out = []
    for part in (p.strip() for p in text.split(",") if p.strip()):
        if ".." in part:
            a, b = part.split("..")
            out += list(pd.date_range(a, b))
        else:
            out.append(pd.Timestamp(part))
    return out



def regressors(index, holidays):
    """Month-boundary flag (1st day, last 2 days) and holiday flag."""
    days_left = index.days_in_month - index.day
    return np.column_stack([((index.day == 1) | (days_left <= 1)).astype(float),
                            index.isin(holidays).astype(float)])


def treat_anomalies(y, dates):
    """Replace anomaly days with the median of the same weekday within +/- 4 weeks (training only)."""
    y = y.copy()
    bad = set(pd.to_datetime(dates))
    for d in bad:
        if d not in y.index:
            continue
        near = [d + pd.Timedelta(weeks=k) for k in range(-4, 5) if k]
        vals = [y[n] for n in near if n in y.index and n not in bad]
        if vals:
            y[d] = float(np.median(vals))
    return y


# ---------- models: (train Series, horizon, holidays) -> point forecast array ----------
def seasonal_naive(y, h, _):
    return np.resize(y.values[-SEASON:], h)


def holt_winters(log, damped, seasonal):
    def fit(y, h, _):
        from statsmodels.tsa.holtwinters import ExponentialSmoothing
        data = np.log1p(y.values) if log else y.values
        if not log and seasonal == "mul" and data.min() <= 0:
            raise ValueError("multiplicative seasonality needs positive values")
        m = ExponentialSmoothing(data, trend="add", damped_trend=damped, seasonal=seasonal,
                                 seasonal_periods=SEASON, initialization_method="estimated").fit()
        f = m.forecast(h)
        return np.expm1(f) if log else f
    return fit


def sarimax(order, seasonal_order):
    def fit(y, h, holidays):
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=h)
        x, xf = regressors(y.index, holidays), regressors(future, holidays)
        keep = x.std(axis=0) > 0                     # drop constant regressors
        res = SARIMAX(np.log1p(y.values), exog=x[:, keep] if keep.any() else None, order=order,
                      seasonal_order=seasonal_order, enforce_stationarity=False,
                      enforce_invertibility=False).fit(disp=False, maxiter=200)
        f = res.get_forecast(h, exog=xf[:, keep] if keep.any() else None).predicted_mean
        return np.expm1(np.asarray(f))
    return fit


MODELS = {
    "seasonal_naive": seasonal_naive,
    "hw_log_damped": holt_winters(True, True, "add"),
    "hw_log": holt_winters(True, False, "add"),
    "hw_mul_damped": holt_winters(False, True, "mul"),
    "sarimax_log_111_101": sarimax((1, 1, 1), (1, 0, 1, SEASON)),
    "sarimax_log_airline": sarimax((0, 1, 1), (0, 1, 1, SEASON)),
}


# ---------- evaluation ----------
def metrics(actual, pred, train):
    actual, pred = np.asarray(actual, float), np.asarray(pred, float)
    nz = actual != 0
    scale = np.mean(np.abs(train.values[SEASON:] - train.values[:-SEASON])) or 1.0
    return {"mape": float(np.mean(np.abs(actual[nz] - pred[nz]) / np.abs(actual[nz])) * 100),
            "smape": float(np.mean(2 * np.abs(actual - pred) / (np.abs(actual) + np.abs(pred) + 1e-9)) * 100),
            "mase": float(np.mean(np.abs(actual - pred)) / scale)}


def backtest(y_train, y_true, h, holidays):
    """y_train: anomaly-treated series; y_true: raw series (forecasts are scored against reality)."""
    rows, errors = [], {}
    origins = [len(y_train) - h * k for k in range(FOLDS, 0, -1)]
    for name, model in MODELS.items():
        for fold, o in enumerate(origins, 1):
            if o < 3 * SEASON * 4:
                continue
            train, actual = y_train.iloc[:o], y_true.iloc[o:o + h]
            try:
                pred = np.clip(model(train, h, holidays), 0, None)
            except Exception as e:                       # a failing candidate is skipped, not fatal
                rows.append({"model": name, "fold": fold, "error": str(e)[:120]})
                break
            rows.append({"model": name, "fold": fold, **metrics(actual, pred, train)})
            errors.setdefault(name, []).append(np.log((actual.values + 1) / (pred + 1)))
    return pd.DataFrame(rows), errors


def calibrated_bounds(point, log_errors, folds):
    """Symmetric log-scale intervals by 30-day horizon bucket (empirical quantiles of |log error|)."""
    err = np.vstack(log_errors)                          # folds x h
    out = {k: np.empty(len(point)) for k in ("lo80", "hi80", "lo95", "hi95")}
    for start in range(0, len(point), 30):
        sl = slice(start, start + 30)
        e = np.abs(err[:, sl]).ravel()
        q80, q95 = np.quantile(e, 0.8), np.quantile(e, 0.95)
        out["lo80"][sl], out["hi80"][sl] = point[sl] * np.exp(-q80), point[sl] * np.exp(q80)
        out["lo95"][sl], out["hi95"][sl] = point[sl] * np.exp(-q95), point[sl] * np.exp(q95)
    return out


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sql")
    ap.add_argument("--csv")
    ap.add_argument("--horizon", type=int, default=90)
    ap.add_argument("--out", required=True)
    ap.add_argument("--anomalies", default="")
    ap.add_argument("--holidays", default="", help="past AND future holiday dates (comma-separated)")
    ap.add_argument("--train-from")
    ap.add_argument("--gaps", choices=["zero", "interpolate"], default="zero")
    ap.add_argument("--title", default="Daily forecast")
    ap.add_argument("--force", action="store_true", help="allow horizon > 1/3 of history")
    a = ap.parse_args()

    y_raw = series.daily(series.load(a.sql, a.csv), a.gaps)
    if a.train_from:
        y_raw = y_raw[a.train_from:]
    h = a.horizon
    if h > len(y_raw) / 3 and not a.force:
        raise SystemExit(f"horizon {h} > 1/3 of history ({len(y_raw)} days); shorten it or pass --force")
    anomalies = [str(d.date()) for d in parse_dates(a.anomalies)]
    holidays = pd.DatetimeIndex(parse_dates(a.holidays))
    y = treat_anomalies(y_raw, anomalies)

    bt, log_errors = backtest(y, y_raw, h, holidays)
    scored = bt.dropna(subset=["mase"]) if "mase" in bt else bt.iloc[0:0]
    complete = scored.groupby("model").filter(lambda g: len(g) == scored["fold"].nunique())
    table = complete.groupby("model")[["mape", "smape", "mase"]].mean().sort_values("mase")
    best = table.index[0]

    future = pd.date_range(y.index[-1] + pd.Timedelta(days=1), periods=h)
    point = np.clip(MODELS[best](y, h, holidays), 0, None)
    bounds = calibrated_bounds(point, log_errors[best], len(log_errors[best]))
    fc = pd.DataFrame({"day": future.date, "forecast": point, **bounds}).round(1)

    # horizon total: interval from per-fold total log errors, t-distribution
    fold_tot = []
    origins = [len(y) - h * k for k in range(FOLDS, 0, -1)]
    for e, o in zip(log_errors[best], origins[-len(log_errors[best]):]):
        actual = y_raw.iloc[o:o + h].values
        pred = (actual + 1) / np.exp(e) - 1
        fold_tot.append(np.log(actual.sum() / pred.sum()))
    rmse = float(np.sqrt(np.mean(np.square(fold_tot))))
    t80, t95 = T_QUANTILES[min(max(len(fold_tot) - 1, 1), 10)]
    total = float(point.sum())
    w80, w95 = t80 * rmse, t95 * rmse
    monthly = fc.assign(month=pd.to_datetime(fc.day).dt.to_period("M").astype(str)).groupby("month")["forecast"] \
        .agg(["sum", "count"]).rename(columns={"sum": "forecast", "count": "days"}).round(0)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fc.to_csv(f"{out}_forecast.csv", index=False)
    bt.round(3).to_csv(f"{out}_backtest.csv", index=False)
    naive = table.loc["seasonal_naive", "mase"] if "seasonal_naive" in table.index else None
    summary = {
        "model": best, "beats_seasonal_naive": bool(best != "seasonal_naive" and (naive is None or table.loc[best, "mase"] < naive)),
        "backtest_mean": table.round(3).reset_index().to_dict("records"),
        "history": {"from": str(y_raw.index[0].date()), "to": str(y_raw.index[-1].date()), "days": len(y_raw),
                    "last_28d_avg": round(float(y_raw.iloc[-28:].mean()), 1)},
        "horizon_days": h, "forecast_avg_per_day": round(total / h, 1),
        "total": {"forecast": round(total), "lo80": round(total * np.exp(-w80)), "hi80": round(total * np.exp(w80)),
                  "lo95": round(total * np.exp(-w95)), "hi95": round(total * np.exp(w95))},
        "monthly": monthly.reset_index().to_dict("records"),
        "assumptions": {"anomaly_days_replaced_in_training": anomalies,
                        "holiday_regressor_dates": [str(d.date()) for d in holidays],
                        "intervals": "calibrated from backtest errors (daily by 30-day bucket; total via t-dist)",
                        "gaps": a.gaps},
    }
    Path(f"{out}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    import charts
    hist = y_raw.iloc[-max(4 * h, 180):]
    charts.forecast(f"{out}.svg", list(hist.index), list(hist.values), list(future), list(point),
                    list(bounds["lo80"]), list(bounds["hi80"]), list(bounds["lo95"]), list(bounds["hi95"]),
                    a.title, "per day")

    print(table.round(3).to_string())
    print(f"\nchosen: {best}" + ("" if best != "seasonal_naive" else "  (no model beat the seasonal-naive baseline)"))
    t = summary["total"]
    print(f"{h}-day total: {t['forecast']:,} (80% {t['lo80']:,}–{t['hi80']:,}; 95% {t['lo95']:,}–{t['hi95']:,})")
    print(f"avg/day {summary['forecast_avg_per_day']:,} vs last 28 days {summary['history']['last_28d_avg']:,}")
    print(f"outputs: {out}_forecast.csv, _backtest.csv, _summary.json, .svg")


if __name__ == "__main__":
    main()
