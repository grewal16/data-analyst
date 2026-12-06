---
description: Full analysis report (quality, trends, anomalies, forecast, recommendations)
argument-hint: [quick] [topic or period — optional]
---
Topic: $ARGUMENTS (if empty: complete overview of the data). If it starts with "quick": skip step 3 (no forecast).

1. Quality gate: reuse `datasets/<active>/quality.md` if its data_version matches catalog.json, else data-profiler.
2. trend-analyst + anomaly-detector in parallel (tell them the agg_*_daily tables).
3. forecaster for the main metric (90 days) with the anomaly dates.
4. reviewer on all findings (fix loop if FAIL).
5. report-writer → HTML report with recommendations.
Reply with the top 5 insights and the report path.
