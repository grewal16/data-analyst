"""PreToolUse hook for Bash: blocks shell access that bypasses scripts/query.py, changes to the agent's own code,
and any network access (commands, python -c, and python files that contain network or dynamic-exec code)."""
import json
import re
import sys
from pathlib import Path

PROTECTED = r"(datasets/[^ ]*/raw/|\.duckdb\b)"
CODE = r"(scripts/|\.claude/|docs/|evals/|CLAUDE\.md)"
NETWORK_CODE = re.compile(r"\b(urllib|urllib3|requests|httpx|aiohttp|socket|http\.client|smtplib|ftplib|telnetlib|"
                          r"websocket|paramiko|webbrowser)\b|\b(curl|wget)\b|b64decode|\bexec\s*\(|\beval\s*\(|"
                          r"__import__|importlib")
RULES = [
    (r"\b(cat|head|tail|less|more|grep|egrep|rg|awk|sed|cut|wc|sort|uniq|vi|vim|nano|open|strings|xxd)\b[^|;&]*"
     + PROTECTED, "Do not read raw files or the database directly. Use scripts/query.py."),
    (r"\b(rm|mv|cp|truncate|chmod|dd|tee)\b[^|;&]*" + PROTECTED, "Changing raw files or the database is not allowed."),
    (r">\s*\S*" + PROTECTED, "Writing into raw files or the database is not allowed."),
    (r"\bduckdb\b(?!\.py)[^|;&]*\.duckdb", "Use scripts/query.py, not the duckdb CLI."),
    (r"\bpip3?\s+install\b|\bpython\S*\s+-m\s+pip\b|\bbrew\s+install\b|\bnpm\s+(i|install)\b",
     "Installing packages is not allowed."),
    (r"(\bsed\s+-i|\btee\b|\bmv\b|\bcp\b|\btruncate\b|>)[^|;&]*" + CODE,
     "The agent's own code and rules are read-only. Report the problem to the user instead."),
    (r"open\([^)]*" + CODE + r"[^)]*['\"][wa]", "The agent's own code and rules are read-only."),
    (r"\b(curl|wget|nc|ncat|netcat|ssh|scp|sftp|ftp|telnet|rsync|osascript|certutil|bitsadmin|Invoke-WebRequest|"
     r"Invoke-RestMethod|iwr|irm|Start-BitsTransfer)\b", "Network commands are not allowed."),
    (r"\b(powershell|pwsh|cmd(\.exe)?\s+/c|wscript|cscript|mshta)\b", "Other shells are not allowed; use python scripts/..."),
    (r"\|\s*(ba|z)?sh\b|\bbase64\b", "Piping into a shell or decoding encoded commands is not allowed."),
    (r"\brm\s+-\w*[rR]", "Recursive delete is not allowed."),
]


def block(message):
    print(f"BLOCKED by guard: {message}", file=sys.stderr)
    sys.exit(2)


event = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
tool, args = event.get("tool_name", "Bash"), event.get("tool_input", {})

# file tools: the agent may never open raw files or the database itself (our scripts read them, inside the sandbox)
if tool != "Bash":
    target = " ".join(str(args.get(k, "")) for k in ("file_path", "notebook_path", "path", "pattern", "glob"))
    target = target.replace("\\", "/")                     # Windows paths: datasets\\x\\raw -> datasets/x/raw
    if re.search(PROTECTED, target) or re.search(r"datasets/\S*raw(/|\s|$)", target):
        block("Do not open raw files or the database directly. Use scripts/query.py.")
    sys.exit(0)

command = args.get("command", "").replace("\\", "/")  # Windows paths use backslashes
for pattern, message in RULES:
    if re.search(pattern, command):
        block(message)

if re.search(r"python\S*\s+-c\b", command) and NETWORK_CODE.search(command):
    block("Network or dynamic-exec code in python -c is not allowed.")

# python files the agent wrote (work/, reports/) are scanned before they run; our own scripts/ are trusted
for path in re.findall(r"python\S*\s+(\S+\.py)\b", command):
    f = Path(path)
    if not f.parts or f.parts[0] == "scripts" or not f.exists():
        continue
    if NETWORK_CODE.search(f.read_text(encoding="utf-8", errors="ignore")):
        block(f"{path} contains network or dynamic-exec code (urllib/requests/socket/exec/...). Remove it.")
