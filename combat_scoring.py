"""combat_scoring.py — derived stats over a parsed combat_log (the merged
combat_events + death_records timeline app.py builds for /api/combat/log).

Pure functions over already-structured records, not raw journal dicts —
testable independently of parsing, same split as mining_scoring.py is from
mining_events.py.
"""
from __future__ import annotations


def bounty_earnings(log: list[dict]) -> int:
    return sum(r.get("total_reward") or 0 for r in log if r.get("kind") == "bounty")


def combat_bond_earnings(log: list[dict]) -> int:
    return sum(r.get("reward") or 0 for r in log if r.get("kind") == "combat_bond")


def kill_death_ratio(log: list[dict]) -> dict:
    """'Kills' = Bounty + PVPKill events, the only two events the journal
    fires per kill you're credited for — an NPC kill with no bounty (e.g.
    already-wanted-to-someone-else) is not separately logged, so this is a
    floor, not an exact lifetime kill count."""
    kills = sum(1 for r in log if r.get("kind") in ("bounty", "pvp_kill"))
    deaths = sum(1 for r in log if r.get("kind") == "died")
    return {
        "kills": kills,
        "deaths": deaths,
        "ratio": (kills / deaths) if deaths else None,
    }


def interdiction_summary(log: list[dict]) -> dict:
    """The journal has no 'you escaped' event — only Interdicted (you're the
    target) records whether you *submitted*, not whether you got away after
    refusing. So 'as_target' reports a submit rate, not a win/loss record;
    'as_attacker' can report a real success rate, since Interdiction directly
    carries Success."""
    attacker = [r for r in log if r.get("kind") == "interdiction"]
    target = [r for r in log if r.get("kind") == "interdicted"]
    attacker_successes = sum(1 for r in attacker if r.get("success"))
    target_submitted = sum(1 for r in target if r.get("submitted"))
    return {
        "as_attacker": {
            "attempts": len(attacker),
            "successes": attacker_successes,
            "rate": (attacker_successes / len(attacker)) if attacker else None,
        },
        "as_target": {
            "times_interdicted": len(target),
            "submitted": target_submitted,
            "submit_rate": (target_submitted / len(target)) if target else None,
        },
    }


def summary(log: list[dict]) -> dict:
    return {
        "bounty_earnings": bounty_earnings(log),
        "combat_bond_earnings": combat_bond_earnings(log),
        "kd": kill_death_ratio(log),
        "interdictions": interdiction_summary(log),
    }


def cqc_summary(ranks: dict | None, rank_progress: dict | None, statistics: dict | None) -> dict:
    """CQC has no per-match journal event at all — confirmed against the
    journal manual and a live journal with real CQC play logged: only a
    lifetime rank (Rank/Progress) and a lifetime Statistics.CQC block ever
    get written. So unlike the rest of Combat, this can only ever be a
    snapshot, never a history — same caveat the app already applies to
    Statistics-derived numbers elsewhere."""
    ranks = ranks or {}
    rank_progress = rank_progress or {}
    cqc_stats = (statistics or {}).get("CQC") or {}
    return {
        "rank": ranks.get("CQC"),
        "rank_progress_pct": rank_progress.get("CQC"),
        "kills": cqc_stats.get("CQC_Kills"),
        "kd": cqc_stats.get("CQC_KD"),
        "wl": cqc_stats.get("CQC_WL"),
        "credits_earned": cqc_stats.get("CQC_Credits_Earned"),
        "time_played_s": cqc_stats.get("CQC_Time_Played"),
    }
