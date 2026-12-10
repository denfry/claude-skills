"""Summarize what the Stop hook has measured: tokens, cache hit rate and waste over time.

    python stats.py              # last 7 days
    python stats.py 30           # or --days 30
    python stats.py 0            # everything recorded

Reads ~/.claude/state/token-efficiency/metrics.jsonl. Records written before the
timestamp field existed only count toward --days 0.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _state  # noqa: E402

WASTE_LABELS = {"reread": "re-reads", "blind_read": "blind whole-file reads",
                "recheck": "re-checks"}


def _fmt(n: float) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(int(n))


def _duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def load(path: Path, days: int) -> tuple[list[dict], int]:
    """Records inside the window, plus how many undated (pre-0.5.0) ones were left out."""
    cutoff = time.time() - days * 86400 if days > 0 else None
    records, undated = [], 0
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return [], 0
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if cutoff is not None and not rec.get("ts"):
            undated += 1
            continue
        if cutoff is not None and float(rec["ts"]) < cutoff:
            continue
        records.append(rec)
    return records, undated


def summarize(records: list[dict], days: int, undated: int = 0) -> str:
    window = f"last {days} days" if days > 0 else "all recorded history"
    note = (f"\n  note      {undated} older records carry no timestamp and are only counted "
            "with 0 (all history)") if undated else ""
    tasks = [r["task"] for r in records if isinstance(r.get("task"), dict)]
    if not tasks:
        return (f"Token-efficiency: no completed tasks recorded ({window}). Metrics are "
                "written by the Stop hook after each task." + note)

    sessions = {r.get("session") for r in records}
    total_in = sum(t.get("input", 0) + t.get("cache_read", 0) + t.get("cache_write", 0)
                   for t in tasks)
    cached = sum(t.get("cache_read", 0) for t in tasks)
    out = sum(t.get("output", 0) for t in tasks)

    def med(key):
        values = [t.get(key) for t in tasks if isinstance(t.get(key), (int, float))]
        return statistics.median(values) if values else 0

    med_in = statistics.median(
        t.get("input", 0) + t.get("cache_read", 0) + t.get("cache_write", 0) for t in tasks)

    # Waste counters are cumulative per session, so the last record of each session holds
    # that session's total.
    last_per_session = {}
    for r in records:
        last_per_session[r.get("session")] = r.get("waste") or {}
    waste = {k: sum(int(w.get(k, 0)) for w in last_per_session.values()) for k in WASTE_LABELS}
    wasteful = sum(1 for w in last_per_session.values() if any(int(v) for v in w.values()))

    lines = [
        f"Token-efficiency — {window}: {len(tasks)} tasks in {len(sessions)} sessions",
        f"  tokens    in {_fmt(total_in)} ({round(100 * cached / total_in) if total_in else 0}% "
        f"cached) · out {_fmt(out)}",
        f"  per task  median in {_fmt(med_in)} · out {_fmt(med('output'))} · "
        f"{med('tool_calls'):g} tool calls · {_duration(med('seconds'))}",
    ]
    if any(waste.values()):
        detail = " · ".join(f"{n} {WASTE_LABELS[k]}" for k, n in waste.items() if n)
        lines.append(f"  waste     {detail} (in {wasteful} of {len(last_per_session)} sessions)")
    else:
        lines.append("  waste     none flagged")
    if total_in and cached / total_in < 0.7:
        lines.append("  tip       cache hit rate under 70%: long idle gaps or frequently changing "
                     "early context (CLAUDE.md, MCP servers) are re-billed at full price")
    return "\n".join(lines) + note


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("days_pos", nargs="?", type=int, metavar="DAYS",
                        help="window in days (0 = everything); same as --days")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--file", type=Path, default=_state.METRICS_FILE)
    args = parser.parse_args()
    # Windows pipes default to the ANSI codepage; the reader (Claude Code, a test) expects UTF-8.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    days = args.days_pos if args.days_pos is not None else args.days
    records, undated = load(args.file, days)
    print(summarize(records, days, undated))
    return 0


if __name__ == "__main__":
    sys.exit(main())
