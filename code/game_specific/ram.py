"""RAM variables of Super Mario All-Stars' Super Mario Bros. (SNES): the candidates
verified before they were added to ``stimuli/SuperMarioAllStars-Snes/data.json``, and the
object id tables, which this port shares with the NES original.

Sources: Data Crystal's partial SMAS map plus addresses already present in the dataset's
own data.json, https://datacrystal.tcrf.net/wiki/Super_Mario_All-Stars_(SNES)/RAM_map; the
object ids from 1wErt3r's SMB disassembly, https://gist.github.com/1wErt3r/4048722
"""

from __future__ import annotations

from typing import Dict, List

from videogames_utils.events.ram import Candidate, candidate_array


# --- Super Mario All-Stars, SMB1 (SNES) --------------------------------------------
# The port keeps SMB1's $07xx player block at the same WRAM offsets ($7E0756 is still
# PlayerStatus) and shifts the timer block by +$10. The shipped data.json's
# "player_powerup" ($0578) and "star_power_timer" ($0553) do NOT hold what their names
# say: over all the replays player_powerup takes values such as 28, 82, 107 and 231 with
# no relation to the engine's grow/hit transitions (it produced rows like
# "Powerup_started/107"), and star_power_timer holds constants rather than a countdown.
# Both are left in place (see apply_ram.MISLABELLED); the generator uses these instead.
#
# Found by recording the first 8 KB of WRAM on every frame of a w4-2 replay containing
# two mushrooms, two fire flowers and two hits, and keeping the bytes whose value is
# constant between the engine's 9/12/10 transitions and differs across them: exactly one
# byte qualifies. The two timers were then confirmed through the emulator's own
# variable reader (values 8 -> 1 over 212 frames after each hit; 35 -> 1 over 730 frames
# after a star in a w5-1 replay), i.e. the NES behaviour to the frame.
#
# Addresses are written the way the existing entries are: as offsets in the 8 KB block
# at 0 that the core exposes as a mirror of $7E0000-$7E1FFF.

