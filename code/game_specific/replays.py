"""The Super Mario All-Stars parts of the replay pipeline (:mod:`videogames_utils.replays`): the
game's own ``_summary.json`` fields and the protocol phase.

The counts of ``SUMMARY_COUNTS`` are numbers of rows of the repetition's events, so the
summary and the events cannot disagree on them. ``LivesLost`` is read from the life counter
and ``StarsCollected`` from the star timer.
"""

from __future__ import annotations

import numpy as np

from .generator import FRAME_RATE


def _find_flag_frame(repetition_variables):
    """Find the frame when flag was hit (player_action_state becomes 4).
    
    State 4 corresponds to sliding down the flagpole.
    Returns None if no flag hit was detected.
    """
    player_states = repetition_variables.get("player_action_state", [])
    for i, state in enumerate(player_states):
        if state == 4:
            return i
    return None


def distance_traveled(repvars):
    """How far into the level the player got, in pixels: the farthest position of the
    screen's left edge, from where it was on the first frame, up to the flagpole when the
    level is cleared (the walk to the castle is not the player's). After a death the level
    restarts further back, so this is not where the repetition ended.

    The mario dataset reads the whole repetition: see ``code/replays/README.md``."""
    if "scroll_x_high" not in repvars or "scroll_x_low" not in repvars:
        return None
    flag_frame = _find_flag_frame(repvars)
    stop = len(repvars["scroll_x_low"]) if flag_frame is None else flag_frame + 1
    scroll = [256 * page + x for page, x in
              zip(repvars["scroll_x_high"][:stop], repvars["scroll_x_low"][:stop])]
    return max(scroll) - scroll[0] if scroll else None


def count_star_power_activations(repetition_variables):
    """Count times star power was activated (star_timer goes from 0 to >0).

    Uses star_timer rather than star_power_timer, whose shipped SNES address holds
    unrelated bytes (see videogames_utils.events.generators.smb1).
    """
    try:
        if "star_timer" not in repetition_variables:
            return None
        
        timer = repetition_variables["star_timer"]
        activations = 0
        
        for idx in range(1, len(timer)):
            if timer[idx - 1] == 0 and timer[idx] > 0:
                activations += 1
        
        return activations
    except (KeyError, IndexError):
        return None


def _safe_get_first(variables, key):
    """Safely get first element of a variable, returns None if unavailable."""
    try:
        return variables[key][0]
    except (KeyError, IndexError):
        return None


def _safe_get_last(variables, key):
    """Safely get last element of a variable, returns None if unavailable."""
    try:
        return variables[key][-1]
    except (KeyError, IndexError):
        return None


def _safe_diff(variables, key):
    """Safely compute difference between first and last elements, returns None if unavailable."""
    first = _safe_get_first(variables, key)
    last = _safe_get_last(variables, key)
    if first is not None and last is not None:
        return last - first
    return None


def _get_final_timer(repetition_variables):
    """Get the timer value at completion (flag hit) as a combined integer (e.g., 285 for 2:85).
    
    Uses time_hundreds, time_tens, and time_units variables.
    Note: time_units is scaled by 1000, so divide by 1000 to get actual ones digit.
    
    The timer value is captured at the moment of flag hit (when coins_added_to_counter
    becomes non-zero), since the timer quickly counts down to 0 after level completion.
    If no flag hit is detected, returns the timer at the last frame.
    """
    try:
        time_h = repetition_variables.get("time_hundreds", [])
        time_t = repetition_variables.get("time_tens", [])
        time_u = repetition_variables.get("time_units", [])
        coins_added = repetition_variables.get("coins_added_to_counter", [])
        
        if not time_h or not time_t or not time_u:
            return None
        
        # Find the frame when flag was hit
        flag_frame = _find_flag_frame(repetition_variables)
        
        # Use flag frame if found, otherwise use last frame
        idx = flag_frame if flag_frame is not None else -1
        
        hundreds = time_h[idx]
        tens = time_t[idx]
        ones = time_u[idx] // 1000  # time_units is scaled by 1000
        
        return hundreds * 100 + tens * 10 + ones
    except:
        return None


#: The form rows, and the value of ``FinalForm`` for each.
FORM_ROWS = {"PlayerState/Small": "small", "PlayerState/Super": "super",
             "PlayerState/Fire": "fire"}


