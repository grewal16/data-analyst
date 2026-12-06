---
description: Run the evaluation suite and summarise the score
argument-hint: [--trials N] [--only id1,id2]
---
Run `python -u evals/run_evals.py $ARGUMENTS` in the background (it takes several minutes) and wait for it. Then report: score, failed cases with expected vs answer, average duration, and how it compares with the previous run in `evals/history/` (files start with the dataset name).