# Contact markers and bounding boxes observed in the replay audit.
MISC_BOX_START = 13
SMAS_CANDIDATES: List[Candidate] = [
    *candidate_array("piranha_rest_y", 0x43d, 10, "|u1", "PiranhaPlantDownYPos",
                     "lower stop, meaningful only while this slot holds a live plant"),
    *candidate_array("fireball_state", 0x33, 2, "|u1", "Fireball_State",
                     "0x80 on the first frame of an explosion"),
    *candidate_array("hit_enemy", 0x481, 10, "|u1", "Enemy_CollisionBits"),
    *candidate_array("hit_misc", 0x6be, 9, "|u1", "Misc_CollisionFlag"),
    *candidate_array("hit_misc_state", 0x39, 9, "|u1", "Misc_State"),
    *[Candidate(f"hit_box_{i}", 0xf9c + 2 * i, "<u2", f"BoundingBoxWord[{i}]")
      for i in range(2 * (MISC_BOX_START + 9))],
    Candidate("player_status", 0x0756, "|u1", "PlayerStatus",
              "0 small, 1 super, 2 fire; changes on the frame the engine enters 9/12 "
              "(grow / fire flower) or 10 (injury). Replaces 'player_powerup'"),
    Candidate("injury_timer", 0x07AE, "|u1", "InjuryTimer",
              "post-hit invulnerability countdown, 8 -> 0 over ~212 frames"),
    Candidate("star_timer", 0x07AF, "|u1", "StarInvincibleTimer",
              "star countdown, 35 -> 0 over ~730 frames. Replaces 'star_power_timer'"),
    # Player_State is $001D on the NES, just before Enemy_State ($001E..); this port's
    # sprite_state_* table starts at $0029, and $0028 behaves exactly like the NES byte:
    # 0 on the ground, 1 rising, 2 falling, 3 for the 87 frames of the flagpole slide of
    # every cleared level. Over 40 replays with bricks, 328 of the 331 +50 score steps
    # during play happen at 1 -- the head striking the brick from below.
    Candidate("jump_airborne", 0x0028, "|u1", "Player_State",
              "0 on the ground, 1 jumping, 2 falling, 3 flagpole slide; same name as "
              "the NES variable. Lets BlockSmashed require the player to be airborne"),
    # The object tables have one entry per slot: slots 0-8 hold enemies, slot 9 is the
    # one the game keeps for the power-up. The shipped table stopped at slot 7. Each
    # address was read on every frame of every recording and compared with the picture
    # (boxes drawn at the positions sit on the objects).
    *candidate_array("sprite_onscreen_flag", 0x0010, 10, "|u1", "Enemy_Flag",
                     "slot in use (not a visibility flag); 8 and 9 added", first=8),
    *candidate_array("sprite_number", 0x001C, 10, "|u1", "Enemy_ID",
                     "object id per slot; 8 and 9 added", first=8),
    *candidate_array("sprite_state", 0x0029, 10, "|u1", "Enemy_State",
                     "object state per slot; 8 and 9 added", first=8),
    *candidate_array("sprite_pageloc", 0x0079, 10, "|u1", "Enemy_PageLoc",
                     "page (256 px) of the object's X position in the level"),
    *candidate_array("sprite_x", 0x021A, 10, "|u1", "Enemy_X_Position",
                     "X position within the page; the column on screen is "
                     "256 * page + x - (256 * scroll_x_high + scroll_x_low)"),
    *candidate_array("sprite_y", 0x0238, 10, "|u1", "Enemy_Y_Position",
                     "Y position within the vertical page"),
    *candidate_array("sprite_y_high", 0x00BC, 10, "|u1", "Enemy_Y_HighPos",
                     "vertical page: 1 is the picture, 0 above it, 2 and more below"),
    Candidate("player_x_posLo", 0x0219, "|u1", "Player_X_Position",
              "X position of the player within the page (the page is 'player_x_high'); "
              "same name as the NES variable. The shipped 'player_x_low' ($5E) is not "
              "a position"),
    Candidate("player_y_screen", 0x00BB, "|u1", "Player_Y_HighPos",
              "vertical page of the player: 1 in the picture, 0 above, 2 and more "
              "below; same name as the NES variable"),
    Candidate("player_y_pos", 0x0237, "|u1", "Player_Y_Position",
              "Y position of the player within the vertical page; same name as the "
              "NES variable"),
]



# --------------------------------------------------------------------- decode tables

#: Enemy/object ids for SMB1 ($00-$36), from SMBDIS.ASM: the named constants plus the
#: ``InitEnemyRoutines`` jump table, which covers the whole range including the entries
#: that have no symbolic constant. Ids with neither a constant nor a distinguishing init
#: routine are left as ``Unknown0xNN`` rather than guessed; the validator flags any that
#: actually turn up in the data.
#:
#: Super Mario All-Stars reuses these ids verbatim in ``sprite_number_*`` (verified
#: empirically against mariostars replays: 13=PiranhaPlant, 6=Goomba, 2=BuzzyBeetle,
#: 0=GreenKoopa, 14=GreenParatroopa, 48=FlagpoleFlag, 49=StarFlag).
SMB1_ENEMY_IDS: Dict[int, str] = {
    0x00: "GreenKoopa", 0x01: "RedKoopa", 0x02: "BuzzyBeetle", 0x03: "RedKoopa",
    0x04: "Unknown0x04", 0x05: "HammerBro", 0x06: "Goomba", 0x07: "Blooper",
    0x08: "BulletBill", 0x09: "Unknown0x09", 0x0A: "GreyCheepCheep",
    0x0B: "RedCheepCheep", 0x0C: "Podoboo", 0x0D: "PiranhaPlant",
    0x0E: "GreenParatroopaJump", 0x0F: "RedParatroopa", 0x10: "GreenParatroopaFly",
    0x11: "Lakitu", 0x12: "Spiny", 0x13: "Unknown0x13", 0x14: "FlyingCheepCheep",
    0x15: "BowserFlame", 0x16: "Fireworks", 0x17: "BulletBillCheepCheepFrenzy",
    0x18: "StopFrenzy", 0x19: "Unknown0x19", 0x1A: "Unknown0x1A",
    0x1B: "ShortFirebar", 0x1C: "ShortFirebar", 0x1D: "ShortFirebar",
    0x1E: "ShortFirebar", 0x1F: "LongFirebar",
    0x20: "Unknown0x20", 0x21: "Unknown0x21", 0x22: "Unknown0x22",
    0x23: "Unknown0x23", 0x24: "BalancePlatform", 0x25: "VerticalPlatform",
    0x26: "LargeLiftUp", 0x27: "LargeLiftDown", 0x28: "HorizontalPlatform",
    0x29: "DropPlatform", 0x2A: "HorizontalPlatform", 0x2B: "PlatformLiftUp",
    0x2C: "PlatformLiftDown", 0x2D: "Bowser", 0x2E: "PowerUpObject",
    0x2F: "VineObject", 0x30: "FlagpoleFlagObject", 0x31: "StarFlagObject",
    0x32: "JumpspringObject", 0x33: "BulletBillCannon", 0x34: "WarpZoneObject",
    0x35: "RetainerObject", 0x36: "EndOfEnemyObjects",
}

