---
description: Switch to or set up a dataset (draft config, questions, load, briefing)
argument-hint: <dataset name>
---
Dataset: $ARGUMENTS (if empty: list datasets with `python scripts/use_dataset.py` and stop)

1. `python scripts/use_dataset.py $ARGUMENTS`.
2. If `datasets/$ARGUMENTS/raw/` is empty: tell the user to put the text files there and stop.
3. If config.json is missing or draft: run `python scripts/draft_config.py`, ask the user every question
   (use multiple-choice where possible), apply the answers to config.json, set "status": "confirmed".
4. ingest → profile → data-profiler (quality gate + briefing). Show the briefing.
