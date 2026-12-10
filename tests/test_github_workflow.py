"""Tests for github-workflow: the text linter and the attribution hook."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugins" / "github-workflow"
GHFLOW = ROOT / "scripts" / "ghflow.py"


def hook(command, cwd=None, env=None):
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or ".")}
    proc = subprocess.run([sys.executable, str(GHFLOW), "hook"], input=json.dumps(event),
                          capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, **(env or {})}, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["hookSpecificOutput"] if proc.stdout.strip() else None


def lint(text, kind="pr"):
    proc = subprocess.run([sys.executable, str(GHFLOW), "lint", "-", "--kind", kind],
                          input=text, capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, proc.stdout


@pytest.mark.parametrize("command", [
    'git commit -m "Fix parser\n\nCo-Authored-By: Claude <noreply@anthropic.com>"',
    'gh pr create --title x --body "Fixes #1\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)"',
    'gh issue comment 5 --body "Написано с помощью ChatGPT"',
    "git -c user.name=x commit -m 'x' -m 'Co-authored-by: GitHub Copilot <c@github.com>'",
])
def test_attribution_is_blocked(command):
    out = hook(command)
    assert out and out["permissionDecision"] == "deny"


def test_attribution_in_body_file_is_blocked(tmp_path):
    (tmp_path / "pr.md").write_text("Fixes #2\n\nGenerated with Claude Code\n", encoding="utf-8")
    assert hook("gh pr create --title t --body-file pr.md", cwd=tmp_path)["permissionDecision"] == "deny"
    (tmp_path / "msg.txt").write_text("Add x\n\nCo-Authored-By: Claude <a@b>\n", encoding="utf-8")
    assert hook("git commit -F msg.txt", cwd=tmp_path)


@pytest.mark.parametrize("command", [
    'git commit -m "Support Claude API model ids in the config loader"',
    'gh pr create --title "Fix export" --body "Fixes #4. Tested with pytest."',
    "echo 'Co-Authored-By: Claude' > notes.txt",
    "git log --grep 'Co-Authored-By: Claude'",
    'git commit -m "x" -m "Co-Authored-By: Ann Lee <ann@example.com>"',
])
def test_ordinary_commands_pass(command):
    assert hook(command) is None


def test_hook_can_be_switched_off():
    cmd = 'git commit -m "x\n\nCo-Authored-By: Claude <noreply@anthropic.com>"'
    assert hook(cmd, env={"CLAUDE_PLUGIN_OPTION_BLOCK_AI_ATTRIBUTION": "false"}) is None


def test_lint_finds_stock_phrasing_and_template_leftovers():
    code, out = lint("## Summary\nThis PR aims to leverage a robust, seamless approach.\n\n"
                     "## Testing\n\n## Notes\n[describe the change]\n")
    assert code == 0
    assert "stock phrases" in out and "heading with nothing" in out and "placeholder" in out
    code, out = lint("Данный PR направлен на комплексное улучшение. Стоит отметить, что всё работает.")
    assert "stock phrases" in out


def test_lint_clean_text_and_commit_rules():
    assert lint("Export kept only the first page's images because the cache key ignored "
                "the page index. Fixes #12.\n\n## How it was tested\npytest -q: 140 passed\n")[1] \
        .strip() == "ok"
    code, out = lint("Fixed the thing in the exporter module so that images work again now.", "commit")
    assert "period" in out
    code, _ = lint("x\n\nCo-Authored-By: Claude <noreply@anthropic.com>", "commit")
    assert code == 1


@pytest.mark.skipif(not shutil.which("sh"), reason="needs a POSIX shell")
def test_launcher_runs_the_hook():
    event = {"tool_name": "Bash", "tool_input": {"command": 'git commit -m "a\n\n🤖 Generated with Claude"'}}
    proc = subprocess.run(["sh", str(ROOT / "scripts" / "hook.sh")], input=json.dumps(event),
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert '"deny"' in proc.stdout


def test_user_config_key_matches_code():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    for key in manifest["userConfig"]:
        assert f"CLAUDE_PLUGIN_OPTION_{key.upper()}" in GHFLOW.read_text(encoding="utf-8")


def test_only_local_message_files_are_read(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("Generated with Claude Code", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    assert hook(f"gh pr create --body-file {outside.as_posix()}", cwd=work) is None
    assert hook("gh pr create --body-file //server/share/pr.md", cwd=work) is None
    assert hook("gh api repos/o/r/issues -F body=@x.md", cwd=work) is None
