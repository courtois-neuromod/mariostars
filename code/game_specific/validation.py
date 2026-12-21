"""Checks specific to Super Mario All-Stars' Super Mario Bros. (SNES), run on every
repetition after the shared ones.

Like the shared checks, each one recomputes its quantity straight from
``_variables.json`` rather than calling the generator. The summary counts are compared
with the rows of the events file.
"""

from __future__ import annotations

import collections

from .replays import SUMMARY_COUNTS, count_rows

#: Shortest title card observed (86 frames on the NES, 79 on the SNES); the black screen
#: between areas is 24 frames on the NES and the task-1 stretch of a pipe 35-42 frames on
#: the SNES, so a length threshold separates the two by a different route than the
#: generator's "at the start or after a death" rule.
INTRO_MIN_FRAMES = 60


def check_repetition(events, repvars, summary, path, report) -> None:
    """SMB1 title cards, recounted by length rather than by context: the task-1
    stretches long enough to be the card."""
    counts = collections.Counter(events["trial_type"].astype(str))
    series = [(int(v) // 100) % 100 == 1 for v in repvars.get("reset", [])]
    long_runs = 0
    run = 0
    for v in series + [False]:
        if v:
            run += 1
        else:
            long_runs += run >= INTRO_MIN_FRAMES
            run = 0
    intros = counts.get("Screen/LevelIntro", 0)
    if intros != long_runs:
        report.add("V1", "Screen/LevelIntro count disagrees with the title-card "
                         "stretches", path,
                   f"{long_runs} stretch(es) >= {INTRO_MIN_FRAMES} frames, "
                   f"{intros} LevelIntro rows", "warning")

    _check_summary_counts(events, repvars, summary, path, report)
    _check_hit_recovery(events, repvars, path, report)
    _check_lives(events, repvars, path, report)


def _check_hit_recovery(events, repvars, path, report) -> None:
    """One HitRecovery row per stretch of the injury timer that starts at 8, each on the
    frame of a PlayerDamaged row. (The timer also runs, from 4, during a pipe entry.)"""
    timer = repvars.get("injury_timer")
    if not timer:
        return
    starts = [f for f in range(len(timer))
              if timer[f] == 8 and (f == 0 or timer[f - 1] == 0)]
    types = events["trial_type"].astype(str)
    rows = sorted(events.loc[types == "PlayerState/HitRecovery", "frame_start"].astype(int))
    if rows != starts:
        report.add("V1", "PlayerState/HitRecovery rows disagree with injury_timer", path,
                   f"{len(starts)} stretches start at 8, {len(rows)} rows")
    hits = set(events.loc[(types == "PlayerDamaged") | types.str.startswith("PlayerDamaged/"), "frame_start"].astype(int))
    orphans = [f for f in rows if f not in hits]
    if orphans:
        report.add("V1", "PlayerState/HitRecovery without a PlayerDamaged row", path,
                   f"{len(orphans)} row(s), first on frame {orphans[0]}")


def _check_lives(events, repvars, path, report) -> None:
    """One LifeGained row per increase of ``lives``, except those that come with a wrap of
    the coin tally (``player_coins``) while the counter on screen (``coins``) goes on."""
    lives, tally, shown = (repvars.get(k) for k in ("lives", "player_coins", "coins"))
    if not lives:
        return
    expected = 0
    for f in range(1, len(lives)):
        if lives[f] > lives[f - 1]:
            from_tally = bool(tally and shown and tally[f] < tally[f - 1]
                              and shown[f] >= shown[f - 1])
            expected += not from_tally
    rows = int((events["trial_type"].astype(str) == "LifeGained").sum())
    if expected != rows:
        report.add("V1", "LifeGained disagrees with the lives counter", path,
                   f"{expected} lives gained in play, {rows} rows", "warning")


def _check_summary_counts(events, repvars, summary, path, report) -> None:
    """Each count of the summary (``replays.SUMMARY_COUNTS``) is the number of its rows in
    the events file, and the coin rows are the steps of the game's coin counter (+1, or
    -99 when it passes 100)."""
    types = events["trial_type"].astype(str)
    for field, names in SUMMARY_COUNTS.items():
        if not summary or field not in summary:
            continue
        rows = count_rows(events, *names)
        if summary[field] != rows:
            report.add("V1", f"{field} disagrees with its rows", path,
                       f"summary {summary[field]}, {rows} rows of {' + '.join(names)}")
    coins = repvars.get("player_coins")
    if coins:
        steps = sum(1 for a, b in zip(coins, coins[1:]) if b > a or b - a <= -99)
        rows = int((types == "ItemCollected/Coin").sum())
        if steps != rows:
            report.add("V1", "ItemCollected/Coin rows disagree with the coin counter", path,
                       f"{steps} steps of `player_coins`, {rows} rows")