#: Moving platforms and lifts. They live in enemy slots but are scenery, not enemies.
SMB1_PLATFORM_IDS = frozenset(range(0x24, 0x2D))

#: Items, scenery and end-of-level objects that occupy an enemy slot.
SMB1_ITEM_SCENERY_IDS = frozenset({0x16, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x35, 0x36})

#: Spawner / control objects that occupy an enemy slot without ever being drawn, and
#: must not produce Enemy_* events. The frenzy spawners (0x17, 0x18) churn through a
#: slot a frame at a time. The warp-zone trigger (0x34, ``WarpZoneObject`` in
#: SMBDIS.ASM) waits in its slot until the player reaches it, then makes the warp pipes
#: appear and erases itself.
SMB1_SPAWNER_IDS = frozenset({0x17, 0x18, 0x34})

#: The two ids a Bullet Bill can occupy: 0x08 when spawned by a frenzy and 0x33 when
#: fired from a cannon. Both are the same object -- measured over 120 mario replays,
#: runs of either id move at a median 1.5 px/frame, and 0x33 accounts for the large
#: majority (331 flying runs vs 90 for 0x08; on mariostars 283 vs 43).
#:
#: A bullet whose position is the same on every frame of its track gets no row; see
#: ``generator._is_flying_bullet``.
SMB1_BULLET_IDS = frozenset({0x08, 0x33})

#: SMB1 ids that are projectiles rather than enemies proper. Bullet Bills are NOT here:
#: they are stompable, damage the player on contact, and behave as enemies. Bowser's
#: flame cannot be defeated and stays a projectile.
SMB1_PROJECTILE_IDS = frozenset({0x15})

#: The Piranha Plant, which hides inside its pipe for part of its cycle.
SMB1_PIRANHA_ID = 0x0D

#: Everything that is NOT an enemy for the purposes of Enemy_* events.
SMB1_NON_ENEMY_IDS = (
    SMB1_PLATFORM_IDS | SMB1_ITEM_SCENERY_IDS | SMB1_SPAWNER_IDS | SMB1_PROJECTILE_IDS
)


#: Existing data.json keys whose names are wrong, with the disassembly's actual symbol.
#: The addresses are correct, so the keys are kept as aliases; this only records the truth
#: for documentation.
MISLABELLED = {
    "player_powerup": "($0578) NOT the power-up state -- holds unrelated values such "
                      "as 82 and 107; use player_status ($0756)",
    "star_power_timer": "($0553) NOT the star timer -- holds constants, never counts "
                        "down; use star_timer ($07AF)",
    "current_level": "($075F) the world number, from 0: the names of this key and of "
                     "current_world are swapped",
    "current_world": "($0760) the area number within the world",
    "player_screen_number": "($0012) the same byte as sprite_onscreen_flag_2",
    "player_x_low": "($005E) not the low byte of the player's X; use player_x_posLo "
                    "($0219)",
    "sprite_onscreen_flag_{k}": "the slot-in-use flag (Enemy_Flag), not a visibility "
                                "flag; visibility is read from the positions",
    "world ": "the key ends with a space",
}
