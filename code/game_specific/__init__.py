"""What :mod:`videogames_utils.events` needs to know about
Super Mario All-Stars: Super Mario Bros. (SNES).

See :class:`videogames_utils.events.game.Game`.
"""

from videogames_utils.events.game import Game

from . import docs, generator, outcome, ram, replays, validation
from .vocabulary import TYPE_DESCRIPTIONS, VOCABULARY


GAME = Game(
    task="mariostars",
    name="Super Mario All-Stars: Super Mario Bros. (SNES)",
    game_id="SuperMarioAllStars-Snes",
    frame_rate=generator.FRAME_RATE,
    vocabulary=VOCABULARY,
    families={"SceneryOnScreen": {
        "Description": "The first frame a landmark comes into view.",
        "Qualifiers": ("landmark",),
    }},
    buttons=generator.BUTTON_ACTIONS,
    type_descriptions=TYPE_DESCRIPTIONS,
    generate=generator.generate,
    outcome=outcome.outcome,
    summary=replays.summary,
    phases=replays.phases,
    form_states=frozenset({"PlayerState/Small", "PlayerState/Super",
                           "PlayerState/Fire"}),
    form_var="player_status",
    # HitRecovery and LifeGained are checked in validation.py: this port also runs the
    # injury timer in a pipe, and gives lives from a coin tally the savestates carry.
    state_timers=(("star_timer", "PlayerState/Star"),),
    lives_var=None,
    coin_var="player_coins",
    check_repetition=validation.check_repetition,
    reference=docs.REFERENCE,
    not_emitted=docs.NOT_EMITTED,
    golden_sessions=[("sub-03", "ses-006")],
    ram_candidates=ram.SMAS_CANDIDATES,
    mislabelled=ram.MISLABELLED,
)
