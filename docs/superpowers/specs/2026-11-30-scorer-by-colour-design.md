# Scorer by colour, part 1: colours on goals, colour links per match, the footballer from the game

## Why

Naming the scorer of every goal is the slowest part of a night, and the all-time stats and the banter depend on it. In 2v2 each of the four friends holds a controller with its own colour (yellow, blue, red, violet: a marker above the footballer they control). A goal credited to a colour, with the colour linked to a person for that match, names the scorer with one link per match instead of one tap per goal. The game also names the footballer who scored ("20' MBAPPE"), which is good banter ("Kuba as Mbappé").

A test on a real 2v2 recording (EA FC24 2v2 final, 720p) showed: the score display, the goal moment, the four markers and the game's scorer banner can all be read; finding the ball at the shot (to tell which marker shot) is not reliable at that quality. So this part builds what is reliable and leaves automatic colour detection for part 2, after a test on a 1080p recording from the user's own capture card.

## Goals

- Every goal can carry a **colour** (yellow, blue, red, violet) and the **footballer** who scored in the game.
- Each match can **link colours to people** (Blue = Kuba). The links change from match to match, not for the whole night.
- A goal's scorer is shown as the person when its colour is linked, otherwise as the colour ("Blue"). The footballer is shown next to it ("Kuba, as Mbappé").
- The capture agent reads the game's scorer banner after each goal and fills in the footballer by itself.
- A tap by hand always wins over anything filled in automatically.

## Non-goals

- Detecting the scorer's colour from the picture (part 2).
- Shots, big chances, cards, possession, formation (later projects).
- Mirror matches (both pairs on the same club): the agent still cannot tell home from away by the team codes there.
- PS4 2 without a capture card: colours and links work there by hand, the footballer only when typed or uploaded as a recording.

## Anti-goals

- A wrong name that looks certain. When the agent cannot read the banner, the footballer stays empty.
- Extra taps at kick-off. Links are pre-filled, and a match can be played without them.

## Approaches considered

1. **Colour on the event, links per match (chosen).** Events get `color` and `footballer`; matches get the colour links. The scorer name is filled from the link, and marked as filled from the colour so a later change of the link can follow it. Fits the existing per-event scorer model, the archive and the tallies keep using `events.player`.
2. Colours per pair for the whole night: simpler, but the user said colours change between matches.
3. Store only the person, with no colour: loses the "Blue" fallback the user asked for, and part 2 needs the colour anyway.

## Decisions

- **Palette:** red, blue, violet, yellow (the four markers seen in the recording), in that order everywhere (changed from yellow, blue, red, violet at the user's request).
- **Data:**
  - `events.color` (text, empty or one of the palette), `events.footballer` (text), `events.player_source` (empty = typed by hand, `color` = filled from a link).
  - `matches.colours` (JSON text): `{"blue": "Kuba", "red": "Petr", ...}`, a person's name per colour.
- **Filling the scorer:** when an event gets a colour, or a match's links change, every goal of that match with that colour and no hand-typed player gets the linked person as `player`, with `player_source = color`. Removing a link clears those filled-in names again. Picking a player by hand sets `player_source` empty, and later link changes leave it alone.
- **Own goals:** a colour linked to a person of the other pair counts as "own goal" for the side that benefits, as typed own goals do today.
- **Pre-filled links:** when a match is next up, each pair's links come from that pair's last match with links. If both pairs bring the same colour, that colour is left out for the second pair.
- **API:** `PUT /api/matches/{id}/colours` with `{"colours": {"blue": "Kuba"}}`; `PATCH /api/events/{id}` also takes `color` and `footballer`.
- **`/hq` and `/remote`:**
  - **Next-up and live panels:** a "Colours" row, one line per person with the four colour dots to pick from.
  - **Goal rows (scorers):** the colour dot (tap to set or change it), the footballer, and the existing player chips.
- **Display:**
  - **Scorer name everywhere** (`/hq`, `/screen` replays and takeovers, `/highlights`, the reel): the person, otherwise the colour name.
  - **Footballer:** added as "as Mbappé" where there is room (goal rows, replay captions, highlights timeline).
- **Capture agent:**
  - After a goal, it reads the full picture at 2 frames a second from 2 s to 12 s after the goal (from the video it already buffers).
  - It looks for the game's scorer banner: a minute mark ("20'") with a name beside it on the same line, minute within 2 of the goal's minute. It then sends the name as `footballer`.
  - This runs after the clip is cut, and needs no new hardware or models (the same macOS text recognition).
- **Tests:**
  - The banner reader is tested against text recorded from the 2v2 recording (no video needed in the test).
  - Colour links and filling the scorer are tested through the API functions, like `tests.test_undo`.

## Left to the builder

- Exact layout of the colour row and the dots, following the "Under the lights" design and the existing chips.
- Wording of the labels and messages, in sentence case.
- Where the banner reader lives (`capture/scorebug.py` or a new module) and its exact search area.
