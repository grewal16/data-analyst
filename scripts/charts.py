"""Consistent report charts (SVG). Import from task scripts: sys.path.insert(0, "scripts"); import charts."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

COLORS = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#64748b"]
plt.rcParams.update({"svg.fonttype": "none", "font.size": 10, "axes.titlesize": 12})


def _compact(v, _=None):
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(v) >= div:
            return f"{v / div:.1f}".rstrip("0").rstrip(".") + unit
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def _finish(fig, ax, path, title, ylabel, xlabel=""):
    ax.set_title(title, loc="left", fontweight="bold")
    ax.set_ylabel(ylabel)
    ax.set_xlabel(xlabel)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(path, format="svg")
    plt.close(fig)
    return path


def line(path, x, series, title, ylabel="", markers=(), figsize=(10, 4)):
    """series: {name: values}. markers: [(x_value, label)] drawn as dashed vertical lines.
    figsize=(6, 3) gives a compact chart for summary cards."""
    fig, ax = plt.subplots(figsize=figsize)
    for (name, y), color in zip(series.items(), COLORS):
        ax.plot(x, y, label=name, color=color, linewidth=1.4)
    for mx, label in markers:
        ax.axvline(mx, color="#6b7280", linestyle="--", linewidth=0.9)
        ax.annotate(label, (mx, 1), xycoords=("data", "axes fraction"), fontsize=8,
                    rotation=90, va="top", ha="right", color="#374151")
    if len(series) > 1:
        ax.legend(frameon=False, ncol=min(len(series), 4))
    ax.yaxis.set_major_formatter(FuncFormatter(_compact))
    return _finish(fig, ax, path, title, ylabel)


def forecast(path, x_hist, y_hist, x_fc, y_fc, lo80, hi80, lo95, hi95, title, ylabel="", figsize=(10, 4)):
    fig, ax = plt.subplots(figsize=figsize)
    ax.plot(x_hist, y_hist, color=COLORS[0], linewidth=1.2, label="Actual")
    ax.fill_between(x_fc, lo95, hi95, color=COLORS[1], alpha=0.12, label="95% interval")
    ax.fill_between(x_fc, lo80, hi80, color=COLORS[1], alpha=0.25, label="80% interval")
    ax.plot(x_fc, y_fc, color=COLORS[1], linewidth=1.6, label="Forecast")
    ax.legend(frameon=False, ncol=4)
    ax.yaxis.set_major_formatter(FuncFormatter(_compact))
    return _finish(fig, ax, path, title, ylabel)


def bars(path, labels, values, title, xlabel="", figsize=None):
    """Horizontal bars sorted by value; negative values in red."""
    pairs = sorted(zip(values, labels))
    vals, labs = [p[0] for p in pairs], [str(p[1]) for p in pairs]
    fig, ax = plt.subplots(figsize=figsize or (10, max(2.5, 0.38 * len(vals) + 1)))
    ax.barh(labs, vals, color=[COLORS[1] if v < 0 else COLORS[0] for v in vals])
    ax.xaxis.set_major_formatter(FuncFormatter(_compact))
    return _finish(fig, ax, path, title, "", xlabel)
