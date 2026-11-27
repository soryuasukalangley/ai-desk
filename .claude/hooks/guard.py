#!/usr/bin/env python3
"""PreToolUse guard for the desk: a seatbelt, not a sandbox.

What it blocks:
  - edits to protected paths (exec/, .github/, agent definitions, settings, CLAUDE.md,
    the Actions-written ledger/trades/state files, and the KILL/PAUSE switches)
  - writes outside each role's own files (scout can only write scout files, etc.)
  - writes outside the repo, except /tmp
  - reading .env / key files
  - shell commands that run order code, reach the broker, force-push or rewrite
    history, or modify protected paths

Shell checks are pattern-based and can be evaded by a determined agent. The real
boundary is that no broker keys exist in Claude's environment: orders only happen
in GitHub Actions after the PM approves. Set DESK_GUARD=maintenance in the
environment that launches Claude Code to edit protected files on purpose.
"""
from __future__ import annotations

import json
import os
import re
import sys
from fnmatch import fnmatchcase

PROTECTED = [
    "exec/**",
    ".github/**",
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/hooks/**",
    ".claude/agents/**",
    "CLAUDE.md",
    "desk/state/**",
    "desk/journal/orders.jsonl",
    "desk/journal/trades.csv",
    "desk/KILL",
    "desk/PAUSE",
]
ROLE_WRITES = {
    "scout": ["desk/inbox/*-scout.md", "desk/inbox/*-form4.json"],
    "analyst": ["desk/inbox/*-analyst.md"],
    "skeptic": ["desk/inbox/*-skeptic.md", "desk/journal/audit-*.md"],
    "risk": ["desk/tickets/*.json", "desk/inbox/*-brief.md"],
    "journal": ["desk/journal/week-*.md", "desk/journal/not_taken.csv", "desk/lessons.md"],
    "quant": ["desk/quant/**", "desk/tools/**", "desk/data/**"],
}
SECRET_READS = [".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*", "credentials*", ".netrc"]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

_ORDER = r"(place_order|desk_command|kill|protect|exit_due|snapshot_account|log_day|chain_check)"
ORDER_CODE = re.compile(  # running order scripts (reading them with cat/grep is fine)
    rf"\b(python[0-9.]*|uv\s+run|pipx\s+run)\b[^;&|\n]*(?<![\w-]){_ORDER}\.py\b"
    rf"|\bpython[0-9.]*\s+-m\s+{_ORDER}\b"
    rf"|(?:^|[;&|(])\s*(?:\./)?(?:exec/)?{_ORDER}\.py\b"
    rf"|\bimport\s+({_ORDER[1:-1]}|broker|alpaca)\b|\bfrom\s+({_ORDER[1:-1]}|broker|alpaca)[\w.]*\s+import\b"
)
BROKER_HOST = re.compile(r"alpaca\.markets", re.I)
HISTORY_REWRITE = re.compile(
    r"\bgit\b[^;&|\n]*\b(push\b[^;&|\n]*(\s-f\b|\s--force|\s--mirror|\s\+\S)|filter-branch|filter-repo|reflog\s+expire|update-ref\s+-d|commit\b[^;&|\n]*--amend|rebase\s+-i)",
)
PROTECTED_TOKENS = re.compile(
    r"(\bexec/|\.github/|\.claude/(settings|hooks|agents)|CLAUDE\.md|desk/state|orders\.jsonl|trades\.csv|desk/KILL|desk/PAUSE|limits\.json|\bcd\s+[\"']?(\./)?exec\b)"
)
WRITE_VERBS = re.compile(
    r"((?<![0-9&])>>?\s*(?!&|/dev/null)\S|\btee\b|\bsed\b[^;&|\n]*\s-i|\bperl\b[^;&|\n]*\s-\w*i|\b(rm|mv|cp|ln|chmod|chown|truncate|dd|install|touch|unlink|patch|rsync)\b|"
    r"\bgit\s+(rm|mv|checkout|restore|apply|am|stash|revert|cherry-pick|reset)\b|\b(python[0-9.]*|node|ruby|perl|bash|sh|zsh)\b\s+-[ce]\b)"
)
SAFE_COMMANDS = [
    re.compile(r"^\s*python3?\s+exec/risk_check\.py\s+[\w./-]+\s+--offline\s+[\w./-]+(\s+--(json|tickets\s+[\d,]+))*\s*$"),
    re.compile(r"^\s*(python3?\s+-m\s+)?pytest(\s+[-\w./=:]+)*\s*$"),
]


def glob_match(path: str, pattern: str) -> bool:
    parts, pats = path.split("/"), pattern.split("/")

    def rec(i: int, j: int) -> bool:
        if j == len(pats):
            return i == len(parts)
        if pats[j] == "**":
            return any(rec(k, j + 1) for k in range(i, len(parts) + 1))
        return i < len(parts) and fnmatchcase(parts[i], pats[j]) and rec(i + 1, j + 1)

    return rec(0, 0)


def rel_to_project(path: str, project: str) -> str | None:
    """Repo-relative POSIX path, or None if outside the repo."""
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(project, path))
    root = os.path.realpath(project)
    if full != root and not full.startswith(root + os.sep):
        return None
    return os.path.relpath(full, root).replace(os.sep, "/")


def is_protected(rel: str) -> bool:
    return any(glob_match(rel, p) for p in PROTECTED)


def deny(reason: str) -> None:
    print(f"Blocked by desk guard: {reason}", file=sys.stderr)
    sys.exit(2)


def check_edit(rel: str | None, raw_path: str, role: str) -> None:
    if rel is None:
        full = os.path.realpath(raw_path)
        if not (full == "/tmp" or full.startswith("/tmp/")):
            deny(f"agents write inside the repo or /tmp only ({raw_path})")
        return
    if is_protected(rel):
        deny(f"{rel} is protected. Only the PM edits it, by hand.")
    allowed = ROLE_WRITES.get(role)
    if allowed is not None and not any(glob_match(rel, p) for p in allowed):
        deny(f"the {role} agent can only write {', '.join(allowed)} (tried {rel})")


def check_read(raw_path: str) -> None:
    name = os.path.basename(raw_path)
    if any(fnmatchcase(name, p) for p in SECRET_READS) and not name.endswith((".example", ".sample")):
        deny(f"reading {name} is not allowed; there are no secrets for agents here")


def check_bash(cmd: str, role: str) -> None:
    if any(p.match(cmd) for p in SAFE_COMMANDS) and not re.search(r"[;&|`$<>]", cmd):
        return
    if ORDER_CODE.search(cmd):
        deny("order and broker scripts run only in GitHub Actions after the PM approves")
    if BROKER_HOST.search(cmd):
        deny("agents never contact the broker")
    if HISTORY_REWRITE.search(cmd):
        deny("no force-push or history rewriting; the git log is the desk's audit trail")
    if re.search(r"(^|[\s/\"'])\.env\b", cmd):
        deny("no reading or writing .env files")
    if PROTECTED_TOKENS.search(cmd) and WRITE_VERBS.search(cmd):
        deny("this command looks like it modifies a protected path")
    if role in ROLE_WRITES and role != "risk" and re.search(r"desk/tickets", cmd) and WRITE_VERBS.search(cmd):
        deny("only the risk agent writes tickets")
    if role in ROLE_WRITES and role != "quant" and re.search(r"desk/(quant|tools)", cmd) and WRITE_VERBS.search(cmd):
        deny("only the quant agent changes desk/quant and desk/tools")


def main() -> None:
    if os.environ.get("DESK_GUARD") == "maintenance":
        sys.exit(0)
    try:
        event = json.load(sys.stdin)
    except Exception:
        deny("guard could not parse the tool call (failing closed)")
        return
    tool = event.get("tool_name", "")
    tin = event.get("tool_input") or {}
    role = str(event.get("agent_type") or "main").lower()
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()

    if tool in EDIT_TOOLS:
        raw = tin.get("file_path") or tin.get("notebook_path") or ""
        if raw:
            check_edit(rel_to_project(raw, project), raw, role)
    elif tool == "Read":
        raw = tin.get("file_path", "")
        if raw:
            check_read(raw)
    elif tool == "Bash":
        check_bash(str(tin.get("command", "")), role)
    sys.exit(0)  # no decision: normal permission flow applies


if __name__ == "__main__":
    main()
