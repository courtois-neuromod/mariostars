"""Hand-written documentation of the mariostars events, rendered into the dataset README.

The reference itself is ``reference.md``, next to this file.
"""

import os.path as op

#: Why a vocabulary entry produces no row in the dataset. Entries absent from here that
#: have zero rows are reported as "never occurred". Keep this honest: "not implemented"
#: means the pipeline has no detector for it.
NOT_EMITTED = {
    "PlayerDamaged": "legacy variables without contact signals",
    "PlayerDied/Enemy": "legacy variables without contact signals",
    "PlayerDied/Timeout": "implemented (the timer reads 0 when the death routine "
                          "starts); no subject ran out of time in this dataset",
    "EnemyAttack/{enemy_type}": "not implemented (no verified RAM signal)",
    "ProjectileOnScreen/{projectile_type}": "implemented for Bowser's flames (id "
                                            "0x15); the dataset has no castle level, so "
                                            "no slot ever holds one",
    "CheckpointReached": "deliberately not emitted: `HalfwayPage` is written at a "
                         "death past the midpoint, not at the crossing",
    "LevelRestarted": "not applicable: an SMB1 repetition spans all its lives, and "
                      "each restart is a `Screen/LevelIntro` row",
    "Action/Start": "never pressed",
    "Action/Select": "never pressed",
}


#: How each event is read from the RAM and how it was validated, in Markdown. Embedded in
#: code/annotations/README.md.
with open(op.join(op.dirname(__file__), "reference.md")) as _handle:
    REFERENCE = _handle.read()

#: Specific to this port; ``reference.md`` is shared with the mario dataset.
REFERENCE = REFERENCE.rstrip("\n") + """

### Scanner sync pulses

The `.bk2` files record `L` presses that are the scanner's sync pulses, not the player's:
the task assigned the scanner's sync key to the SNES `L` button. They produce no row.
"""


def _coin_tally_table() -> str:
    """``code/savestate_coin_tally.tsv`` as a Markdown table."""
    path = op.join(op.dirname(__file__), "..", "savestate_coin_tally.tsv")
    with open(path) as handle:
        rows = [line.rstrip("\n").split("\t") for line in handle if not line.startswith("#")]
    lines = ["| Level | Tally in the savestate | Coins to the extra life |", "|---|---|---|"]
    lines += [f"| {level} | {tally} | {left} |" for level, tally, left in rows[1:]]
    return "\n".join(lines)


REFERENCE += """
### Extra lives and the coin tally of the savestates

The game gives an extra life when its coin tally (`player_coins`) reaches 100. The counter
on screen (`coins`) starts at 0 in every savestate; the tally does not: each savestate
carries the tally of the play it was saved from. A life that comes from that tally while
the counter on screen has not reached 100 is the savestate's, not the player's: it has no
`LifeGained` row. It is in `lives`, and the player can use it. `LifeGained` rows are 1-up
mushrooms, chains of defeats and the hundredth coin of the counter on screen (92 mushrooms,
3 chains and no hundredth coin in the dataset).

""" + _coin_tally_table() + "\n"
