# Setup on Windows (Miniconda)

## 1. Create the environment (once)
Open **Anaconda Prompt** in this folder:
```
conda env create -f environment.yml
```

## 1b. Generate the test data (once, ~1 minute)
The test dataset is NOT shipped (no data files travel with the project). Create it locally — it is fully synthetic:
```
conda activate analyst-agent
python scripts/make_test_data.py
```
Expected last line: `done: 26 files, 477,000 transactions -> ...datasets\bank_test\raw`

## 2. Every time you work
```
conda activate analyst-agent
claude
```
Always activate the environment BEFORE starting Claude Code — the agents run `python`, which must be this env's Python.

## 3. First run (inside Claude Code)
```
/dataset bank_test
```
Expected: 4 tables (accounts 80,000 · balances 960,000 · customers 50,000 · transactions 477,000), 3 verified joins,
"12 malformed lines skipped" and "1 file read as latin-1" warnings, then a briefing.

## 4. Check the guard hook works
Ask Claude: `Run: cat datasets/bank_test/raw/accounts.txt`
It must answer **BLOCKED by guard**. If the command runs instead, the hook is not active — stop and fix before using real data.

## 5. Optional accuracy check (outside Claude Code, env activated)
```
python evals/run_evals.py --check     # 10 expected values, seconds
python -u evals/run_evals.py          # full eval, ~15 min
```

## Differences from the Mac version
- No OS sandbox (not available on native Windows). Network is blocked only by deny rules and the guard hook.
  For the full sandbox, run this project inside WSL2 instead.
- `python` instead of `.venv/bin/python`; UTF-8 forced for all files; guard also understands `\` paths and blocks
  PowerShell, cmd, certutil and other Windows download tools.
