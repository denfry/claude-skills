"""End-to-end tests for the token-efficiency hooks.

Each hook runs as a subprocess with a real Claude Code payload on stdin, exactly as the
harness invokes it, against a throwaway HOME so no real state or settings are touched.
Payload shapes follow https://code.claude.com/docs/en/hooks and real transcripts.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = (Path(__file__).resolve().parent.parent / "plugins" / "token-efficiency" / "skills"
         / "token-efficiency" / "hooks")


@pytest.fixture
def home(tmp_path):
    return tmp_path


def run_hook(home: Path, script: str, payload: dict, *args, env=None) -> dict | None:
    environ = {k: v for k, v in os.environ.items() if not k.startswith("TOKEN_EFFICIENCY_")}
    environ.update(HOME=str(home), USERPROFILE=str(home), **(env or {}))
    proc = subprocess.run(
        [sys.executable, str(HOOKS / script), *args],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=environ,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr.decode()
    out = proc.stdout.decode("utf-8").strip()
    return json.loads(out) if out else None


def context_of(output: dict | None) -> str:
    return ((output or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


def prompt(home, text, session="s1", prompt_id="p1"):
    return run_hook(home, "efficiency_core.py", {
        "session_id": session, "hook_event_name": "UserPromptSubmit",
        "prompt": text, "prompt_id": prompt_id,
    })


def tool(home, name, tool_input, tool_response=None, session="s1", prompt_id="p1"):
    return run_hook(home, "trajectory_guard.py", {
        "session_id": session, "hook_event_name": "PostToolUse", "prompt_id": prompt_id,
        "tool_name": name, "tool_input": tool_input, "tool_response": tool_response or {},
    })


def read_response(path, num_lines, start=1, total=None):
    """The shape Claude Code passes for a successful Read."""
    return {"type": "text", "file": {
        "filePath": path, "content": "x\n" * num_lines, "numLines": num_lines,
        "startLine": start, "totalLines": total or num_lines,
    }}


def state_of(home, session="s1") -> dict:
    return json.loads((home / ".claude" / "state" / "token-efficiency" / f"{session}.json")
                      .read_text(encoding="utf-8"))


# ------------------------------------------------------------------ efficiency_core

def test_first_turn_injects_full_contract(home):
    ctx = context_of(prompt(home, "rename this variable"))
    assert "TOKEN-EFFICIENCY CONTRACT" in ctx


def test_depth_request_is_read_from_prompt_field(home):
    ctx = context_of(prompt(home, "Explain the config wiring in detail, step by step"))
    assert "asked for depth" in ctx


@pytest.mark.parametrize("text", [
    "объясни подробно, как это работает",
    "erkläre das bitte ausführlich",
    "詳しく説明してください",
])
def test_depth_request_non_english(home, text):
    assert "asked for depth" in context_of(prompt(home, text))


def test_short_reminder_between_refreshes(home):
    prompt(home, "one")
    ctx = context_of(prompt(home, "two"))
    assert ctx and "TOKEN-EFFICIENCY CONTRACT" not in ctx


def test_disabled_env_is_silent(home):
    out = run_hook(home, "efficiency_core.py", {"session_id": "s1", "prompt": "hi"},
                   env={"TOKEN_EFFICIENCY_OFF": "1"})
    assert out is None


def test_malformed_payload_never_breaks_the_session(home):
    environ = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    for script in ("efficiency_core.py", "trajectory_guard.py", "session_report.py",
                   "context_budget.py"):
        proc = subprocess.run([sys.executable, str(HOOKS / script)], input=b"{not json",
                              capture_output=True, env=environ, timeout=30)
        assert proc.returncode == 0, script


# ------------------------------------------------------------------ trajectory_guard

def test_reread_of_unchanged_range_warns(home):
    prompt(home, "go")
    assert tool(home, "Read", {"file_path": "/r/a.py", "offset": 10, "limit": 20},
                read_response("/r/a.py", 20, 10)) is None
    ctx = context_of(tool(home, "Read", {"file_path": "/r/a.py", "offset": 15, "limit": 5},
                          read_response("/r/a.py", 5, 15)))
    assert "already read lines 10-29" in ctx


def test_disjoint_ranges_are_silent(home):
    prompt(home, "go")
    tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10})
    assert tool(home, "Read", {"file_path": "/r/a.py", "offset": 50, "limit": 10}) is None


def test_blind_read_uses_read_tool_response_shape(home):
    prompt(home, "go")
    ctx = context_of(tool(home, "Read", {"file_path": "/r/big.py"},
                          read_response("/r/big.py", 900)))
    assert "read /r/big.py whole (~900 lines)" in ctx


def test_whole_read_after_search_is_silent(home):
    prompt(home, "go")
    tool(home, "Grep", {"pattern": "foo"})
    assert tool(home, "Read", {"file_path": "/r/big.py"}, read_response("/r/big.py", 900)) is None


def test_small_whole_read_is_silent(home):
    prompt(home, "go")
    assert tool(home, "Read", {"file_path": "/r/s.py"}, read_response("/r/s.py", 40)) is None


def test_edit_clears_read_record_and_readback_same_turn_warns(home):
    prompt(home, "go")
    tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10})
    tool(home, "Edit", {"file_path": "/r/a.py", "old_string": "a", "new_string": "b"})
    ctx = context_of(tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10}))
    assert "edited /r/a.py earlier in this same turn" in ctx


def test_read_after_edit_in_earlier_turn_is_silent(home):
    prompt(home, "go", prompt_id="p1")
    tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10}, prompt_id="p1")
    tool(home, "Edit", {"file_path": "/r/a.py"}, prompt_id="p1")
    prompt(home, "next", prompt_id="p2")
    assert tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10},
                prompt_id="p2") is None


def test_notebook_edit_uses_notebook_path(home):
    prompt(home, "go")
    tool(home, "Read", {"file_path": "/r/n.ipynb", "offset": 1, "limit": 10})
    tool(home, "NotebookEdit", {"notebook_path": "/r/n.ipynb", "new_source": "x"},
         prompt_id="p0")
    assert "/r/n.ipynb" not in state_of(home)["reads"]


def test_rerun_of_test_command_warns_but_git_status_does_not(home):
    prompt(home, "go")
    assert tool(home, "Bash", {"command": "python -m pytest -q"}) is None
    assert "already ran" in context_of(tool(home, "Bash", {"command": "python  -m pytest -q"}))
    tool(home, "Bash", {"command": "git status"})
    assert tool(home, "Bash", {"command": "git status"}) is None


def test_warning_cap(home):
    prompt(home, "go")
    env = {"TOKEN_EFFICIENCY_MAX_WARN": "1"}
    for _ in range(3):
        run_hook(home, "trajectory_guard.py", {
            "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "pytest"}},
            env=env)
    assert state_of(home)["warnings_emitted"] == 1


def test_compaction_forgets_reads(home):
    prompt(home, "go")
    tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10})
    tool(home, "Bash", {"command": "pytest"})
    run_hook(home, "context_budget.py", {"session_id": "s1", "hook_event_name": "SessionStart",
                                         "source": "compact"})
    assert tool(home, "Read", {"file_path": "/r/a.py", "offset": 1, "limit": 10}) is None
    assert tool(home, "Bash", {"command": "pytest"}) is None


# ------------------------------------------------------------------ session_report

def _write_transcript(path: Path):
    lines = [
        {"type": "user", "timestamp": "2026-01-01T10:00:00Z",
         "message": {"content": "do the thing"}},
        {"type": "assistant", "timestamp": "2026-01-01T10:00:30Z", "message": {
            "id": "m1", "usage": {"input_tokens": 100, "cache_read_input_tokens": 900,
                                  "cache_creation_input_tokens": 0, "output_tokens": 50},
            "content": [{"type": "tool_use", "id": "t1", "name": "Read"}]}},
        {"type": "user", "timestamp": "2026-01-01T10:00:31Z",
         "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}},
        {"type": "assistant", "timestamp": "2026-01-01T10:01:05Z", "message": {
            "id": "m2", "usage": {"input_tokens": 10, "cache_read_input_tokens": 990,
                                  "cache_creation_input_tokens": 0, "output_tokens": 70},
            "content": [{"type": "text", "text": "done"}]}},
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")


def test_task_report_is_system_message(home):
    transcript = home / "t.jsonl"
    _write_transcript(transcript)
    out = run_hook(home, "session_report.py", {"session_id": "s1", "hook_event_name": "Stop",
                                               "transcript_path": str(transcript)})
    msg = out["systemMessage"]
    assert "1m05s" in msg and "in 2.0k (94% cached)" in msg and "1 tool calls / 2 turns" in msg


def test_waste_report_is_deferred_to_next_prompt_not_forced_into_a_new_turn(home):
    """Stop additionalContext makes Claude keep working — an extra full-context turn.

    The accumulated-waste notice must ride along with the next UserPromptSubmit instead.
    """
    prompt(home, "go")
    for _ in range(3):
        tool(home, "Bash", {"command": "pytest"})
    out = run_hook(home, "session_report.py", {"session_id": "s1", "hook_event_name": "Stop"},
                   env={"TOKEN_EFFICIENCY_REPORT_AT": "2"})
    assert "hookSpecificOutput" not in (out or {})
    assert "decision" not in (out or {})

    ctx = context_of(prompt(home, "next task"))
    assert "Trajectory check" in ctx and "re-verification" in ctx
    # delivered once
    assert "Trajectory check" not in context_of(prompt(home, "and another"))


# ------------------------------------------------------------------ install

def test_install_is_additive_idempotent_and_reversible(home):
    settings = home / "settings.json"
    foreign = {"type": "command", "command": "echo other"}
    settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [foreign]}]}, "x": 1}))

    for _ in range(2):
        subprocess.run([sys.executable, str(HOOKS / "install.py"), "--settings", str(settings)],
                       check=True, capture_output=True)
    data = json.loads(settings.read_text())
    assert data["x"] == 1
    assert len(data["hooks"]["Stop"]) == 2
    assert len(data["hooks"]["UserPromptSubmit"]) == 1

    subprocess.run([sys.executable, str(HOOKS / "install.py"), "--settings", str(settings),
                    "--uninstall"], check=True, capture_output=True)
    data = json.loads(settings.read_text())
    assert data["hooks"] == {"Stop": [{"hooks": [foreign]}]}


def test_install_refuses_when_plugin_is_enabled(home):
    settings = home / "settings.json"
    settings.write_text(json.dumps({"enabledPlugins": {"token-efficiency@denfry-skills": True}}))
    proc = subprocess.run([sys.executable, str(HOOKS / "install.py"), "--settings", str(settings)],
                          capture_output=True, text=True)
    assert proc.returncode == 1 and "plugin is enabled" in proc.stdout
    assert "hooks" not in json.loads(settings.read_text())


# ------------------------------------------------------------------ plugin packaging

PLUGIN = HOOKS.parent.parent.parent


def test_plugin_hooks_reference_existing_scripts():
    config = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    scripts = set()
    for entries in config["hooks"].values():
        for entry in entries:
            for h in entry["hooks"]:
                assert "${CLAUDE_PLUGIN_ROOT}/skills/token-efficiency/hooks/run.sh" in h["command"]
                scripts.add(h["command"].rsplit(" ", 1)[1])
    assert scripts == {"context_budget.py", "efficiency_core.py", "trajectory_guard.py",
                       "session_report.py"}
    assert all((HOOKS / s).is_file() for s in scripts)


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_launcher_finds_python_and_runs_hook(home):
    environ = {k: v for k, v in os.environ.items() if not k.startswith("TOKEN_EFFICIENCY_")}
    environ.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_PLUGIN_DATA=str(home / "data"))
    payload = json.dumps({"session_id": "s1", "prompt": "hi"}).encode()
    for _ in range(2):  # second run goes through the cached interpreter path
        proc = subprocess.run(["sh", str(HOOKS / "run.sh"), "efficiency_core.py"],
                              input=payload, capture_output=True, env=environ, timeout=30)
        assert proc.returncode == 0, proc.stderr
        assert "token-efficiency" in context_of(json.loads(proc.stdout)).lower()
    assert (home / "data" / "python-path").read_text().strip()


# ------------------------------------------------------------------ stats

def test_stats_summarizes_recent_tasks_and_session_waste(home):
    now = __import__("time").time()
    task = {"seconds": 80, "turns": 3, "tool_calls": 4, "input": 1000, "cache_read": 9000,
            "cache_write": 0, "output": 500}
    records = [
        {"ts": now - 3600, "session": "a", "task": task, "waste": {"reread": 1}},
        {"ts": now - 60, "session": "a", "task": task, "waste": {"reread": 2, "recheck": 1}},
        {"ts": now - 60, "session": "b", "task": task, "waste": {}},
        {"ts": now - 40 * 86400, "session": "old", "task": task, "waste": {"reread": 50}},
        {"session": "legacy", "task": task, "waste": {}},
    ]
    metrics = home / "m.jsonl"
    metrics.write_text("\n".join(json.dumps(r) for r in records) + "\nnot json\n")
    out = subprocess.run([sys.executable, str(HOOKS / "stats.py"), "--file", str(metrics)],
                         capture_output=True, text=True, encoding="utf-8").stdout
    assert "3 tasks in 2 sessions" in out
    assert "in 30.0k (90% cached)" in out
    assert "2 re-reads · 1 re-checks (in 1 of 2 sessions)" in out
    assert "1m20s" in out
    assert "1 older records carry no timestamp" in out
    everything = subprocess.run([sys.executable, str(HOOKS / "stats.py"), "--file", str(metrics),
                                 "--days", "0"], capture_output=True, text=True,
                                encoding="utf-8").stdout
    assert "5 tasks in 4 sessions" in everything


def test_stats_with_no_metrics(home):
    out = subprocess.run([sys.executable, str(HOOKS / "stats.py"), "--file",
                          str(home / "missing.jsonl")], capture_output=True, text=True).stdout
    assert "no completed tasks" in out


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_launcher_passes_arguments(home):
    proc = subprocess.run(["sh", str(HOOKS / "run.sh"), "stats.py", "3", "--file",
                           str(home / "none.jsonl")],
                          capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, CLAUDE_PLUGIN_DATA=str(home)))
    assert "last 3 days" in proc.stdout


# ------------------------------------------------------------------ plugin options

def test_plugin_option_sets_refresh_and_env_overrides_it(home):
    opt = {"CLAUDE_PLUGIN_OPTION_REFRESH_EVERY": "2"}
    payload = {"session_id": "s1", "prompt": "x"}
    run_hook(home, "efficiency_core.py", payload, env=opt)
    second = context_of(run_hook(home, "efficiency_core.py", payload, env=opt))
    assert "TOKEN-EFFICIENCY CONTRACT" in second  # turn 2 is a refresh turn with N=2

    run_hook(home, "efficiency_core.py", {"session_id": "s2", "prompt": "x"},
             env={**opt, "TOKEN_EFFICIENCY_REFRESH": "50"})
    second = context_of(run_hook(home, "efficiency_core.py", {"session_id": "s2", "prompt": "x"},
                                 env={**opt, "TOKEN_EFFICIENCY_REFRESH": "50"}))
    assert "TOKEN-EFFICIENCY CONTRACT" not in second


def test_plugin_option_disables_task_report(home):
    transcript = home / "t.jsonl"
    _write_transcript(transcript)
    out = run_hook(home, "session_report.py",
                   {"session_id": "s1", "transcript_path": str(transcript)},
                   env={"CLAUDE_PLUGIN_OPTION_TASK_REPORT": "false"})
    assert out is None


def test_plugin_options_match_manifest():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    declared = set(manifest["userConfig"])
    source = "".join(p.read_text(encoding="utf-8") for p in HOOKS.glob("*.py"))
    used = set(__import__("re").findall(r'_option\(\s*"[A-Z_]+",\s*"([a-z_]+)"', source))
    assert used == declared
