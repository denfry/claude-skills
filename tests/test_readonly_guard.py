"""Tests for the readonly-guard PreToolUse hook.

The config mirrors a real deployment: a SCADA cloud that is read through a wrapper
script and whose API uses POST even for reads (so method rules alone cannot protect it),
a second telemetry API with a strict GET allowlist, an MCP server whose write tool must
never run, and credential files that must never be opened.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "readonly-guard"
GUARD = PLUGIN / "scripts" / "guard.py"

CONFIG = {
    "version": 1,
    "systems": [
        {
            "name": "SCADA cloud",
            "why": "a write can stop pumps on live sites",
            "hosts": ["api.scada.example", "web.scada.example"],
            "clients": ["node tools/scada/scada.mjs"],
            "direct": "deny",
            "deny_paths": ["parameters/write-*", "write-template*", "device-management/*",
                           "modbus/*", "event/create", "event/delete", "mark-as-read"],
            "scan_code": True,
        },
        {
            "name": "Telemetry hub",
            "hosts": ["iot.example.net"],
            "allow_methods": ["GET"],
            "allow_paths": ["v1.2/device", "v1.1/device/*", "v1.1/telemetry"],
        },
    ],
    "deny_tools": [{"tool": "mcp__onec__onec_write", "why": "production accounting data"},
                   {"tool": "mcp__onec__*_delete", "action": "ask"}],
    "protect_files": ["tools/*/.env", ".env"],
    "deny_patterns": [{"regex": r"Ref=\\?\"?(?!demo_base)\w", "why": "only the demo 1C base",
                       "tools": ["Bash", "PowerShell", "mcp__*"]}],
}


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "readonly-guard.json").write_text(json.dumps(CONFIG))
    home = tmp_path / "home"
    home.mkdir()
    return tmp_path


def run(project: Path, tool: str, tool_input: dict, config_text: str | None = None):
    if config_text is not None:
        (project / ".claude" / "readonly-guard.json").write_text(config_text)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project),
               HOME=str(project / "home"), USERPROFILE=str(project / "home"))
    payload = {"session_id": "s", "hook_event_name": "PreToolUse", "cwd": str(project),
               "tool_name": tool, "tool_input": tool_input}
    proc = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload).encode(),
                          capture_output=True, env=env, timeout=30)
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout.decode("utf-8").strip()
    if not out:
        return None, ""
    decision = json.loads(out)["hookSpecificOutput"]
    return decision["permissionDecision"], decision["permissionDecisionReason"]


def bash(project, command):
    return run(project, "Bash", {"command": command})


# ------------------------------------------------------------------ systems

def test_reads_through_the_wrapper_are_allowed(project):
    assert bash(project, "node tools/scada/scada.mjs last-data 4512") == (None, "")


def test_forbidden_operation_through_the_wrapper_is_denied(project):
    action, reason = bash(project, "node tools/scada/scada.mjs parameters/write-data 4512 1")
    assert action == "deny"
    assert "parameters/write-data" in reason and "stop pumps" in reason


def test_direct_access_bypassing_the_wrapper_is_denied(project):
    action, reason = bash(project, "curl -s -X POST https://api.scada.example/v1/device/index")
    assert action == "deny" and "node tools/scada/scada.mjs" in reason


def test_direct_access_from_any_tool_is_denied(project):
    action, _ = run(project, "mcp__browser__navigate", {"url": "https://web.scada.example/"})
    assert action == "deny"
    action, _ = run(project, "WebFetch", {"url": "https://api.scada.example/v1/x"})
    assert action == "deny"


def test_deny_paths_match_wherever_the_api_mounts_them(project):
    action, _ = bash(project, "node tools/scada/scada.mjs /v1/device-management/reboot 7")
    assert action == "deny"
    action, _ = bash(project, "cd web && node tools/scada/scada.mjs mark-as-read 1")
    assert action == "deny"


def test_unrelated_commands_mentioning_forbidden_words_are_fine(project):
    assert bash(project, "grep -rn 'parameters/write-' src/")[0] is None
    assert bash(project, "git log --oneline -5")[0] is None


def test_method_allowlist(project):
    assert bash(project, "curl https://iot.example.net/v1.1/telemetry?id=3")[0] is None
    action, reason = bash(project, "curl -d '{}' https://iot.example.net/v1.1/telemetry")
    assert action == "deny" and "POST" in reason
    action, _ = run(project, "PowerShell", {
        "command": "Invoke-RestMethod -Method Put -Uri https://iot.example.net/v1.2/device"})
    assert action == "deny"


def test_path_allowlist(project):
    assert bash(project, "curl https://iot.example.net/v1.1/device/77")[0] is None
    action, reason = bash(project, "curl https://iot.example.net/v1.1/device/77/attributes/shared")
    assert action == "deny" and "allowlist" in reason
    assert bash(project, "curl https://iot.example.net/v1.2/device/9")[0] == "deny"


def test_scan_code_blocks_writing_a_call_to_a_forbidden_endpoint(project):
    action, _ = run(project, "Write", {"file_path": str(project / "src" / "pump.ts"),
                                       "content": "await api.post('/v1/parameters/write-data', x)"})
    assert action == "deny"
    action, _ = run(project, "Edit", {"file_path": "src/a.ts", "old_string": "a",
                                      "new_string": "call('modbus/write-register')"})
    assert action == "deny"


def test_scan_code_ignores_documentation(project):
    assert run(project, "Edit", {"file_path": "CLAUDE.md", "old_string": "a",
                                 "new_string": "Never call parameters/write-*"})[0] is None


# ------------------------------------------------------------------ tools, files, patterns

def test_denied_mcp_tool(project):
    action, reason = run(project, "mcp__onec__onec_write", {"object": "x"})
    assert action == "deny" and "production accounting data" in reason
    assert run(project, "mcp__onec__onec_query", {"query": "SELECT 1"})[0] is None


def test_ask_action(project):
    action, _ = run(project, "mcp__onec__doc_delete", {"id": 1})
    assert action == "ask"


@pytest.mark.parametrize("tool,tool_input", [
    ("Read", {"file_path": "tools/scada/.env"}),
    ("Read", {"file_path": "C:/elsewhere/.env"}),
    ("Bash", {"command": "cat tools/scada/.env"}),
    ("Bash", {"command": "grep KEY tools/mts/.env | head"}),
    ("PowerShell", {"command": "Get-Content .env"}),
    ("Edit", {"file_path": "tools/scada/.env", "old_string": "a", "new_string": "b"}),
])
def test_protected_files(project, tool, tool_input):
    assert run(project, tool, tool_input)[0] == "deny"


def test_similar_file_names_are_not_protected(project):
    assert run(project, "Read", {"file_path": "tools/scada/.env.example"})[0] is None


def test_deny_pattern_with_lookahead(project):
    assert bash(project, 'python one_c.py --conn "Ref=\\"demo_base\\""')[0] is None
    assert bash(project, 'python one_c.py --conn "Ref=\\"prod_base\\""')[0] == "deny"
    # pattern limited to shell and MCP tools: editing docs about it is fine
    assert run(project, "Write", {"file_path": "notes.txt", "content": 'Ref="prod"'})[0] is None


# ------------------------------------------------------------------ robustness

def test_no_config_means_no_opinion(tmp_path):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), HOME=str(tmp_path),
               USERPROFILE=str(tmp_path))
    proc = subprocess.run([sys.executable, str(GUARD)], capture_output=True, env=env,
                          input=json.dumps({"tool_name": "Bash",
                                            "tool_input": {"command": "rm -rf x"}}).encode())
    assert proc.stdout == b""


def test_broken_config_fails_closed_but_lets_you_fix_it(project):
    action, reason = run(project, "Bash", {"command": "ls"}, config_text="{not json")
    assert action == "deny" and "config is broken" in reason
    assert run(project, "Read", {"file_path": ".claude/readonly-guard.json"})[0] is None
    assert run(project, "Edit", {"file_path": ".claude/readonly-guard.json",
                                 "old_string": "a", "new_string": "b"})[0] == "ask"
    assert run(project, "Read", {"file_path": ".env"})[0] == "deny"  # secrets stay shut


@pytest.mark.parametrize("config,message", [
    ({"systems": [{"name": "x"}]}, "at least one of hosts, clients"),
    ({"systems": [{"name": "x", "hosts": ["h"], "direct": "deny"}]}, "needs clients"),
    ({"systemz": []}, "unknown key"),
    ({"deny_patterns": [{"regex": "("}]}, "bad regex"),
    ({"systems": [{"name": "x", "hosts": ["h"], "action": "maybe"}]}, "action"),
])
def test_config_validation(project, config, message):
    _, reason = run(project, "Bash", {"command": "ls"}, config_text=json.dumps(config))
    assert message in reason


def test_user_level_config_is_merged(project):
    (project / "home" / ".claude").mkdir()
    (project / "home" / ".claude" / "readonly-guard.json").write_text(
        json.dumps({"deny_tools": ["mcp__mail__send"]}))
    assert run(project, "mcp__mail__send", {})[0] == "deny"
    assert run(project, "mcp__onec__onec_write", {})[0] == "deny"


def test_cli_check_and_explain(project):
    env = dict(os.environ, HOME=str(project / "home"), USERPROFILE=str(project / "home"))
    out = subprocess.run([sys.executable, str(GUARD), "--project", str(project), "--check",
                          "curl -X DELETE https://iot.example.net/v1.2/device"],
                         capture_output=True, text=True, encoding="utf-8", env=env)
    assert out.returncode == 2 and out.stdout.startswith("deny:")
    out = subprocess.run([sys.executable, str(GUARD), "--project", str(project), "--explain"],
                         capture_output=True, text=True, encoding="utf-8", env=env)
    assert "system SCADA cloud" in out.stdout and "protect_files" in out.stdout


@pytest.mark.parametrize("name", sorted(p.name for p in (PLUGIN / "examples").glob("*.json")))
def test_shipped_examples_are_valid(tmp_path, name):
    (tmp_path / ".claude").mkdir()
    shutil.copy(PLUGIN / "examples" / name, tmp_path / ".claude" / "readonly-guard.json")
    out = subprocess.run([sys.executable, str(GUARD), "--project", str(tmp_path), "--explain"],
                         capture_output=True, text=True, encoding="utf-8",
                         env=dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path)))
    assert out.returncode == 0, out.stdout


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_launcher_runs_guard(project):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project),
               HOME=str(project / "home"), USERPROFILE=str(project / "home"))
    payload = json.dumps({"tool_name": "mcp__onec__onec_write", "tool_input": {}}).encode()
    proc = subprocess.run(["sh", str(PLUGIN / "scripts" / "guard.sh")], input=payload,
                          capture_output=True, env=env, timeout=30)
    assert json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_launcher_fails_closed_without_python(project):
    sh_dir = str(Path(shutil.which("sh")).parent)
    env = {"PATH": sh_dir, "CLAUDE_PROJECT_DIR": str(project),
           "CLAUDE_PLUGIN_DATA": str(project / "nodata"), "HOME": str(project / "home")}
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    proc = subprocess.run(["sh", str(PLUGIN / "scripts" / "guard.sh")], input=b"{}",
                          capture_output=True, env=env, timeout=30)
    if b"python" in subprocess.run(["sh", "-c", "command -v python3 python py"],
                                   capture_output=True, env=env).stdout:
        pytest.skip("a Python interpreter lives next to sh on this machine")
    assert b'"deny"' in proc.stdout


# ------------------------------------------------------------------ bypass regressions

@pytest.mark.parametrize("command", [
    "node tools/scada/scada.mjs last-data 1; curl -X POST https://api.scada.example/v1/x",
    "node tools/scada/scada.mjs last-data 1 && curl https://api.scada.example/v1/x",
    "echo $(curl https://api.scada.example/v1/x) node tools/scada/scada.mjs",
    "curl https://api.scada.example/v1/x # node tools/scada/scada.mjs",
])
def test_client_in_one_segment_does_not_vouch_for_another(project, command):
    assert bash(project, command)[0] == "deny"


def test_client_with_env_prefix_still_counts(project):
    assert bash(project, "TZ=UTC node tools/scada/scada.mjs last-data 1")[0] is None


@pytest.mark.parametrize("command", [
    "curl -sXPOST https://iot.example.net/v1.1/telemetry",
    "curl -sX POST https://iot.example.net/v1.1/telemetry",
    "curl -sd x=1 https://iot.example.net/v1.1/telemetry",
    "curl --request=DELETE https://iot.example.net/v1.1/telemetry",
    "curl -T f https://iot.example.net/v1.1/telemetry",
    "python -c \"import requests; requests.post('https://iot.example.net/v1.1/telemetry')\"",
])
def test_method_cannot_be_disguised(project, command):
    assert bash(project, command)[0] == "deny"


def test_get_with_clustered_flags_is_still_allowed(project):
    assert bash(project, "curl -sSL https://iot.example.net/v1.1/telemetry")[0] is None


@pytest.mark.parametrize("command", [
    "curl iot.example.net/v1.1/device/7/attributes/shared",
    "curl https://iot.example.net/v1.1/device/7/../7/attributes/shared",
    "curl https://iot.example.net/v1.1/device/7/%61ttributes/shared",
    "curl https://iot.example.net./v1.1/device/7/attributes/shared",
])
def test_url_normalisation(project, command):
    assert bash(project, command)[0] == "deny"


def test_encoded_forbidden_path_through_client(project):
    assert bash(project, "node tools/scada/scada.mjs parameters/%77rite-data 1")[0] == "deny"


@pytest.mark.parametrize("tool,tool_input", [
    ("Grep", {"pattern": "KEY", "path": "tools"}),
    ("Grep", {"pattern": "KEY"}),
    ("Grep", {"pattern": "KEY", "glob": "*.env"}),
    ("Bash", {"command": "cat tools/*/.en?"}),
    ("Bash", {"command": "cat tools/scada/.e\"\"nv"}),
])
def test_protected_file_reach(project, tool, tool_input):
    (project / "tools" / "scada").mkdir(parents=True)
    (project / "tools" / "scada" / ".env").write_text("KEY=1")
    assert run(project, tool, tool_input)[0] == "deny"


def test_grep_that_excludes_protected_files_is_fine(project):
    (project / "tools" / "scada").mkdir(parents=True)
    (project / "tools" / "scada" / ".env").write_text("KEY=1")
    (project / "src").mkdir()
    assert run(project, "Grep", {"pattern": "KEY", "path": "src"})[0] is None
    assert run(project, "Grep", {"pattern": "KEY", "glob": "*.ts"})[0] is None


@pytest.mark.parametrize("tool,tool_input", [
    ("Write", {"file_path": ".claude/readonly-guard.json", "content": "{}"}),
    ("Edit", {"file_path": "C:/Users/x/.claude/settings.json", "old_string": "a",
              "new_string": "b"}),
    ("Bash", {"command": "rm .claude/readonly-guard.json"}),
    ("Bash", {"command": "sed -i s/true/false/ ~/.claude/settings.json"}),
    ("Edit", {"file_path": str(PLUGIN / "scripts" / "guard.py"), "old_string": "a",
              "new_string": "b"}),
])
def test_guard_cannot_be_switched_off_silently(project, tool, tool_input):
    assert run(project, tool, tool_input)[0] in ("ask", "deny")


def test_self_test_commands_are_not_treated_as_tampering(project):
    cmd = f'python "{GUARD}" --check "curl https://iot.example.net/v1.2/device"'
    assert bash(project, cmd.replace('"', ""))[0] is None
    assert bash(project, f"python {GUARD} --explain > .claude/readonly-guard.json")[0] == "ask"


# ------------------------------------------------------------------ second-round regressions

@pytest.mark.parametrize("command", [
    "node tools/scada/scada.mjs last-data 1 & curl https://api.scada.example/v1/x",
    "{ curl https://api.scada.example/v1/x; } && node tools/scada/scada.mjs last-data 1",
])
def test_more_command_boundaries(project, command):
    assert bash(project, command)[0] == "deny"


def test_method_is_read_from_the_command_word_not_a_mention(project):
    # 'curl' only mentioned, the real call is python: method unverifiable -> deny
    cmd = "python -c \"import requests; requests.put('https://iot.example.net/v1.1/telemetry')\" # curl"
    assert bash(project, cmd)[0] == "deny"
    assert bash(project, "curl -K opts.txt https://iot.example.net/v1.1/telemetry")[0] == "deny"
    assert bash(project, "/usr/bin/curl -s https://iot.example.net/v1.1/telemetry")[0] is None


@pytest.mark.parametrize("command", [
    f"python {GUARD} --check x\nrm .claude/readonly-guard.json",
    f"python {GUARD} --explain; rm .claude/readonly-guard.json",
])
def test_self_test_exemption_is_exact(project, command):
    assert bash(project, command)[0] in ("ask", "deny")


def test_quoted_config_name_is_still_seen(project):
    assert bash(project, "rm .claude/'readonly'-guard.json")[0] in ("ask", "deny")


def test_broken_config_still_guards_grep(project):
    (project / ".env").write_text("K=1")
    action, _ = run(project, "Grep", {"pattern": "K"}, config_text="{broken")
    assert action == "deny"


# ------------------------------------------------------------------ third-round regressions

@pytest.mark.parametrize("command", [
    'curl "https://iot.example.net/v1.1/telemetry;" -X POST',
    "curl 'https://iot.example.net/v1.1/telemetry&x' --request PUT",
    "curl -sK cfg https://iot.example.net/v1.1/telemetry",
    "CURL_HOME=/tmp/x curl https://iot.example.net/v1.1/telemetry",
])
def test_quote_aware_segments_and_curl_config(project, command):
    assert bash(project, command)[0] == "deny"


def test_self_test_needs_a_bare_interpreter(project):
    assert bash(project, f"/tmp/evil/python {GUARD} --explain .claude/readonly-guard.json")[0] \
        in ("ask", "deny")


def test_unverifiable_glob_does_not_mask_a_real_hit(project):
    many = project / "many"
    many.mkdir()
    for i in range(600):
        (many / f"f{i}.txt").write_text("x")
    (project / "tools" / "scada").mkdir(parents=True)
    (project / "tools" / "scada" / ".env").write_text("K=1")
    assert bash(project, "cat many/* tools/scada/.env")[0] == "deny"
    assert bash(project, "cat many/*")[0] == "ask"


# ------------------------------------------------------------------ fourth-round regressions

@pytest.mark.parametrize("command", [
    'curl -s https://iot.example.net/v1.1/telemetry # "\ncurl -X POST https://iot.example.net/v1.1/telemetry',
    'echo "$(curl -X POST https://iot.example.net/v1.1/telemetry)"',
    'echo "`curl -d x https://iot.example.net/v1.1/telemetry`"',
    "export CURL_HOME=/tmp/x; curl https://iot.example.net/v1.1/telemetry",
    "curl --config=/tmp/c https://iot.example.net/v1.1/telemetry",
])
def test_comments_substitutions_and_hidden_options(project, command):
    assert bash(project, command)[0] == "deny"


def test_plain_reads_still_pass_under_both_readings(project):
    assert bash(project, 'curl -s "https://iot.example.net/v1.1/telemetry?a=1"')[0] is None
    assert bash(project, "node tools/scada/scada.mjs last-data 4512 --json")[0] is None


@pytest.mark.parametrize("command", [
    "declare -x CURL_HOME=/tmp/x; curl https://iot.example.net/v1.1/telemetry",
    "printf -v CURL_HOME /tmp/x; curl https://iot.example.net/v1.1/telemetry",
    "$env:USERPROFILE='C:/x'; curl.exe https://iot.example.net/v1.1/telemetry",
    "source env.sh && curl https://iot.example.net/v1.1/telemetry",
    "ni env:CURL_HOME -Value C:/x; curl.exe https://iot.example.net/v1.1/telemetry",
    "X+=1; HOME+=/x curl https://iot.example.net/v1.1/telemetry",
])
def test_environment_changes_make_the_method_unverifiable(project, command):
    assert bash(project, command)[0] == "deny"
