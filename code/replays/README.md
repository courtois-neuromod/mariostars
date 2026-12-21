# mariostars replay processing

Replays every `.bk2` of the dataset in the emulator and writes, next to it in
`sub-*/ses-*/gamelogs/`, its frame-by-frame game variables, a video, low-level features
and a summary. The pipeline is `videogames_utils.replays`, shared by the CNeuroMod
videogame datasets; what is specific to Super Mario All-Stars: Super Mario Bros. (SNES)
lives in `code/game_specific/`.

## Installation

```bash
python3.12 -m venv env
source env/bin/activate
git submodule update --init code/videogames_utils stimuli
pip install -r code/replays/requirements.txt
```

This installs the exact environment the dataset's outputs were made in: Python 3.12, the
package versions of `code/videogames_utils/requirements.lock`, and videogames_utils at the
commit the dataset records. The replay and annotation scripts check all of it before they
run, together with the dataset's own code and `stimuli`, and stop if anything differs;
`--allow-unpinned` runs them anyway, with outputs that are not reproducible.

The ROM and the integration (`data.json`, states, scenarios) are in
`stimuli/SuperMarioAllStars-Snes/`.

## Usage

```bash
python code/replays/generate_replays.py -nj -1
python code/replays/generate_replays.py -sub sub-01 -ses ses-001 --outputs variables summary
```

- `-d`, `--datapath`: dataset root (default: the current directory).
- `-o`, `--output`: where to write the outputs (default: the dataset root).
- `-s`, `--stimuli`: where the integration is (default: `<datapath>/stimuli`).
- `-nj`, `--n_jobs`: parallel jobs, `-1` for all cores (default: 1).
- `--subjects`, `--sessions`: process only these, e.g. `-sub sub-01 -ses ses-001`.
- `--outputs`: the outputs to write, any of `videos variables lowlevel summary` (default:
  all). The emulator runs only for videos, variables or lowlevel; `summary` alone is
  made from the existing `_variables.json`.
- `--force`: regenerate outputs that already exist (needed when `data.json` has gained
  variables).
- `-v`, `--verbose`: detailed logging.

At the end, every replay whose `done` flag is not set on its last frame only is listed:
it ends on the scenario's done condition otherwise, so this points at a problem with the
recording.

## Generated files

For each `sub-*_ses-*_task-mariostars_*.bk2`:

- `*_variables.json`: the game variables of `data.json`, one value per frame, and the
  buttons pressed.
- `*_recording.mp4`: the replay with its audio, at the emulator's frame rate.
- `*_lowlevel.npy`: luminance, optical flow and audio envelope, per frame.
- `*_summary.json`: one record per repetition, below.

## Summary fields

Common to the CNeuroMod videogame datasets:

| Field | Meaning |
|---|---|
| `Subject`, `Session`, `Run` | BIDS labels, e.g. `sub-01`, `ses-002`, `run-01`. |
| `Level` | The `level-` entity of the `.bk2`. |
| `Bk2File` | The `.bk2`, relative to the dataset root. |
| `IndexInRun` | Position among the run's repetitions, from 0. A repetition without a `.bk2` is counted, so numbers can be skipped. |
| `IndexGlobal`, `IndexLevel` | Position among the subject's repetitions, overall and at this level, in the order they were played, from 0. Repetitions without a `.bk2` and those of removed runs (`code/removed_repetitions.tsv`) are counted. |
| `Phase` | The protocol phase: always `practice`. |
| `Outcome` | How the repetition ended: `cleared` (the level was finished, or left through a warp zone), `failed` (the last life was lost) or `interrupted` (the recording stops in the middle of play; once in this dataset). The cause of a failure is the last `PlayerDied/*` event. |
| `Duration`, `FrameCount` | Length of the replay, in seconds and in frames. |

Specific to Super Mario All-Stars: Super Mario Bros. (SNES):

| Field | Meaning |
|---|---|
| `ScoreGained` | Points gained: `score` at the last frame minus the first. |
| `LivesLost` | Lives lost during the repetition: the number of times `lives` decreases. An extra life does not cancel a death. It is the number of `PlayerDied/*` events, except in one repetition, which has one more event than lives lost: the run ended during a fall, before the game took the life (sub-05 ses-003 w8l2 rep-002). |
| `HitsTaken` | `PlayerDamaged/*` + `PlayerDied/Enemy/*` (including legacy unsuffixed rows), hits that cost a power-up or a life. Falls and timeouts are not hits. |
| `EnemiesDefeated` | `EnemyDefeated/*` events: enemies defeated, whatever the method. |
| `EnemiesStomped` | `EnemyDefeated/Stomp/*` + `EnemyHit/*` events: stomps on an enemy, whether they defeat it or leave it in play (a Koopa into its shell, a moving shell stopped, wings removed). |
| `CoinsCollected` | `ItemCollected/Coin` events. |
| `PowerupsCollected` | `ItemCollected/Mushroom`, `ItemCollected/FireFlower` and `ItemCollected/Star`. A 1-Up has its own pickup event and is excluded from this total. |
| `StarsCollected` | Times `star_timer` goes from 0 to non-zero. |
| `BricksSmashed` | `BlockSmashed` events. |
| `DistanceTraveled` | How far into the level the player got, in pixels: the farthest position of the screen's left edge, from its position on the first frame, up to the flagpole when the level is cleared. After a death the level restarts further back, so this is not where the repetition ended. |
| `AverageSpeed` | `DistanceTraveled` over the time up to the flagpole (or the whole replay), in pixels per second. |
| `FinalTimer` | The level timer at the flagpole, or at the last frame. |
| `FinalForm` | The player's form at the end of the repetition: `small`, `super` or `fire`, from the last `PlayerState/Small`, `Super` or `Fire` row. (`player_status` is reset on a death and while the player drops into a pit.) |

`DistanceTraveled` and `AverageSpeed` are not defined as in the mario dataset, and their
values cannot be compared across the two datasets for a cleared level:

- Here `DistanceTraveled` stops on the frame the flagpole is grabbed. In mario it is read
  over the whole repetition, the walk from the flagpole to the castle included.
- Here `AverageSpeed` is that distance over the time up to the flagpole (the whole replay
  when the level is not cleared), rounded to 2 decimals. In mario it is the distance over
  the whole replay (`Duration`), not rounded.

## Refreshing contact annotations

Use the matching stimuli revision. Its game data.json must include `hit_enemy_0`,
`hit_misc_0`, `hit_misc_state_0` and `hit_box_0`. Old variables files keep the
legacy hit labels. From the dataset root, refresh both the variables and summaries
before generating annotations. The videos can be reused.

```bash
python code/replays/generate_replays.py --outputs variables summary --force
python code/annotations/generate_annotations.py -d . --overwrite --validate
```