def final_form(events):
    """The player's form at the end of the repetition: the last of its form rows
    (``PlayerState/Small``, ``Super`` or ``Fire``).

    ``player_status`` on the last frame is not the form the player ended with: the game
    resets it to 0 while a Super or Fire Mario drops into a pit, and on a death. The form
    rows end where the player leaves the picture or dies."""
    if not len(events):
        return None
    rows = events[events["trial_type"].astype(str).isin(tuple(FORM_ROWS))]
    if not len(rows):
        return None
    last = rows.loc[rows["frame_start"].astype(int).idxmax(), "trial_type"]
    return FORM_ROWS[str(last)]


#: Count field of the summary -> the rows it counts (a name ending with ``/`` is a family),
#: in the order the fields are written. ``validation.py`` checks each count against the
#: rows of the events file.
SUMMARY_COUNTS = {
    # Hits that cost a power-up or a life. A fall or a timeout is not a hit.
    "HitsTaken": ("PlayerDamaged", "PlayerDied/Enemy",
                  "PlayerDamaged/", "PlayerDied/Enemy/"),
    # Enemies defeated, whatever the method.
    "EnemiesDefeated": ("EnemyDefeated/",),
    # Stomps on an enemy: those that defeat it and those that leave it in play (a Koopa or
    # a Buzzy Beetle into its shell, a moving shell stopped, the wings of a Koopa removed).
    "EnemiesStomped": ("EnemyDefeated/Stomp/", "EnemyHit/"),
    # Coins collected.
    "CoinsCollected": ("ItemCollected/Coin",),
    # Mushrooms, fire flowers and stars. A 1-Up grants a life and is counted separately.
    "PowerupsCollected": ("ItemCollected/Mushroom", "ItemCollected/FireFlower",
                          "ItemCollected/Star", "ItemCollected/Powerup"),
    "BricksSmashed": ("BlockSmashed",),
}


def count_rows(events, *prefixes) -> int:
    """Rows of the repetition's events whose type is, or starts with, one of ``prefixes``
    (a prefix ends with ``/``)."""
    if not len(events):
        return 0
    types = events["trial_type"].astype(str)
    exact = tuple(p for p in prefixes if not p.endswith("/"))
    families = tuple(p for p in prefixes if p.endswith("/"))
    return int((types.isin(exact) | (types.str.startswith(families) if families else False)).sum())


def lives_lost(lives) -> int:
    """Lives lost during the repetition: the decrements of the life counter. A 1-up does
    not cancel a death. Each ``PlayerDied/*`` event is followed by one decrement, unless
    the recording stops before the game takes the life (one repetition, which ends during
    a fall)."""
    return sum(1 for before, after in zip(lives, lives[1:]) if after < before)


def summary(repvars: dict, events) -> dict:
    """The game's fields of a repetition's ``_summary.json``."""
    try:
        duration = len(repvars["score"]) / FRAME_RATE
    except KeyError:
        duration = None
    distance = distance_traveled(repvars)
    flag_frame = _find_flag_frame(repvars)
    # Use gameplay duration (up to flag hit) for speed calculation
    gameplay_duration = (flag_frame + 1) / FRAME_RATE if flag_frame is not None else duration
    average_speed = None
    if distance is not None and gameplay_duration is not None and gameplay_duration > 0:
        average_speed = distance / gameplay_duration
    lives = repvars.get("lives")
    counts = {field: count_rows(events, *names) for field, names in SUMMARY_COUNTS.items()}
    bricks = counts.pop("BricksSmashed")    # written after StarsCollected
    return {
        "ScoreGained": _safe_diff(repvars, "score"),
        "LivesLost": lives_lost(lives) if lives else None,
        **counts,
        "StarsCollected": count_star_power_activations(repvars),
        "BricksSmashed": bricks,
        "DistanceTraveled": distance,
        "AverageSpeed": round(average_speed, 2) if average_speed else None,
        "FinalTimer": _get_final_timer(repvars),
        "FinalForm": final_form(events),
    }


def phases(repetitions):
    """Practice only: levels in pseudo-random order, one repetition each."""
    return np.full(len(repetitions), "practice", dtype=object)
