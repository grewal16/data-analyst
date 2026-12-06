# Semantic Layer — bank_test

Business meaning the auto-catalog cannot infer. Agents MUST follow it. Only the orchestrator edits this file, after the user confirms.

## Dataset
- What it is:
- Timezone of timestamps: Europe/London (confirmed 2026-11-22)

## Metrics
| Metric | Definition (SQL) | Type (additive / snapshot / non_additive) | Notes |
|---|---|---|---|
| Closing balance | `Closing_Balance` from balances, at a given Balance_Date | snapshot | Never sum across dates; take the latest (or a specific) date, sum across accounts only. Confirmed 2026-11-22 |
| Transaction amount | `SUM(Amount)` from transactions | additive | Currency. Confirmed 2026-11-22 |

## Rules / mandatory filters

## Glossary
- Sort_Code: UK bank sort code (NN-NN-NN), a text identifier and PII — not a date. Confirmed 2026-11-22.
