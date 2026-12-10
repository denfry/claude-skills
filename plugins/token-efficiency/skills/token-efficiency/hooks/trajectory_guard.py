"""PostToolUse hook: turn the tool-use rules in SKILL.md §4 into measured feedback.

Advice in a skill body is a suggestion; this observes the trajectory and says something
only when a concrete, checkable waste pattern just happened:

  re-read      the same file range was already read this session and hasn't changed
  edit-recheck a file was read right after this turn's own successful edit to it
  blind-read   a large file was read whole with no search performed first
  recheck      a build/test command that already ran this session was run again

It stays quiet otherwise, and caps itself so the guard never becomes the bloat.

Env:
  TOKEN_EFFICIENCY_OFF=1        disable entirely
  TOKEN_EFFICIENCY_MAX_WARN=N   cap warnings per session (default 12)
"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _state  # noqa: E402

WHOLE_FILE = 10**9
BLIND_READ_LINES = 200  # below this, reading a file whole is cheaper than searching it

# Only commands whose reruns are genuinely redundant — not `git status`, which is cheap
# and whose answer legitimately changes between calls.
VERIFICATION_CMD = re.compile(
    r"\b(pytest|jest|vitest|mocha|tsc|mypy|ruff|eslint|"
    r"cargo\s+(test|build|check|clippy)|go\s+(test|build|vet)|"
    r"npm\s+(test|run\s+(test|build|lint|typecheck))|"
    r"pnpm\s+(test|build|lint)|yarn\s+(test|build|lint)|"
    r"make(\s|$)|gradlew?\s|mvn\s|dotnet\s+(test|build))",
    re.IGNORECASE,
)


def _normalize(cmd: str) -> str:
    return " ".join(str(cmd).split())


def _response_lines(event: dict) -> int:
    """Lines a Read returned. Claude Code reports {"type": "text", "file": {"numLines": ...}}."""
    resp = event.get("tool_response")
    if isinstance(resp, dict):
        file = resp.get("file")
        if isinstance(file, dict):
            try:
                return int(file.get("numLines") or 0) or str(file.get("content", "")).count("\n")
            except (TypeError, ValueError):
                return str(file.get("content", "")).count("\n")
        return str(resp.get("text", "")).count("\n")
    return str(resp or "").count("\n")


def _edited_path(tool_input: dict) -> str:
    return str(tool_input.get("file_path") or tool_input.get("notebook_path") or "").replace("\\", "/")


def _check_read(event: dict, state: dict, turn: int, prompt_id: str):
    tool_input = event.get("tool_input") or {}
    path = str(tool_input.get("file_path") or "").replace("\\", "/")
    if not path:
        return None

    offset = tool_input.get("offset")
    limit = tool_input.get("limit")
    start = int(offset) if offset else 1
    end = start + int(limit) - 1 if limit else WHOLE_FILE

    edited_in = state["edited"].get(path)
    if edited_in and edited_in == prompt_id:
        state["waste"]["recheck"] += 1
        return (
            f"Efficiency: you edited {path} earlier in this same turn and are now reading it "
            "back. A successful edit would have errored if it hadn't landed — re-read only "
            "when something downstream of the change needs checking (SKILL.md §4)."
        )

    prior = state["reads"].get(path, [])
    for p_start, p_end, p_turn in prior:
        if p_start <= end and start <= p_end:
            state["waste"]["reread"] += 1
            span = "the whole file" if p_end >= WHOLE_FILE else f"lines {p_start}-{p_end}"
            state["reads"][path] = prior + [[start, end, turn]]
            return (
                f"Efficiency: {path} — you already read {span} at turn {p_turn} and it hasn't "
                "changed since. Use what's already in context rather than re-reading it "
                "(SKILL.md §4)."
            )

    state["reads"][path] = prior + [[start, end, turn]]

    if end >= WHOLE_FILE and state.get("searches", 0) == 0:
        lines = _response_lines(event)
        if lines >= BLIND_READ_LINES:
            state["waste"]["blind_read"] += 1
            return (
                f"Efficiency: read {path} whole (~{lines} lines) with no search first. When you "
                "are looking for a specific symbol or section, Grep/Glob to the line range and "
                "read that range — a full read spends the attention budget on lines you won't "
                "use (SKILL.md §4, §5)."
            )
    return None


def _check_bash(event: dict, state: dict, turn: int):
    cmd = _normalize((event.get("tool_input") or {}).get("command", ""))
    if not cmd or not VERIFICATION_CMD.search(cmd):
        return None
    seen = state["commands"].get(cmd)
    state["commands"][cmd] = seen if seen else turn
    if seen is None:
        return None
    state["waste"]["recheck"] += 1
    return (
        f"Efficiency: `{cmd[:80]}` already ran at turn {seen}. Re-run a check only when it "
        "failed, is flaky, or something it depends on changed — a rerun after a clean pass "
        "adds no evidence (SKILL.md §4)."
    )


def main() -> None:
    if _state.disabled():
        return

    event = _state.read_event()
    tool = event.get("tool_name", "")
    session_id = event.get("session_id", "unknown")
    prompt_id = event.get("prompt_id", "")

    state = _state.load(session_id)
    turn = int(state.get("turn", 0))
    message = None

    if tool in ("Grep", "Glob"):
        state["searches"] = int(state.get("searches", 0)) + 1
    elif tool == "Read":
        message = _check_read(event, state, turn, prompt_id)
    elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = _edited_path(event.get("tool_input") or {})
        if path:
            state["edited"][path] = prompt_id
            state["reads"].pop(path, None)  # content changed; a later read is legitimate
    elif tool == "Bash":
        message = _check_bash(event, state, turn)

    try:
        max_warn = max(0, int(os.environ.get("TOKEN_EFFICIENCY_MAX_WARN", "12")))
    except ValueError:
        max_warn = 12

    if message and state.get("warnings_emitted", 0) >= max_warn:
        message = None
    if message:
        state["warnings_emitted"] = int(state.get("warnings_emitted", 0)) + 1

    _state.save(session_id, state)

    if message:
        _state.emit_context("PostToolUse", message)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
