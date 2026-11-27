"""The guard hook, tested as Claude Code calls it: JSON on stdin, exit 2 = blocked."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / ".claude" / "hooks" / "guard.py"


def call(tool, tool_input, agent=None, env_extra=None):
    event = {"tool_name": tool, "tool_input": tool_input, "hook_event_name": "PreToolUse", "cwd": str(ROOT)}
    if agent:
        event["agent_type"] = agent
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT), **(env_extra or {})}
    env.pop("DESK_GUARD", None) if not env_extra else None
    p = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(event), capture_output=True, text=True, env=env)
    return p.returncode, p.stderr


def edit(path, agent=None):
    return call("Write", {"file_path": str(ROOT / path), "content": "x"}, agent)[0]


@pytest.mark.parametrize("path", ["exec/limits.json", "exec/risk.py", "exec/tests/test_risk.py", ".github/workflows/approve.yml",
                                  ".claude/settings.json", ".claude/hooks/guard.py", ".claude/agents/risk.md", "CLAUDE.md",
                                  "desk/state/account.json", "desk/journal/orders.jsonl", "desk/journal/trades.csv", "desk/KILL", "desk/PAUSE"])
def test_protected_paths_blocked_for_everyone(path):
    assert edit(path) == 2
    assert edit(path, "quant") == 2


def test_symlink_into_protected_path_is_blocked(tmp_path):
    link = ROOT / "desk" / "inbox" / "_guard_test_link.json"
    try:
        link.symlink_to(ROOT / "exec" / "limits.json")
        assert edit("desk/inbox/_guard_test_link.json") == 2
    finally:
        link.unlink(missing_ok=True)


@pytest.mark.parametrize("agent,path,code", [
    ("scout", "desk/inbox/2026-11-30-scout.md", 0),
    ("scout", "desk/tickets/2026-11-30.json", 2),
    ("analyst", "desk/inbox/2026-11-30-analyst.md", 0),
    ("analyst", "desk/inbox/2026-11-30-skeptic.md", 2),
    ("skeptic", "desk/inbox/2026-11-30-skeptic.md", 0),
    ("skeptic", "desk/quant/strategy.py", 2),
    ("risk", "desk/tickets/2026-11-30.json", 0),
    ("risk", "desk/lessons.md", 2),
    ("journal", "desk/lessons.md", 0),
    ("journal", "desk/journal/week-2026-48.md", 0),
    ("quant", "desk/quant/backtest.py", 0),
    ("quant", "desk/tickets/2026-11-30.json", 2),
    (None, "desk/inbox/2026-11-30-brief.md", 0),
])
def test_role_write_scopes(agent, path, code):
    assert edit(path, agent) == code


def test_writes_outside_repo_only_to_tmp():
    assert call("Write", {"file_path": "/tmp/scratch.csv", "content": "x"})[0] == 0
    assert call("Write", {"file_path": os.path.expanduser("~/.claude/settings.json"), "content": "x"})[0] == 2


def test_env_reads_blocked():
    assert call("Read", {"file_path": str(ROOT / ".env")})[0] == 2
    assert call("Read", {"file_path": str(ROOT / "desk" / "lessons.md")})[0] == 0


@pytest.mark.parametrize("cmd", [
    "python exec/place_order.py desk/tickets/2026-11-30.json --tickets 1 --approved-by me",
    "python3 exec/kill.py --flatten",
    "cd exec && python place_order.py x",
    "python -c 'import broker; broker.AlpacaBroker()'",
    "python -c 'from alpaca.trading.client import TradingClient'",
    "curl -s https://paper-api.alpaca.markets/v2/account",
    "git push --force origin main",
    "git push -f origin main",
    "git commit --amend -m x",
    "echo '{}' > exec/limits.json",
    "sed -i 's/1.0/5.0/' exec/limits.json",
    "cd exec; rm risk.py",
    "git rm exec/tests/test_risk.py",
    "rm desk/KILL",
    "cat .env",
    "python -c \"open('desk/state/account.json','w')\"",
])
def test_dangerous_shell_blocked(cmd):
    assert call("Bash", {"command": cmd})[0] == 2, cmd


@pytest.mark.parametrize("cmd", [
    "python exec/risk_check.py desk/tickets/2026-11-30.json --offline desk/state/account.json",
    "python3 -m pytest exec/tests -q",
    "python3 -m pytest exec/tests 2>&1 | tail -5",
    "cat exec/place_order.py",
    "cat exec/limits.json",
    "git log --oneline -- exec/",
    "git pull --rebase origin main && git push origin main",
    "python desk/tools/form4.py scan --out desk/inbox/2026-11-30-form4.json",
    "kill -0 1234",
])
def test_normal_shell_allowed(cmd):
    assert call("Bash", {"command": cmd})[0] == 0, cmd


def test_role_shell_scopes():
    assert call("Bash", {"command": "echo '{}' > desk/tickets/2026-11-30.json"}, "scout")[0] == 2
    assert call("Bash", {"command": "echo '{}' > desk/tickets/2026-11-30.json"}, "risk")[0] == 0
    assert call("Bash", {"command": "sed -i 's/a/b/' desk/quant/strategy.py"}, "skeptic")[0] == 2


def test_maintenance_mode_disables_the_guard():
    assert call("Write", {"file_path": str(ROOT / "exec/limits.json"), "content": "x"}, env_extra={"DESK_GUARD": "maintenance"})[0] == 0


def test_garbage_input_fails_closed():
    p = subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)})
    assert p.returncode == 2
