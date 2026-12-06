"""Build a self-contained report.html (inline SVG charts, tabs without JavaScript) from a report.json spec.

Spec:
{
  "title": "...", "subtitle": "data scope, date range, generated date",
  "summary": [                                   # Overview tab: one card per key insight
    {"value": "2,401", "label": "privileged accounts without MFA", "text": "**Insight** ...", "chart": "c1.svg"},
    "plain text insight is also accepted"
  ],
  "tabs": [                                      # one tab per theme
    {"name": "Data quality", "sections": [SECTION, ...]},
    {"name": "Forecast", "sections": [...]}
  ],
  "sections": [SECTION, ...],                    # legacy: shown in a "Details" tab when "tabs" is absent
  "recommendations": ["..."], "caveats": ["..."], "appendix": [{"finding": "...", "sql": "..."}]
}
SECTION = {"heading": "...", "paragraphs": [...], "bullets": [...], "chart": "file.svg" | ["a.svg", "b.svg"],
           "table": {"columns": [...], "rows": [[...]]}}
Usage: python scripts/html_report.py reports/<dataset>/<slug>/report.json
"""
import html
import json
import re
import sys
from pathlib import Path

CSS = """
body{margin:0;background:#f1f5f9;color:#0f172a;font:15px/1.6 -apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 28px;background:#fff;min-height:100vh}
h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:30px 0 10px;border-bottom:1px solid #e2e8f0;padding-bottom:6px}
.meta{color:#64748b;margin:0 0 20px}
.tabs>input{display:none}
.tabs>nav{display:flex;flex-wrap:wrap;gap:4px;border-bottom:2px solid #e2e8f0;margin-bottom:8px;position:sticky;top:0;background:#fff;z-index:1}
.tabs>nav label{padding:10px 16px;cursor:pointer;color:#475569;font-weight:600;border-bottom:3px solid transparent;margin-bottom:-2px}
.tabs>nav label:hover{color:#0f172a}
.panel{display:none}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:16px;margin-top:16px}
.card{border:1px solid #e2e8f0;border-radius:10px;padding:16px 18px;background:#fff;box-shadow:0 1px 2px rgba(15,23,42,.05)}
.card .value{font-size:30px;font-weight:700;color:#1d4ed8;line-height:1.1}
.card .label{color:#64748b;font-size:13px;text-transform:uppercase;letter-spacing:.04em;margin-bottom:8px}
.card p{margin:8px 0}
figure{margin:14px 0}figure svg{width:100%;height:auto}
.card figure{margin:8px 0 0}
table{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}th,td{border-bottom:1px solid #e2e8f0;padding:6px 10px;text-align:left}
th{background:#f8fafc}td:not(:first-child){font-variant-numeric:tabular-nums}
details{margin:6px 0}summary{cursor:pointer}
pre{background:#0f172a;color:#e2e8f0;padding:12px;border-radius:6px;overflow-x:auto;font-size:13px}
@media print{.tabs>nav{display:none}.panel{display:block !important;page-break-before:always}}
"""


def text(value):
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(str(value)))


def items(values, tag="ul"):
    return f"<{tag}>" + "".join(f"<li>{text(v)}</li>" for v in values) + f"</{tag}>"


def chart(base, path):
    svg = (base / path).read_text(encoding="utf-8")
    return f"<figure>{svg[svg.find('<svg'):]}</figure>"


def table(spec):
    head = "".join(f"<th>{text(c)}</th>" for c in spec["columns"])
    rows = "".join("<tr>" + "".join(f"<td>{text(v)}</td>" for v in r) + "</tr>" for r in spec["rows"])
    return f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"


def section(spec, base):
    parts = [f"<h2>{text(spec['heading'])}</h2>"]
    parts += [f"<p>{text(p)}</p>" for p in spec.get("paragraphs", [])]
    if spec.get("bullets"):
        parts.append(items(spec["bullets"]))
    charts = spec.get("chart") or []
    for c in [charts] if isinstance(charts, str) else charts:
        parts.append(chart(base, c))
    if spec.get("table"):
        parts.append(table(spec["table"]))
    return "<section>" + "".join(parts) + "</section>"


def card(item, base):
    item = {"text": item} if isinstance(item, str) else item
    parts = []
    if item.get("value"):
        parts.append(f"<div class='value'>{text(item['value'])}</div>")
    if item.get("label"):
        parts.append(f"<div class='label'>{text(item['label'])}</div>")
    parts.append(f"<p>{text(item['text'])}</p>")
    if item.get("chart"):
        parts.append(chart(base, item["chart"]))
    return "<div class='card'>" + "".join(parts) + "</div>"


def build_tabs(spec, base):
    tabs = [("Overview", "<div class='cards'>" + "".join(card(i, base) for i in spec["summary"]) + "</div>")]
    for t in spec.get("tabs") or ([{"name": "Details", "sections": spec["sections"]}] if spec.get("sections") else []):
        tabs.append((t["name"], "".join(section(s, base) for s in t["sections"])))
    if spec.get("recommendations"):
        tabs.append(("Recommendations", "<h2>Recommendations</h2>" + items(spec["recommendations"], "ol")))
    method = ""
    if spec.get("caveats"):
        method += "<h2>Caveats &amp; assumptions</h2>" + items(spec["caveats"])
    if spec.get("appendix"):
        method += "<h2>Method &amp; SQL</h2>" + "".join(
            f"<details><summary>{text(a['finding'])}</summary><pre>{html.escape(a['sql'])}</pre></details>"
            for a in spec["appendix"])
    if method:
        tabs.append(("Method & SQL", method))

    radios = "".join(f"<input type='radio' name='tab' id='t{i}'{' checked' if i == 0 else ''}>" for i in range(len(tabs)))
    nav = "<nav>" + "".join(f"<label for='t{i}'>{text(name)}</label>" for i, (name, _) in enumerate(tabs)) + "</nav>"
    panels = "".join(f"<div class='panel' id='p{i}'>{body}</div>" for i, (_, body) in enumerate(tabs))
    css = "".join(f"#t{i}:checked~#p{i}{{display:block}}"
                  f"#t{i}:checked~nav label[for=t{i}]{{color:#1d4ed8;border-bottom-color:#1d4ed8}}"
                  for i in range(len(tabs)))
    return f"<div class='tabs'>{radios}{nav}{panels}</div>", css


def build(spec_path):
    spec_path = Path(spec_path)
    base, spec = spec_path.parent, json.loads(spec_path.read_text(encoding="utf-8"))
    body, tab_css = build_tabs(spec, base)
    out = base / "report.html"
    out.write_text(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
                   f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                   f"<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; img-src data:; "
                   f"style-src 'unsafe-inline'\">"
                   f"<title>{text(spec['title'])}</title><style>{CSS}{tab_css}</style></head>"
                   f"<body><main><h1>{text(spec['title'])}</h1><p class='meta'>{text(spec.get('subtitle', ''))}</p>"
                   f"{body}</main></body></html>", encoding="utf-8")
    print(f"Saved: {out}")


if __name__ == "__main__":
    build(sys.argv[1])
