"""Builds the small leaderboard the bot posts after a time is added."""
from .parse import fmt_cs


def _short(name, n=18):
    return name if len(name) <= n else name[: n - 1] + "…"


def mini_board(board, name, cs, track_name, vehicle_name, overall_rank=None, window=3):
    """board: [(name, cs)] fastest first, already including the new time. Shows a few rows either side."""
    low = name.lower()
    idx = next((i for i, (n, c) in enumerate(board) if n.lower() == low and c == cs), None)
    if idx is None:
        idx = next((i for i, (n, c) in enumerate(board) if n.lower() == low), 0)
    total = len(board)
    lo, hi = max(0, idx - window), min(total, idx + window + 1)
    lead = board[0][1]
    rows = []
    for i in range(lo, hi):
        n, c = board[i]
        gap = "" if i == 0 else "+%.2f" % ((c - lead) / 100)
        mark = ">" if i == idx else " "
        rows.append("%s%3d  %-18s %9s  %7s" % (mark, i + 1, _short(n), fmt_cs(c), gap))
    head = "%s · %s" % (track_name, vehicle_name) if vehicle_name else track_name
    out = "**%s** — #%d of %d\n```\n%s\n```" % (head, idx + 1, total, "\n".join(rows))
    if overall_rank:
        out += "\nAcross all vehicles on this track (each driver's best time in any vehicle): **%s** is #%d of %d drivers." % ((name,) + tuple(overall_rank))
    return out
