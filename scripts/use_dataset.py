"""Switch or create the active dataset.
Usage: python scripts/use_dataset.py            -> list datasets
       python scripts/use_dataset.py <name>     -> activate (creates the folder if new)
"""
import sys

import dataset

SEMANTIC = """# Semantic Layer — {name}

Business meaning the auto-catalog cannot infer. Agents MUST follow it. Only the orchestrator edits this file, after the user confirms.

## Dataset
- What it is:
- Timezone of timestamps:

## Metrics
| Metric | Definition (SQL) | Type (additive / snapshot / non_additive) | Notes |
|---|---|---|---|

## Rules / mandatory filters

## Glossary
"""

EXAMPLES = """# Verified Query Library — {name}

Questions whose SQL passed the reviewer. Check here first and reuse the pattern.
The orchestrator appends an entry after every `VERDICT: PASS` (skip near-duplicates).

Format:
## <question in plain words>
- verified: <YYYY-MM-DD> · task: work/<dataset>/<task>
```sql
<SQL>
```
"""


def main():
    dataset.DATASETS.mkdir(exist_ok=True)
    if len(sys.argv) < 2:
        active = dataset.name() if dataset.ACTIVE.exists() else None
        for d in sorted(p for p in dataset.DATASETS.iterdir() if p.is_dir()):
            print(("* " if d.name == active else "  ") + d.name)
        return
    p = dataset.paths(sys.argv[1])
    p.raw.mkdir(parents=True, exist_ok=True)
    for path, template in ((p.semantic, SEMANTIC), (p.examples, EXAMPLES)):
        if not path.exists():
            path.write_text(template.format(name=p.name), encoding="utf-8")
    dataset.ACTIVE.write_text(p.name, encoding="utf-8")
    files = sorted(f for f in p.raw.iterdir() if not f.name.startswith("."))
    print(f"active dataset: {p.name}  ({len(files)} raw files, {sum(f.stat().st_size for f in files) / 1e6:,.1f} MB)")
    for f in files:
        print(f"  {f.name:<40} {f.stat().st_size / 1e6:>10,.1f} MB")
    print(f"config: {dataset.config(p)['status'] if p.config.exists() else 'missing'}")
    if not p.config.exists():
        print("next: put files in raw/, then run scripts/draft_config.py")


if __name__ == "__main__":
    main()
