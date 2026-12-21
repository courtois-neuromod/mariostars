"""Event generator for Super Mario Bros. in Super Mario All-Stars on the SNES
(``SuperMarioAllStars-Snes``).

The mario dataset has a twin of this generator for the NES original. The two games share
the object id table (the SMAS ``sprite_number_*`` values are the SMB1 ids) and the engine
states, and the two generators share their structure and most of their rules. They differ
in the variables that carry each signal (:class:`Port`) and in the rules that depend on
the variables each generator reads. Here: the vertical page of the objects, the coin tally of the
savestates and the injury timer of a pipe entry. There: the sound queues (bricks,
power-up pickups, timer warning), the off-screen bits of the enemies and the frame
counter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from videogames_utils.events import screens, tracking
from videogames_utils.events.emit import EventAccumulator
from videogames_utils.events.spans import clip, constant_runs, nonzero_runs

from . import ram
from .contacts import fireball_hit, hit_label

#: Enemy_State / sprite_state values an enemy takes when the player acts on it.
#: 0x04: stomped and staying where it is: a squashed Goomba, or a Koopa or Buzzy Beetle
#: withdrawn into its shell. 0x20 (EnemyStompedPts): stomped and dropping off the screen
#: (Bullet Bill, Lakitu, flying Cheep Cheep, Hammer Bro). 0x22: knocked off the screen by
#: anything else (star, shell, fireball, block bumped from below). 0x84 is a kicked shell
#: sliding and 0xC4 the same shell in the air: neither is a defeat.
STATE_SQUASHED = 0x04
STATE_STOMPED_OFF = 0x20
STATE_KNOCKED_OFF = 0x22
OFF_STATES = (STATE_STOMPED_OFF, STATE_KNOCKED_OFF)
#: The enemies a stomp sends into their shell instead of removing them: Green Koopa, the
#: Red Koopa a Red Paratroopa becomes, Buzzy Beetle, Red Koopa.
SHELL_IDS = frozenset({0x00, 0x01, 0x02, 0x03})
#: The enemies a block bumped from below knocks off; the others are stunned or turned.
BUMPED_OFF_IDS = frozenset({0x05, 0x06})
#: Bit 7 of the state: a shell that was kicked and is sliding or in the air.
STATE_KICKED_BIT = 0x80
#: Contact distances, in pixels, between the positions of two objects (each is the top
#: left corner of its sprite). Measured on every knocked-off defeat of the mario dataset;
#: the game logic is the same on this port.
#: A sliding shell and the enemy it hits: at most 24 px apart, 28 px in height.
SHELL_REACH = (24, 28)
#: A close enemy can still be hit by a fireball before Mario reaches it.
#: Use this proximity estimate only after testing for a matching explosion.
STAR_REACH = (20, 36)
#: An enemy standing on the block the player bumps: within 32 px of the player's column
#: and 16 to 64 px above the player's position (24 px for Small Mario, 37 px for Big
#: Mario on a brick; a Hammer Bro in mid-jump can be anywhere in the band).
BUMP_REACH = (32, 16, 64)
#: Points of the first enemy a sliding shell knocks off; each further one gives more.
#: Every other way of knocking an enemy off gives 100 (Goomba), 200 or 1,000 (Hammer Bro).
SHELL_CHAIN_POINTS = 500
HAMMER_BRO_ID, HAMMER_BRO_POINTS = 0x05, 1000
#: The points appear with the floating number, 5 frames after the defeat (0 to 8).
POINTS_DELAY = 8
#: A shell at rest -> the same shell once kicked: from inside its shell (0x04), or while
#: the enemy is coming back out of it (0x03).
KICKS = {0x04: 0x84, 0x03: 0x83}
#: Object id of a winged Koopa -> the id it takes when a stomp removes its wings.
WING_CLIPS = {0x0E: 0x00, 0x10: 0x00, 0x0F: 0x01}

#: PlayerStatus values and the PlayerState form row each gets.
FORM_NAMES = {0: "Small", 1: "Super", 2: "Fire"}

#: GameEngineSubroutine ($000E) values, from SMBDIS.ASM's dispatch table. This is the
#: game's own statement of what the player is doing, so it is preferred over inferring
#: events from counters that only move after an animation finishes.
#:
#: Super Mario All-Stars uses the same enumeration in `player_action_state` ($7E000F).
ENGINE_ENTRANCE_TIMER = 0
ENGINE_VINE_AUTOCLIMB = 1
ENGINE_SIDE_PIPE_ENTRY = 2
ENGINE_VERTICAL_PIPE_ENTRY = 3
ENGINE_FLAGPOLE_SLIDE = 4
ENGINE_END_LEVEL = 5
ENGINE_LOSE_LIFE = 6
ENGINE_ENTRANCE = 7
ENGINE_NORMAL_PLAY = 8
ENGINE_CHANGE_SIZE = 9
ENGINE_INJURY_BLINK = 10
ENGINE_DEATH = 11
ENGINE_FIRE_FLOWER = 12

#: Entering a pipe (either orientation).
PIPE_STATES = (ENGINE_SIDE_PIPE_ENTRY, ENGINE_VERTICAL_PIPE_ENTRY)

#: Engine states during which the game, not the player, moves things along: the area
#: entrance timer and black loading screen (0), the automatic vine climb (1), pipe entry
#: (2, 3) and the walk / drop into a new area (7). Verified on rendered frames: 0 is the
#: black screen (the "WORLD x-y" title card at a level start or after a life loss, ~24
#: frames of black between areas otherwise), 2 is Mario sinking into the pipe, 7 is Mario
#: emerging from it.
TRANSITION_STATES = (ENGINE_ENTRANCE_TIMER, ENGINE_VINE_AUTOCLIMB, ENGINE_SIDE_PIPE_ENTRY,
                     ENGINE_VERTICAL_PIPE_ENTRY, ENGINE_ENTRANCE)

#: The flagpole slide and the walk into the castle with the time bonus and fireworks.
LEVEL_END_STATES = (ENGINE_FLAGPOLE_SLIDE, ENGINE_END_LEVEL)

#: OperMode_Task value while the game engine runs; the other values (0 InitializeArea,
#: 1 ScreenRoutines, 2 SecondaryGameSetup) are the title card and area loading.
TASK_GAME_ROUTINES = 3
#: Frames from the title card that follows the "TIME UP" screen to the first frame of play.
TIME_UP_CARD_FRAMES = 165

#: Game timer value at which the "hurry up" warning fires.
TIMER_WARNING_VALUE = 100
#: Engine routines during which the game timer runs: from normal play on, except the
#: death routine (``RunGameTimer``).
TIMER_RUNNING_ROUTINES = (ENGINE_NORMAL_PLAY, ENGINE_CHANGE_SIZE, ENGINE_INJURY_BLINK,
                          ENGINE_FIRE_FLOWER)

#: Emulator frame rate, read from the core with ``retro.make(game).em.get_screen_rate()``.
FRAME_RATE = 60.098811862348


@dataclass
class Port:
    """Which RAM variables carry each signal. The mario twin has the same class with the
    variables of the NES game."""

    task: str
    n_slots: int
    #: variable name templates, formatted with the slot index
    type_var: str
    state_var: str
    #: the slot-in-use flag (the game's Enemy_Flag)
    flag_var: str
    #: per-slot position: page and X within the page
    page_var: Optional[str] = None
    x_var: Optional[str] = None
    #: left edge of the screen in the level: page and X within the page
    screen_page_var: Optional[str] = None
    screen_x_var: Optional[str] = None
    #: number of the level within its world, from 0
    level_var: Optional[str] = None
    #: scalar signals. ``player_status``, ``star_timer`` and ``injury_timer`` are entries
    #: of ``ram.SMAS_CANDIDATES``: the ``player_powerup`` / ``star_power_timer`` addresses
    #: of ``data.json`` hold unrelated bytes.
    powerup_var: str = "player_status"
    star_timer_var: str = "star_timer"
    injury_timer_var: str = "injury_timer"
    coins_var: str = "coins"
    lives_var: str = "lives"
    #: The variables holding the hundreds, tens and ones digits of the level timer.
    timer_digit_vars: Optional[tuple] = None
    engine_var: str = "player_state"
    #: Player_Y_HighPos: 1 while the player is in the picture, more once below it. It
    #: dates a fall exactly; a variables file without it falls back on the stopped timer.
    player_y_high_var: Optional[str] = None
    #: per-slot Y within the vertical page
    enemy_y_var: Optional[str] = None
    #: Points per unit of the score variable (10 on the NES, whose score field lacks the
    #: last digit).
    score_unit: int = 10
    #: The player's position: page and X within the page, and Y within the vertical page.
    player_page_var: str = "player_x_posHi"
    player_x_var: str = "player_x_posLo"
    player_y_var: str = "player_y_pos"
    #: Variable carrying OperMode_Task ($0772) and how to read it out: the engine variable
    #: idles at 8 while the title card is up, so the intro screen is invisible to it.
    task_var: Optional[str] = None
    task_decode: Optional[Callable[[int], int]] = None
    #: PowerUpType: 0 mushroom, 1 fire flower, 2 star, 3 1-up mushroom.
    powerup_type_var: str = "powerup_type"
    #: per-slot vertical page: 1 is the picture, 0 above it, 2 and more below.
    enemy_y_page_var: Optional[str] = None


def _smas_oper_mode_task(value: int) -> int:
    """OperMode_Task from the shipped mariostars ``reset`` variable.

    ``reset`` is declared as a 4-byte little-endian BCD read at $0771, so its decimal
    digits are the bytes $0771..$0774 two at a time: byte 1 is OperMode_Task ($0772). The
    values observed are exactly 100 / 1000100 / 1060100 (task 1, the title card),
    1000200 (task 2, one frame), 300 / 60300 (task 3, gameplay) and 0 / 1000000 (task 0,
    area initialisation), verified on rendered frames. Anything that does not decode to
    0-3 is treated as gameplay rather than guessed at.
    """
    task = (int(value) // 100) % 100
    return task if task <= TASK_GAME_ROUTINES else TASK_GAME_ROUTINES


SNES = Port(
    # Slots 0-8 hold enemies and scenery; slot 9 is the one the game keeps for the
    # power-up and the vine.
    task="mariostars", n_slots=10,
    type_var="sprite_number_{}", state_var="sprite_state_{}",
    flag_var="sprite_onscreen_flag_{}",
    page_var="sprite_pageloc_{}", x_var="sprite_x_{}",
    screen_page_var="scroll_x_high", screen_x_var="scroll_x_low", level_var="stage",
    enemy_y_var="sprite_y_{}", enemy_y_page_var="sprite_y_high_{}",
    player_page_var="player_x_high", player_x_var="player_x_posLo",
    player_y_var="player_y_pos", player_y_high_var="player_y_screen",
    powerup_type_var="powerup_entity_type",
    coins_var="player_coins", lives_var="lives",
    timer_digit_vars=("time_hundreds", "time_tens", "time_units"),
    engine_var="player_action_state", score_unit=1,
    task_var="reset", task_decode=_smas_oper_mode_task,
)

PORT = SNES


#: The recording shows the console's whole 256 x 224 picture. An object is 16 px wide
#: and high and its position is its top left corner.
PICTURE_LEFT, PICTURE_RIGHT, PICTURE_TOP, PICTURE_BOTTOM = 0, 256, 0, 224
OBJECT_WIDTH = OBJECT_HEIGHT = 16
#: The first part of the flagpole to come into the picture is its base block, whose left
#: edge is 8 px right of the flag's position (12 of 12 on the picture: flag at 242 to 247).
FLAG_BASE = 8
#: The top of a vine is drawn about 4 lines under its position.
VINE_DROP = 4
#: An object is drawn 8 lines under its position: a Goomba walking on the ground (line
#: 208) has position 184 and takes lines 192 to 207.
SPRITE_DROP = 8

FLAG_ID, STAR_FLAG_ID, VINE_ID = 0x30, 0x31, 0x2F
#: The star flag object stands on the castle's door column: the left wall of the castle
#: is 32 px to its left, 64 px for the large castle that ends the third level of a world
#: (read on the picture, 8 levels).
CASTLE_WALL = 32
LARGE_CASTLE_WALL = 64
LARGE_CASTLE_LEVEL = 2


def _recorded(repvars: dict, port: Port, pattern: Optional[str]) -> bool:
    """Does the repetition have this per-slot variable? (A ``_variables.json`` made
    before the positions were recorded does not.)"""
    return bool(pattern) and any(pattern.format(i) in repvars for i in range(port.n_slots))


class _Vars:
    """Per-slot and scalar accessors over one repetition's variables dict."""

    def __init__(self, repvars: dict, port: Port):
        self.v = repvars
        self.port = port
        self.n = len(repvars[port.coins_var])
        self.types = [repvars.get(port.type_var.format(i), [0] * self.n)
                      for i in range(port.n_slots)]
        self.states = [repvars.get(port.state_var.format(i), [0] * self.n)
                       for i in range(port.n_slots)]
        self.flags = [repvars.get(port.flag_var.format(i), [0] * self.n)
                      for i in range(port.n_slots)]
        if _recorded(repvars, port, port.enemy_y_var):
            self.eys = [repvars.get(port.enemy_y_var.format(i), [0] * self.n)
                        for i in range(port.n_slots)]
        else:
            self.eys = None
        if port.page_var and _recorded(repvars, port, port.x_var):
            self.pages = [repvars.get(port.page_var.format(i), [0] * self.n)
                          for i in range(port.n_slots)]
            self.xs = [repvars.get(port.x_var.format(i), [0] * self.n)
                       for i in range(port.n_slots)]
        else:
            self.pages = self.xs = None
        self.emerged = _piranha_emerged(self) if self.eys is not None else None
        if _recorded(repvars, port, port.enemy_y_page_var):
            self.ypages = [repvars.get(port.enemy_y_page_var.format(i), [1] * self.n)
                           for i in range(port.n_slots)]
        else:
            self.ypages = None
        self.screen = self.vine_out = None
        if (self.pages is not None and self.eys is not None
                and port.screen_page_var in repvars and port.screen_x_var in repvars):
            self.screen = [page * 256 + x for page, x in
                           zip(repvars[port.screen_page_var], repvars[port.screen_x_var])]
            self.vine_out = _vine_out(self)
        self.in_lines = _in_lines(self) if self.eys is not None else None
        level = repvars.get(port.level_var) if port.level_var else None
        self.castle_wall = (LARGE_CASTLE_WALL if level is not None and len(level)
                            and level[0] == LARGE_CASTLE_LEVEL else CASTLE_WALL)

    def scalar(self, name: str) -> List:
        return self.v.get(name, [0] * self.n)

    def timer(self) -> Optional[List[int]]:
        """The level timer in the game's own units (400 at the start of most levels),
        one value per frame; None if the repetition's variables do not have it."""
        names = self.port.timer_digit_vars
        if any(name not in self.v for name in names):
            return None
        hundreds, tens, ones = (self.v[name] for name in names)
        # `time_units` is a 4-byte read that starts on the ones digit, so it holds that
        # digit times 1000.
        return [100 * h + 10 * t + u // 1000 for h, t, u in zip(hundreds, tens, ones)]

    def visible(self, slot: int, frame: int) -> bool:
        """Is this slot showing an object the player can see?

        The slot is in use (bit 0 of ``sprite_onscreen_flag``, which is the game's
        Enemy_Flag and not a visibility flag: objects are loaded beyond the right edge
        and freed about 72 px beyond the left one, see reference.md) and the object's position
        is inside the picture (:meth:`in_picture`). A ``_variables.json`` made before the
        positions were recorded has the flag alone.
        """
        flag = self.flags[slot][frame]
        if not (flag & 1 or (flag and self.types[slot][frame] in ram.SMB1_ITEM_SCENERY_IDS)):
            return False          # scenery can hold its slot with another value of the flag
        if self.emerged is not None and not self.emerged[slot][frame]:
            return False          # a Piranha Plant withdrawn into its pipe
        return self.screen is None or self.in_picture(slot, frame)

    def in_picture(self, slot: int, frame: int) -> bool:
        """Is the object of this slot inside the recorded picture?

        Horizontally: part of the object is between the picture's edges; for the star
        flag, part of the castle it stands on. Vertically: :func:`_in_lines`; a vine, whose
        position is its top, from the frame its top comes into the picture on
        (:func:`_vine_out`). Only the item slot's vine has a position: the entries the
        game adds in other slots as the vine grows are not objects.
        """
        kind = self.types[slot][frame]
        x = self.position(slot, frame) - self.screen[frame]
        reach = (self.castle_wall if kind == STAR_FLAG_ID
                 else -FLAG_BASE if kind == FLAG_ID else 0)
        if not (PICTURE_LEFT - OBJECT_WIDTH < x and x - reach < PICTURE_RIGHT):
            return False
        if kind == VINE_ID:
            return slot == self.port.n_slots - 1 and self.vine_out[frame]
        return self.in_lines[slot][frame]

    def height(self, slot: int, frame: int) -> int:
        """Y of the object over the vertical pages: 0 is the first line of the picture."""
        page = self.ypages[slot][frame] if self.ypages is not None else 1
        return (page - 1) * 256 + self.eys[slot][frame]

    def player_height(self, frame: int) -> int:
        """Y of the player over the vertical pages."""
        pages = self.v.get(self.port.player_y_high_var) if self.port.player_y_high_var else None
        return ((pages[frame] if pages else 1) - 1) * 256 + self.v[self.port.player_y_var][frame]

    def position(self, slot: int, frame: int) -> Optional[int]:
        if self.pages is None:
            return None
        return self.pages[slot][frame] * 256 + self.xs[slot][frame]

    def player_position(self, frame: int) -> Optional[tuple]:
        """(x in the level, y) of the player, or None if the port does not record it."""
        port = self.port
        if any(name not in self.v for name in
               (port.player_page_var, port.player_x_var, port.player_y_var)):
            return None
        return (self.v[port.player_page_var][frame] * 256 + self.v[port.player_x_var][frame],
                self.v[port.player_y_var][frame])


#: Plants move through 24 px. The 20 px minimum applies only to the
#: estimate from observed travel when the lower stop is unavailable.
PIRANHA_TRAVEL = 24
PIRANHA_MIN_OBSERVED = 20


def _piranha_emerged(d: "_Vars") -> List[List[bool]]:
    """Hide a plant until its tip rises at least two pixels above its lower stop.

    The game can keep a plant retracted while Mario exits its pipe. A partial
    cycle can end before the plant rises 20 px or returns to the bottom.
    """
    mask = [[True] * d.n for _ in range(d.port.n_slots)]
    for slot in range(d.port.n_slots):
        types, flags, ys = d.types[slot], d.flags[slot], d.eys[slot]
        frame = 0
        while frame < d.n:
            if not flags[frame] or types[frame] != ram.SMB1_PIRANHA_ID:
                frame += 1
                continue
            stop = frame
            # A slot can pass from the plant of one pipe to the plant of another without
            # being freed: a run is one plant, at one place.
            place = d.position(slot, frame)
            while (stop < d.n and flags[stop]
                   and types[stop] == ram.SMB1_PIRANHA_ID
                   and d.position(slot, stop) == place):
                stop += 1
            # Ignore the falling body and any cleared stop byte at despawn.
            live = [k for k in range(frame, stop) if d.states[slot][k] not in OFF_STATES]
            run = [ys[k] for k in live] or ys[frame:stop]
            low, high = min(run), max(run)
            rest = d.v.get(f"piranha_rest_y_{slot}")
            stops = {rest[k] for k in live if rest[k]} if rest is not None else set()
            down = next(iter(stops)) if len(stops) == 1 else None
            if down is None or down % 16 or not high <= down <= low + PIRANHA_TRAVEL:
                # Legacy variables or inconsistent data. Only infer the bottom
                # from a nearly full cycle or a known stationary pipe exit.
                stationary = low == high and high in (96, 112, 128, 144, 160, 176)
                down = high if stationary or high - low >= PIRANHA_MIN_OBSERVED else None
            if down is not None:
                for k in range(frame, stop):
                    mask[slot][k] = ys[k] < down - 1
            frame = stop
    return mask


def _in_lines(d: "_Vars") -> List[List[bool]]:
    """Per slot and frame: is part of the object between the first and last lines of the
    picture? The vertical page says where the object is: 1 in the picture, 0 above it
    (part of the object is still in view over its last 16 lines), 2 and more below."""
    out = []
    for slot in range(d.port.n_slots):
        ys, flags = d.eys[slot], d.flags[slot]
        pages = d.ypages[slot] if d.ypages is not None else [1] * d.n
        # The game does not set the vertical page of the flag: the slot keeps the page
        # of the object it held before (0 in half of the flag's frames, 2 in some).
        out.append([bool(flags[f]) and PICTURE_TOP - OBJECT_HEIGHT
                    < ((1 if d.types[slot][f] == FLAG_ID else pages[f]) - 1) * 256 + ys[f]
                    + SPRITE_DROP < PICTURE_BOTTOM for f in range(d.n)])
    return out


def _vine_out(d: "_Vars") -> List[bool]:
    """Per frame: has the vine of the item slot come out into the picture?

    A vine's position is its top. Out of a block it starts inside the picture and climbs
    past the top line while the vine stays in view. At the entrance of a bonus area it
    starts below the last line and rises into the picture. So a vine is out from the
    first frame its top is above the last line. The position is read without its vertical
    page: the game leaves the page at 0 for the vine of an entrance, which starts at 239
    and is out 54 frames later (45 vines of the dataset).
    """
    slot = d.port.n_slots - 1
    out = [False] * d.n
    risen = False
    for frame in range(d.n):
        if not d.flags[slot][frame] or d.types[slot][frame] != VINE_ID:
            risen = False
            continue
        risen = risen or d.eys[slot][frame] + VINE_DROP < PICTURE_BOTTOM
        out[frame] = risen
    return out


def _is_flying_bullet(d: "_Vars", track) -> bool:
    """True if a Bullet Bill track is a bullet that left its cannon.

    A bullet is created inside the cannon, drawn behind it, and moves in X on every frame
    on which the objects move. A bullet created while they are held never comes out: its
    track does not move at all and gets no row. The objects are held by the freeze of a
    death by an enemy (a bullet created 1 or 2 frames before it: 8 tracks in mario, 1 in
    mariostars) and, in mariostars only, while the player is below the screen in a fall,
    when the cannons go on firing (14 tracks). The test also drops a bullet in flight
    that comes into the picture on the last frame on which it moves (2 tracks in
    mariostars, one column of the bullet inside the picture). A bullet that came out and
    was then frozen, or stomped (it drops straight down), is on screen like any other
    enemy: one step in X before its defeat is enough. In a ``_variables.json`` made before
    the positions were recorded the test cannot run and every track is kept.
    """
    if d.pages is None:
        return True
    states = d.states[track.slot]
    xs = [d.position(track.slot, f)
          for f in range(track.frame_start, track.frame_stop + 1)
          if states[f] not in OFF_STATES]
    return len(xs) < 2 or any(a != b for a, b in zip(xs, xs[1:]))


#: Object id of a Bullet Bill fired by a cannon (0x08 is one of a frenzy, which flies in
#: from the edge of the screen).
BULLET_FROM_CANNON = 0x33


def _bullet_start(d: "_Vars", track) -> int:
    """First frame of the row of a Bullet Bill.

    A cannon writes its bullet into a free slot, at the cannon. On that frame the game
    has already drawn the objects, so the bullet has no sprite yet; its first sprites
    are drawn on the frame of its first move, which is the next frame, or a later one
    when the game holds the objects (the fade-in of a level: 15 frames after the slot
    is filled). A row that would start on the frame the slot is filled starts on the
    first move instead.

    Measured on the replays (the frame is drawn twice, with and without the sprites of
    the slot): see reference.md.
    """
    start, slot = track.frame_start, track.slot
    if track.type_id != BULLET_FROM_CANNON or d.pages is None:
        return start
    if start > 0 and d.flags[slot][start - 1] and d.types[slot][start - 1] == track.type_id:
        return start        # the bullet was already there, out of the picture
    for frame in range(start + 1, track.frame_stop + 1):
        if d.position(slot, frame) != d.position(slot, start):
            return frame
    return start


def _name(type_id: int) -> str:
    """The event-name suffix for an object id.

    Ids 0x08 and 0x33 both hold a Bullet Bill -- the disassembly names them after the
    two spawners (frenzy and cannon) rather than after the object -- so both report
    ``BulletBill``. Everything else uses the disassembly's own name.
    """
    if type_id in ram.SMB1_BULLET_IDS:
        return "BulletBill"
    return ram.SMB1_ENEMY_IDS.get(type_id, f"Unknown0x{type_id:02X}")


def _transitions(series, predicate) -> List[int]:
    """Frames where ``predicate`` becomes true, having been false the frame before."""
    out = []
    prev = False
    for frame, value in enumerate(series):
        now = bool(predicate(value))
        if now and not prev:
            out.append(frame)
        prev = now
    return out


def generate(repvars: dict, outcome: Optional[str] = None,
             stim_file: Optional[str] = None, **defaults) -> "object":
    """Build the events DataFrame for one SMB1 repetition.

    Args:
        repvars: The repetition's ``_variables.json`` contents.
        outcome: The summary ``Outcome``. Unused: kept for the call signature the
            datasets share.
        stim_file: The repetition's ``.bk2``; unused.
        **defaults: Extra columns copied onto every row (phase, Index*, stim_file).

    Returns:
        A pandas DataFrame of events, with onsets relative to the repetition start.
    """
    port = PORT
    fs = FRAME_RATE
    d = _Vars(repvars, port)
    acc = EventAccumulator(fs, **defaults)

    _actions(acc, repvars)
    _level_events(acc, d, port)
    stomps = _enemy_events(acc, d, port)
    _player_events(acc, d, port, stomps)
    _item_events(acc, d, port)
    _environment_events(acc, d, port)

    return acc.to_frame()


# --------------------------------------------------------------------------- actions

#: Raw button -> Action/* event. Super Mario All-Stars uses B/Y for jump and run, where
#: the NES uses A/B. A and X are alternate bindings for jump and run on the SNES pad.
#: L and R produce no row: the L presses in the .bk2 files are the scanner's sync pulses
#: (the task assigned the sync key "5" to L).
BUTTON_ACTIONS = {
    "LEFT": "Action/Left", "RIGHT": "Action/Right", "UP": "Action/Up",
    "DOWN": "Action/Down", "START": "Action/Start", "SELECT": "Action/Select",
    "B": "Action/Jump", "Y": "Action/Run", "A": "Action/Jump", "X": "Action/Run",
}


def _actions(acc: EventAccumulator, repvars: dict) -> None:
    """Button holds, as Action/* events carrying the raw button."""
    for button, trial_type in BUTTON_ACTIONS.items():
        series = repvars.get(button)
        if not series:
            continue
        held = False
        start = 0
        for frame, value in enumerate(series):
            if value and not held:
                held, start = True, frame
            elif not value and held:
                acc.add(trial_type, start, frame - 1, button=button)
                held = False
        if held:
            acc.add(trial_type, start, len(series) - 1, button=button)


# ---------------------------------------------------------------------- enemy events


#: Frames to search back from the life loss for the last tick of the level timer, where
#: a fall is dated from the timer (a ``_variables.json`` without ``player_y_screen``): a
#: fall into a pit takes about 250 frames.
FALL_SEARCH_FRAMES = 400

#: Frames between two ticks of the SMB1 level timer.
TIMER_TICK = 24

#: Half of the SMB1 timer tick, in frames. The timer-freeze proxy can only place the
#: fall at the last tick before the freeze, which lands a median 12 frames early on the
#: NES when checked against the true Player_Y_HighPos crossing; adding this back removes
#: that bias, leaving roughly +/-12 frames (0.2 s).
TIMER_TICK_HALF = 12


def _stopped_timer_exit(timer, frame: int) -> Optional[int]:
    """The frame the player left the screen, dated from the level timer, if the timer has
    not ticked for more than one tick period at ``frame``; None otherwise.

    The level timer does not run while the player is below the screen. The exit is placed
    half a tick period after the last tick, and not after ``frame``.
    """
    last_tick = frame
    while last_tick > 0 and timer[last_tick] == timer[last_tick - 1]:
        last_tick -= 1
    if last_tick > 0 and frame - last_tick > TIMER_TICK:
        return min(last_tick + TIMER_TICK_HALF, frame)
    return None


def _below_screen_start(y, frame: int) -> Optional[int]:
    """First frame of the stretch below the screen that ``frame`` belongs to, from
    `Player_Y_HighPos`; None if the player is on screen at ``frame``."""
    if y[frame] <= 1:
        return None
    while frame > 0 and y[frame - 1] > 1:
        frame -= 1
    return frame


def _fall_onset(d: "_Vars", port: Port, reset_frame: int) -> int:
    """The frame the player dropped off the bottom of the screen, before `reset_frame`.

    The engine only reaches `PlayerLoseLife` about 4 s after a fall -- the game lets the
    player drop out of the level, then resets. Recording the death at the reset puts it
    seconds after anything the player saw, so the onset is walked back to the fall.

    Exact, from `Player_Y_HighPos` (`player_y_screen`), which is 1 while the player is in
    the picture and more once below it: the onset is the first frame of the stretch below
    the picture that ends at the life loss: 243 to 257 frames for 498 of the 500 falls of
    the mariostars dataset.

    A ``_variables.json`` made before the variable was recorded has the level timer
    only: the game stops the timer while the player is below the picture, so the onset
    is the last tick plus half a tick period. Against the exact onsets of the dataset
    that estimate is off by -12 to +11 frames.
    Returns `reset_frame` unchanged if neither signal is available.
    """
    if port.player_y_high_var:
        y = d.scalar(port.player_y_high_var)
        if any(y):
            start = _below_screen_start(y, reset_frame)
            if start is not None:
                return start
    timer = d.timer()
    if timer is None:
        return reset_frame
    lo = max(reset_frame - FALL_SEARCH_FRAMES, 1)
    for frame in range(reset_frame - 1, lo, -1):
        if timer[frame] != timer[frame - 1]:
            return min(frame + TIMER_TICK_HALF, reset_frame)
    return reset_frame


def _fell_before_routine(d: "_Vars", port: Port, frame: int, timer) -> Optional[int]:
    """The frame the player left the screen, if the death routine that starts at
    ``frame`` found the player already below the screen; None for any other death.

    The game tests a hammer against the player's position within the screen page,
    without checking that the player is still on screen. A player who drops into a pit
    next to Hammer Brothers (W8-3) can therefore be hit after leaving the screen: the
    death routine runs, 0.3 to 2.1 s after the exit (the death music started on the exit,
    as for every fall). What the player did is fall, so the death is written as one.

    `Player_Y_HighPos` (`player_y_screen`) is more than 1 on the first frame of the
    routine: one death of the mariostars dataset. Without the variable, the stopped timer
    is used: such a death has had no tick for more than one tick period when the routine
    starts (54 frames for that one, against 24 at most for the 929 other routine deaths),
    and the exit is dated from the last tick, as for a fall.
    """
    if port.player_y_high_var:
        y = d.scalar(port.player_y_high_var)
        if any(y):
            return _below_screen_start(y, frame)
    if timer is None:
        return None
    return _stopped_timer_exit(timer, frame)


def _falling_at_end(d: "_Vars", port: Port, timer) -> Optional[int]:
    """The frame the player left the screen, if the recording stops during a fall; None
    otherwise.

    The game takes the life about 4 s after the player drops off the screen. A recording
    that the end of the run stops inside that interval shows the fall but neither a
    death routine nor the life loss: the engine still reads normal play on its last
    frame. One repetition of the mariostars dataset, none of the mario one.

    `Player_Y_HighPos` (`player_y_screen`) is more than 1 on the last frame. Without the
    variable: on the last frame the level timer has not ticked for more than one tick
    period while the game routines are running (the timer is also stopped under the
    title card).

    Limit: the player also goes below the picture to leave a bonus area through its
    floor, with the engine in normal play until the game changes area. A recording that
    stops on those frames would get a ``PlayerDied/Fall`` row. The variables of the last
    frame do not tell the two apart.
    """
    last = d.n - 1
    if d.scalar(port.engine_var)[last] != ENGINE_NORMAL_PLAY:
        return None
    if port.player_y_high_var:
        y = d.scalar(port.player_y_high_var)
        if any(y):
            return _below_screen_start(y, last)
    if timer is None or timer[last] == 0:
        return None
    if port.task_var and port.task_var in d.v and (
            port.task_decode(d.v[port.task_var][last]) != TASK_GAME_ROUTINES):
        return None
    return _stopped_timer_exit(timer, last)


def _refilled(d: _Vars, slot: int, frame: int) -> bool:
    """Whether the slot was emptied since its last visible frame: what it holds on
    ``frame`` is another object, and the short gap between the two is not bridged. A
    cannon writes a bullet into a slot for one frame and frees it; a stomped Goomba's slot
    can be taken by the next Goomba 2 frames later."""
    k = frame - 1
    while k >= 0 and frame - k <= tracking.DEFAULT_DEBOUNCE and not d.visible(slot, k):
        if not d.flags[slot][k] & 1:
            return True
        k -= 1
    return False


def _enemy_events(acc: EventAccumulator, d: _Vars, port: Port) -> set:
    """EnemyOnScreen, EnemyDefeated, EnemyHit, ShellStartedMoving, ProjectileOnScreen."""
    tracks = tracking.find_tracks(
        d.n, port.n_slots, d.visible, lambda s, f: d.types[s][f],
        split_on_id_change=True, split_at=lambda s, f: _refilled(d, s, f),
        keep=lambda tid: tid not in ram.SMB1_NON_ENEMY_IDS)
    # No merge of tracks across slots: an object of this game keeps its slot. Two tracks of
    # the same id, one ending where the other starts, are two enemies: both slots are in
    # use around the handover.
    # Bullet Bills share their ids with the cannon that fires them; keep only the ones
    # actually in flight.
    tracks = [t for t in tracks
              if t.type_id not in ram.SMB1_BULLET_IDS or _is_flying_bullet(d, t)]

    # Attribute each defeat to the visible track it belongs to, at most one per track.
    defeats = _defeat_frames(d, port)
    claimed = set()
    for track in tracks:
        for index, (slot, frame, method) in enumerate(defeats):
            if index in claimed or slot != track.slot:
                continue
            if track.frame_start <= frame <= track.frame_stop + 4:
                track.ended_defeated = True
                track.defeat = (frame, method)
                claimed.add(index)
                break

    for track in tracks:
        name = _name(track.type_id)
        acc.add(f"EnemyOnScreen/{name}", _bullet_start(d, track), track.frame_stop)
        if track.ended_defeated:
            frame, method = track.defeat
            acc.add(f"EnemyDefeated/{method}/{_name(_victim(d, track.slot, frame))}", frame)

    # Defeats that belong to no visible track are enemies killed off screen -- typically
    # a kicked shell rolling on out of view. They are real (the score goes up), so they
    # are kept, but they have no EnemyOnScreen partner.
    for index, (slot, frame, method) in enumerate(defeats):
        if index in claimed:
            continue
        type_id = _victim(d, slot, frame)
        if type_id in ram.SMB1_NON_ENEMY_IDS:
            continue
        acc.add(f"EnemyDefeated/{method}/{_name(type_id)}", frame)

    stomps = {(slot, frame) for slot, frame, method in defeats if method == "Stomp"}
    for frame, name, slot in _hit_frames(d, port):
        stomps.add((slot, frame))
        acc.add(f"EnemyHit/{name}", frame)

    for frame in _kick_frames(d, port):
        acc.add("ShellStartedMoving", frame)

    # Projectiles occupying enemy slots (Bowser flames; Bullet Bills are enemies).
    proj = tracking.find_tracks(
        d.n, port.n_slots, d.visible, lambda s, f: d.types[s][f],
        min_frames=2, split_on_id_change=True, keep=lambda tid: tid in ram.SMB1_PROJECTILE_IDS)
    for track in proj:
        acc.add(f"ProjectileOnScreen/{_name(track.type_id)}",
                track.frame_start, track.frame_stop)
    # Keep slot identity for simultaneous contacts, including two enemies of one type.
    return stomps


def _victim(d: _Vars, slot: int, frame: int) -> int:
    """The object id of the enemy acted on at ``frame``: the id its slot held on the frame
    before, since the game can change the id on the frame of the action (a winged Koopa
    knocked off the screen is given the walking Koopa's id on that frame)."""
    if frame > 0 and d.flags[slot][frame - 1]:
        return d.types[slot][frame - 1]
    return d.types[slot][frame]


def _defeat_frames(d: _Vars, port: Port) -> List[tuple]:
    """(slot, frame, method) for every enemy defeat, at the frame the kill happens.

    A defeat removes the enemy: it is the frame its slot enters the stomped-off state
    (0x20), the knocked-off state (0x22, with the cause :func:`_knock_off_cause` reads),
    or the squashed state (0x04) for an enemy that has no shell. A Koopa or Buzzy Beetle
    entering 0x04 withdraws into its shell and stays in play: that is a hit
    (:func:`_hit_frames`), not a defeat.

    The event is on the first frame of the state, not the last: the enemy is defeated
    when it is hit, not when it has finished falling off the screen, and the game moves
    the bounding box of a knocked-off enemy off screen at once (``MoveBoundBoxOffscreen``),
    so a later frame could not be matched to the enemy's EnemyOnScreen row.
    """
    out = []
    for slot in range(port.n_slots):
        state = d.states[slot]
        for frame in range(1, d.n):
            value, before = state[frame], state[frame - 1]
            if value == before:
                continue
            if value == STATE_STOMPED_OFF:
                out.append((slot, frame, "Stomp"))
            elif value == STATE_KNOCKED_OFF:
                out.append((slot, frame, _knock_off_cause(d, port, slot, frame)))
            elif value == STATE_SQUASHED and _victim(d, slot, frame) not in SHELL_IDS:
                out.append((slot, frame, "Stomp"))
    return out


def _knock_off_cause(d: _Vars, port: Port, slot: int, frame: int) -> str:
    """What knocked an enemy off the screen on ``frame``: Shell, Star, BlockBump or Fireball.

    The game has four routines that end in the knocked-off state (``ShellOrBlockDefeat``)
    and does not record which one ran. Check the preceding state and the impact
    frame in this order:

    * Shell: a kicked shell in another slot touches the enemy. A shell's first victim
      gives 500 points and each further one more, where the other three causes give 100,
      200 or 1,000; for Fire Mario, who could also have thrown a fireball past the shell,
      the cause is Shell only if the points say so.
    * Fireball impact: the exploding projectile overlaps this victim alone
      among the enemies knocked off on this frame. This takes precedence
      even when contact with invincible Mario would also be sufficient.
    * Star: the star timer is running and the player touches the enemy.
    * BlockBump: the player bumps the block a Goomba or a Hammer Bro stands on (a bump
      only stuns or turns the other enemies). Without the fire flower nothing else is
      left; for Fire Mario the enemy has to be above the player.
    * Fireball: the player is Fire Mario and none of the above applies.

    An entry that fits none is ``Other``, which is not in the vocabulary: the validation
    reports it. On the mariostars dataset the four causes take 517, 1,697, 347 and 913 of
    the 3,474 entries, and none is left.
    """
    before = frame - 1
    victim = _victim(d, slot, frame)
    x, y = d.position(slot, before), (d.height(slot, before) if d.eys else None)
    placed = x is not None and y is not None
    fire = d.scalar(port.powerup_var)[before] == 2
    if placed:
        for other in range(port.n_slots):
            if other != slot and any(
                    d.states[other][k] & STATE_KICKED_BIT and d.states[other][k] != 0xFF
                    and d.flags[other][k]
                    and abs(d.position(other, k) - x) <= SHELL_REACH[0]
                    and abs(d.height(other, k) - y) <= SHELL_REACH[1]
                    for k in (before, frame)):
                if not fire or _shell_points(d, port, victim, frame):
                    return "Shell"
                break
    if fire and fireball_hit(d, slot, frame, STATE_KNOCKED_OFF):
        return "Fireball"
    player = d.player_position(before)
    dx, dy = ((x - player[0], y - d.player_height(before))
              if placed and player is not None else (None, None))
    above = (dx is not None and abs(dx) <= BUMP_REACH[0]
             and -BUMP_REACH[2] <= dy <= -BUMP_REACH[1])
    if (dx is not None and d.scalar(port.star_timer_var)[before] > 0
            and abs(dx) <= STAR_REACH[0] and abs(dy) <= STAR_REACH[1]):
        # An enemy standing on the block the player's head hits on this frame is bumped
        # off, star or not: the player was rising and is stopped under it.
        if not (victim in BUMPED_OFF_IDS and above and _rise_stopped(d, frame)):
            return "Star"
    if victim in BUMPED_OFF_IDS and (not fire or above):
        return "BlockBump"
    return "Fireball" if fire else "Other"


def _rise_stopped(d: _Vars, frame: int) -> bool:
    """Whether the player's head hits a block on ``frame``: the player was rising, and the
    rise is cut by 2 px or more on the next frame (gravity takes less than 1 px per frame
    off it; the position follows the hit by one frame)."""
    if frame < 1 or frame + 1 >= d.n:
        return False
    ys = [d.player_position(f) for f in (frame - 1, frame, frame + 1)]
    if any(p is None for p in ys):
        return False
    before, after = ys[1][1] - ys[0][1], ys[2][1] - ys[1][1]
    return before < 0 and after - before >= 2


def _shell_points(d: _Vars, port: Port, victim: int, frame: int) -> bool:
    """Does the score rise, within the delay of the floating number, by an amount only a
    shell gives: 500 points or more, 1,000 for a Hammer Bro excepted?"""
    score = d.scalar("score")
    for k in range(frame, min(frame + POINTS_DELAY + 1, d.n)):
        points = (score[k] - score[k - 1]) * port.score_unit
        if points >= SHELL_CHAIN_POINTS and not (
                victim == HAMMER_BRO_ID and points == HAMMER_BRO_POINTS):
            return True
    return False


def _hit_frames(d: _Vars, port: Port) -> List[tuple]:
    """(frame, enemy name, slot) for every stomp that leaves the enemy in play.

    Two cases. A Koopa or Buzzy Beetle whose slot enters the squashed state (0x04) is
    sent into its shell, or its sliding shell is stopped: the shell stays, can be kicked,
    and the enemy walks again if left alone. A winged Koopa loses its wings: the game
    keeps the slot and its state and changes the object id to the walking Koopa's; the
    row is named after the winged one. An id change on the frame the slot is knocked off
    or stomped off is a defeat of the winged Koopa, not a wing clip.
    """
    out = []
    for slot in range(port.n_slots):
        state, types, flags = d.states[slot], d.types[slot], d.flags[slot]
        for frame in range(1, d.n):
            value, before = state[frame], state[frame - 1]
            if (value == STATE_SQUASHED and before != STATE_SQUASHED
                    and _victim(d, slot, frame) in SHELL_IDS):
                out.append((frame, _name(_victim(d, slot, frame)), slot))
            elif (WING_CLIPS.get(types[frame - 1]) == types[frame]
                    and flags[frame] and flags[frame - 1]
                    and value not in OFF_STATES):
                out.append((frame, _name(types[frame - 1]), slot))
    return sorted(out)


def _kick_frames(d: _Vars, port: Port) -> List[int]:
    """The frames on which a shell at rest is kicked and starts sliding, one per kick.

    The game sets bit 7 of the shell's state on that frame (0x04 -> 0x84, or 0x03 -> 0x83
    for a shell kicked while the enemy is coming back out). A sliding shell that leaves
    the ground and lands again (0x84 -> 0xC4 -> 0x84) was not kicked again.
    """
    out = []
    for slot in range(port.n_slots):
        state, types, flags = d.states[slot], d.types[slot], d.flags[slot]
        for frame in range(1, d.n):
            if (KICKS.get(state[frame - 1]) == state[frame] and flags[frame - 1]
                    and types[frame] in SHELL_IDS):
                out.append(frame)
    return sorted(out)


# --------------------------------------------------------------------- player events


#: The coin counter shown on screen, which restarts at 0 in each savestate. The tally the
#: game uses for the extra life (``Port.coins_var``) does not.
SHOWN_COINS_VAR = "coins"


def _player_events(acc: EventAccumulator, d: _Vars, port: Port, stomps: set) -> None:
    """PlayerDamaged, PlayerDied/*, LifeGained, PlayerState/*.

    Driven by GameEngineSubroutine rather than by counters: the engine states the player
    action on the frame it begins, whereas `lives` only drops once the death animation
    has finished (several seconds later).
    """
    engine = d.scalar(port.engine_var)
    lives = d.scalar(port.lives_var)
    timer = d.timer()

    # Damage: the engine runs the injury-blink routine.
    for frame in _transitions(engine, lambda v: v == ENGINE_INJURY_BLINK):
        acc.add(hit_label("PlayerDamaged", d, frame, stomps), frame)

    # Deaths: the engine runs the death routine. Classified by cause below, except
    # where the routine found the player already below the screen: that is a fall, and
    # it is written like the others, from the screen exit to the life loss.
    death_frames = _transitions(engine, lambda v: v == ENGINE_DEATH)
    life_losses = _transitions(engine, lambda v: v == ENGINE_LOSE_LIFE)
    death_onsets = []
    falls = []
    for frame in death_frames:
        exit_frame = _fell_before_routine(d, port, frame, timer)
        if exit_frame is None:
            label = f"PlayerDied/{_death_cause(timer, frame)}"
            if label == "PlayerDied/Enemy":
                label = hit_label(label, d, frame, stomps)
            acc.add(label, frame)
            death_onsets.append(frame)
            continue
        life_loss = next((f for f in life_losses if f > frame), d.n - 1)
        acc.add("PlayerDied/Fall", exit_frame)
        death_onsets.append(exit_frame)
        falls.append((exit_frame, life_loss))

    # The other falls do not run the death routine -- the player simply drops off the
    # screen and the engine goes straight to losing a life. Catch those separately,
    # ignoring the life losses already accounted for by a death routine.
    for frame in life_losses:
        if any(0 <= frame - df <= 400 for df in death_frames):
            continue
        onset = _fall_onset(d, port, frame)
        acc.add("PlayerDied/Fall", onset)
        death_onsets.append(onset)
        falls.append((onset, frame))

    # A recording that stops during a fall, before the game has taken the life.
    onset = _falling_at_end(d, port, timer)
    if onset is not None:
        acc.add("PlayerDied/Fall", onset)
        death_onsets.append(onset)
        falls.append((onset, d.n - 1))

    labels = _screen_labels(d, port, falls)
    screens.emit(acc, labels)
    _state_events(acc, d, port, sorted(death_onsets), screens.alive_mask(labels))

    # Extra lives: a 1-up mushroom, or the hundredth coin of the counter on screen. The
    # game gives the life when its own coin tally reaches 100, and the savestates carry a
    # tally that the counter on screen does not show (up to 99): a life that comes from
    # that tally alone is the savestate's, not the player's, and has no row. It stays in
    # `lives`.
    tally, shown = d.v.get(port.coins_var), d.v.get(SHOWN_COINS_VAR)
    for frame in range(1, d.n):
        if lives[frame] <= lives[frame - 1]:
            continue
        if (tally and shown and tally[frame] < tally[frame - 1]
                and shown[frame] >= shown[frame - 1]):
            continue
        acc.add("LifeGained", frame)


def _screen_labels(d: _Vars, port: Port, falls: List[tuple]) -> List[str]:
    """One screen label per frame; see :mod:`..screens`.

    The engine state says what the game is doing on each frame: the flagpole slide and
    walk into the castle (4, 5) are the end-of-level sequence, the death routine and the
    life loss (11, 6) the death sequence, and the entrance timer, vine climb, pipe entry
    and area entrance (0, 1, 2, 3, 7) are transitions during which the player has no
    control. Everything else is gameplay, including the brief grow / shrink / fire-flower
    freezes (9, 12) and the post-hit blink (10).

    Two things the engine cannot see. A fall leaves it at 8 while the player drops out
    of the level, so the interval from the fall to the life loss is relabelled from the
    ``PlayerDied/Fall`` timing. And on the SNES the engine idles at 8 while the title
    card is up (the NES resets it to 0 there), so any frame on which OperMode_Task is not
    running the game routines is a transition too.

    A warp zone takes the player out of the level: from that frame on the screen is the
    end of the level, as after a flagpole.

    Finally, a transition block at the start of the repetition or directly after a death
    is the level's title card -- the black "WORLD x-y / Mario x n" screen, ~2 s -- and is
    labelled LevelIntro. The 24-frame black screen between areas and the pipe / vine
    animations around it stay Transition.
    """
    engine = d.scalar(port.engine_var)
    labels = []
    for value in engine:
        if value in LEVEL_END_STATES:
            labels.append(screens.LEVEL_END)
        elif value in (ENGINE_DEATH, ENGINE_LOSE_LIFE):
            labels.append(screens.DEATH)
        elif value in TRANSITION_STATES:
            labels.append(screens.TRANSITION)
        else:
            labels.append(screens.GAMEPLAY)

    if port.task_var and port.task_var in d.v:
        for frame, value in enumerate(d.v[port.task_var]):
            if (labels[frame] == screens.GAMEPLAY
                    and port.task_decode(value) != TASK_GAME_ROUTINES):
                labels[frame] = screens.TRANSITION

    for onset, stop in falls:
        screens.fill(labels, onset, stop, screens.DEATH)

    warped = warp_frame(d.v, port.engine_var)
    if warped is not None:
        screens.fill(labels, warped, d.n - 1, screens.LEVEL_END)

    # A player who drops out of a bonus area is below the picture until the game changes
    # area (about 2 s on the SNES, which holds the picture): no play on those frames.
    high = d.v.get(port.player_y_high_var) if port.player_y_high_var else None
    if high is not None:
        for start, _, label in list(constant_runs(labels)):
            if label != screens.TRANSITION:
                continue
            first = start
            while first > 0 and high[first - 1] > 1 and labels[first - 1] == screens.GAMEPLAY:
                first -= 1
            screens.fill(labels, first, start - 1, screens.TRANSITION)

    timer = d.timer()
    for start, stop, label in list(constant_runs(labels)):
        if label == screens.TRANSITION and (start == 0
                                            or labels[start - 1] == screens.DEATH):
            card = start
            # After a death by the timer the game shows "TIME UP" before the title card:
            # that screen belongs to the death. The card and what follows it take the
            # last TIME_UP_CARD_FRAMES of the block (8 of 8 in the mario dataset).
            if (start and stop < d.n - 1 and timer is not None and timer[start - 1] == 0
                    and stop - start + 1 > TIME_UP_CARD_FRAMES):
                card = stop + 1 - TIME_UP_CARD_FRAMES
                screens.fill(labels, start, card - 1, screens.DEATH)
            screens.fill(labels, card, stop, screens.LEVEL_INTRO)
    return labels


def _state_events(acc: EventAccumulator, d: _Vars, port: Port,
                  death_onsets: List[int], alive: List[bool]) -> None:
    """PlayerState/{Small,Super,Fire,Star,HitRecovery}: one row per continuous stretch.

    The form is read straight from PlayerStatus, which the game writes on the very frame
    the mushroom or flower is collected (the same frame the engine enters 9 / 12) and on
    the frame of a hit (engine 10), so no look-ahead is needed. Form rows exist only on
    the frames where the player is alive in the level (``alive``, from the screen
    labels): they are cut at a death, since the game leaves the status set through the
    death animation and only resets it on the restart, but Mario is not Super while dead;
    and Small resumes only once the title card has gone and play restarts. Star and
    HitRecovery are the non-zero stretches of StarInvincibleTimer and InjuryTimer, cut
    at a death that falls inside them. This port also loads InjuryTimer (with 4, not 8)
    when the player goes down a pipe: only a stretch that starts on a hit is a
    HitRecovery.
    """
    # A _variables.json predating the variable has no form information at all; a
    # zero-filled default would otherwise read as Small throughout.
    if port.powerup_var in d.v:
        for start, stop, value in constant_runs(d.v[port.powerup_var], keep=alive):
            name = FORM_NAMES.get(value)
            if name is None:
                continue
            acc.add(f"PlayerState/{name}", start, stop)

    for var, name in ((port.star_timer_var, "Star"),
                      (port.injury_timer_var, "HitRecovery")):
        series = d.v.get(var)
        if not series:
            continue  # _variables.json predating the variable
        for start, stop, _ in nonzero_runs(series, split_on_value_change=False):
            if name == "HitRecovery" and not _starts_on_a_hit(d, port, start):
                continue
            acc.add(f"PlayerState/{name}", start, clip(start, stop, death_onsets))


#: InjuryTimer on the first frame of the blink that follows a hit.
INJURY_TIMER_START = 8


def _starts_on_a_hit(d: _Vars, port: Port, frame: int) -> bool:
    """Does the InjuryTimer stretch that starts on ``frame`` follow a hit? The game loads
    the timer with 8 and runs the injury-blink routine; a pipe entry loads it with 4."""
    return d.v[port.injury_timer_var][frame] == INJURY_TIMER_START


def _death_cause(timer, frame: int) -> str:
    """Classify a death that ran the engine's death routine, starting at ``frame``.

    A timeout is unambiguous: the level timer reads 0 on the first frame of the
    routine. The game kills the player one tick (24 frames) after the timer reaches 0,
    and nothing else can leave it at 0 during play. Everything else that reaches the
    death routine did so through contact, since falling off the screen bypasses it.
    """
    if timer is not None and timer[frame] == 0:
        return "Timeout"
    return "Enemy"


# ----------------------------------------------------------------------- item events


#: Points of a broken brick.
BRICK_POINTS = 50


def _brick_frames(d: _Vars, port: Port) -> List[int]:
    """The frames on which a brick breaks.

    A brick gives 50 points, and nothing else gives an amount ending in 50 before the
    level ends: a coin resting on the brick makes the step 250, an enemy 150 or 450. The
    player is airborne (``jump_airborne`` 1 or 2) on the frame or on the one before: a
    brick under a low ceiling can break on the very frame the jump starts. The
    end-of-level bonus converts the remaining time at 50 points per unit, so the score is
    not read from the end of the level on.

    The NES game queues a sound on the frame (the mario dataset reads it); the sound
    queues of this port are not recorded.
    """
    score = d.scalar("score")
    end = completion_frame(d.v, port.engine_var)
    # Player_State (`jump_airborne`); absent from a _variables.json predating it.
    airborne = d.v.get("jump_airborne")
    out = []
    for frame in range(1, d.n if end is None else end):
        points = (score[frame] - score[frame - 1]) * port.score_unit
        if points <= 0 or points % 100 != BRICK_POINTS:
            continue
        if airborne is None or airborne[frame] in (1, 2) or airborne[frame - 1] in (1, 2):
            out.append(frame)
    return out


POWERUP_ID = 0x2E
FIREWORKS_ID = 0x16
POWERUP_NAMES = {0: "Mushroom", 1: "FireFlower", 2: "Star", 3: "1Up"}


def _item_name(d: _Vars, port: Port, frame: int) -> str:
    """Decode the item in its own slot. Keep an untyped label for legacy files."""
    values = d.v.get(port.powerup_type_var)
    return POWERUP_NAMES.get(values[frame], "Powerup") if values else "Powerup"


#: Bit 7 of a power-up's state: it has come out of its block.
POWERUP_OUT = 0x80


def _released(d: _Vars, slot: int, frame: int) -> bool:
    """Does a block release a power-up into this slot on ``frame`` while the slot still
    holds an earlier one? The state of a power-up counts up while it rises out of its
    block, then keeps bit 7 set: a state back under it is a new power-up, and the
    earlier one is gone."""
    return (frame > 0 and d.types[slot][frame] == POWERUP_ID == d.types[slot][frame - 1]
            and d.states[slot][frame] < POWERUP_OUT <= d.states[slot][frame - 1])


def _item_events(acc: EventAccumulator, d: _Vars, port: Port) -> None:
    """BlockSmashed, ItemCollected/Coin, ItemOnScreen/*."""
    for frame in _brick_frames(d, port):
        acc.add("BlockSmashed", frame)

    coins = d.scalar(port.coins_var)
    for frame in range(1, d.n):
        delta = coins[frame] - coins[frame - 1]
        # The counter wraps at 100 (and awards a life), so a wrap is still a collection.
        if delta > 0 or delta <= -99:
            acc.add("ItemCollected/Coin", frame)

    # The power-up and the vine live in the last slot; springs and flags in the others.
    item_tracks = tracking.find_tracks(
        d.n, port.n_slots, d.visible, lambda s, f: d.types[s][f],
        min_frames=2, split_on_id_change=True, split_at=lambda s, f: _released(d, s, f),
        keep=lambda tid: tid in ram.SMB1_ITEM_SCENERY_IDS)
    for track in item_tracks:
        if track.type_id == POWERUP_ID:
            item = _item_name(d, port, track.frame_start)
            acc.add(f"ItemOnScreen/{item}", track.frame_start, track.frame_stop)
        elif track.type_id in (FLAG_ID, STAR_FLAG_ID, FIREWORKS_ID):
            continue  # Flags have separate onset events. Fireworks are omitted.
        else:
            acc.add(f"ItemOnScreen/{_name(track.type_id)}", track.frame_start, track.frame_stop)

    _pickup_events(acc, d, port)


#: A power-up is collected when it disappears within this distance of the player's
#: position, in pixels (x, y). Measured on the 1,481 power-ups of the dataset that end:
#: the 1,346 that end this close are the ones followed by a change of form, a star or a
#: life (or, for a flower taken by Fire Mario, by nothing); the 135 others end another
#: way (they leave the picture, or a restart or another block's item takes the slot).
PICKUP_REACH = (16, 32)


def _pickup_events(acc: EventAccumulator, d: _Vars, port: Port) -> None:
    """On contact the item disappears. Decode the slot before it is cleared or reused."""
    slot = port.n_slots - 1
    if d.screen is not None and d.player_position(0) is not None:
        engine = d.scalar(port.engine_var)
        held = [bool(d.flags[slot][f]) and d.types[slot][f] == POWERUP_ID for f in range(d.n)]
        for frame in range(1, d.n):
            last = frame - 1
            if not held[last] or (held[frame] and not _released(d, slot, frame)):
                continue
            if engine[last] != ENGINE_NORMAL_PLAY:
                continue
            if (abs(d.position(slot, last) - d.player_position(last)[0]) <= PICKUP_REACH[0]
                    and abs(d.height(slot, last) - d.player_height(last)) <= PICKUP_REACH[1]):
                acc.add(f"ItemCollected/{_item_name(d, port, last)}", frame)
        return
    status, star = d.v.get(port.powerup_var), d.v.get(port.star_timer_var)
    if not status or not star:
        return  # _variables.json predating the variables
    for frame in range(1, d.n):
        rose = (status[frame] in FORM_NAMES and status[frame - 1] in FORM_NAMES
                and status[frame] > status[frame - 1])
        if rose or (star[frame] and not star[frame - 1]):
            acc.add("ItemCollected/Powerup", frame)


# ---------------------------------------------------------------- environment events


def _environment_events(acc: EventAccumulator, d: _Vars, port: Port) -> None:
    """PipeEntered, CheckpointReached, SceneryOnScreen/Flagpole, SceneryOnScreen/Castle,
    TimerWarningStarted."""
    engine = d.scalar(port.engine_var)
    for frame in _transitions(engine, lambda v: v in PIPE_STATES):
        acc.add("PipeEntered", frame)

    # CheckpointReached is deliberately NOT emitted for SMB1. Its only candidate
    # signal, HalfwayPage ($075B), is written when the player dies past the midpoint in
    # order to place the respawn -- not when the midpoint is crossed. Verified on a w1-1
    # replay where it is non-zero only during the two death/respawn sequences. Emitting
    # it would mislabel deaths as checkpoints.

    # The flag and the star flag of the castle occupy enemy slots. Each row starts when
    # its object comes into the picture: the game loads both well ahead of the screen.
    for track in tracking.find_tracks(
            d.n, port.n_slots, d.visible, lambda s, f: d.types[s][f], min_frames=2,
            split_on_id_change=True, keep=lambda tid: tid in (FLAG_ID, STAR_FLAG_ID)):
        label = "SceneryOnScreen/Flagpole" if track.type_id == FLAG_ID else "SceneryOnScreen/Castle"
        acc.add(label, track.frame_start)

    # Timer warning. The game queues the warning on the tick that finds the timer at 100,
    # just before taking it to 99, so the event is the frame the timer goes from 100 to 99
    # -- but only while the timer runs in play: at level completion the timer drains to
    # zero to pay out the score bonus, and that is not a hurry-up warning. The timer
    # restarts after a death, so a repetition that spans several lives can have more than
    # one warning. (The mario dataset reads the music queue, which is not recorded here.)
    timer = d.timer()
    for frame in range(1, d.n if timer is not None else 0):
        if (timer[frame - 1] == TIMER_WARNING_VALUE
                and timer[frame] == TIMER_WARNING_VALUE - 1
                and engine[frame] in TIMER_RUNNING_ROUTINES):
            acc.add("TimerWarningStarted", frame)


# ---------------------------------------------------------------------- level events


def completion_frame(repvars: dict, engine_var: str) -> Optional[int]:
    """The frame the level is completed: the player's last action, the flagpole grab; None
    if the level never ended.

    The engine enters the flagpole slide on that frame, and the walk to the castle
    (PlayerEndLevel) 61 to 62 frames later; a level that ends without a flagpole goes
    straight to the walk. ``outcome.py`` uses the same test for ``cleared``.
    """
    ends = _transitions(repvars.get(engine_var) or [], lambda v: v in LEVEL_END_STATES)
    return ends[0] if ends else None


def warp_frame(repvars: dict, engine_var: str) -> Optional[int]:
    """The frame a warp zone takes the player out of the level, or None.

    Finishing a level also advances the world index, so a change of world or area is a
    warp only when the level never ended. ``outcome.py`` uses the same test: a warp exit
    is ``cleared``.
    """
    if completion_frame(repvars, engine_var) is not None:
        return None
    # The index is `world` / `area` in the variables of one port and `current_world` /
    # `current_level` in the other's: the key that is present is read.
    world = repvars.get("world") or repvars.get("current_world") or []
    area = repvars.get("area") or repvars.get("current_level") or []
    warped = None
    for series in (world, area):
        for frame in range(1, len(series)):
            if series[frame] != series[frame - 1]:
                warped = frame if warped is None else min(warped, frame)
                break
    return warped


def _level_events(acc: EventAccumulator, d: _Vars, port: Port) -> None:
    """LevelStarted, LevelCompleted, LevelExited/Warp."""
    acc.add("LevelStarted", 0)
    completed = completion_frame(d.v, port.engine_var)
    warped = warp_frame(d.v, port.engine_var)
    if completed is not None:
        acc.add("LevelCompleted", completed)
    if warped is not None:
        acc.add("LevelExited/Warp", warped)
