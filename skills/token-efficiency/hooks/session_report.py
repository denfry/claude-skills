"""Stop hook: close the feedback loop on trajectory waste, and log metrics offline.

Every turn it appends a metrics line to state/token-efficiency/metrics.jsonl — free,
since a file write costs no tokens — which is what `evals/measure.py` reads.

It speaks into the conversation only when enough *new* waste has accumulated since the
last report to be worth the tokens of saying so. Silence is the normal case.

Env:
  TOKEN_EFFICIENCY_OFF=1          disable entirely
  TOKEN_EFFICIENCY_REPORT_AT=N    report once N new waste events accumulate (default 3)
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _state  # noqa: E402

LABELS = {
    "reread": "redundant re-read(s) of unchanged files",
    "blind_read": "whole-file read(s) with no search first",
    "recheck": "re-verification(s) of something already confirmed",
}


def main() -> None:
    if _state.disabled():
        return

    event = _state.read_event()
    session_id = event.get("session_id", "unknown")
    state = _state.load(session_id)

    waste = state.get("waste", {})
    total = sum(int(v) for v in waste.values())

    _state.append_metric(
        {
            "session": session_id,
            "turn": state.get("turn", 0),
            "searches": state.get("searches", 0),
            "files_read": len(state.get("reads", {})),
            "waste": waste,
            "waste_total": total,
        }
    )

    try:
        threshold = max(1, int(os.environ.get("TOKEN_EFFICIENCY_REPORT_AT", "3")))
    except ValueError:
        threshold = 3

    if total - int(state.get("reported_at", 0)) < threshold:
        return

    state["reported_at"] = total
    _state.save(session_id, state)

    detail = ", ".join(f"{n} {LABELS[k]}" for k, n in waste.items() if n and k in LABELS)
    _state.emit_context(
        "Stop",
        f"Trajectory check: this session has accumulated {detail}. That cost compounds across "
        "turns far more than any single long reply. For the rest of the session: search to a "
        "line range before reading, trust tools that succeeded, and re-run a check only when "
        "something it depends on changed (SKILL.md §4-§5). No need to reply to this.",
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
