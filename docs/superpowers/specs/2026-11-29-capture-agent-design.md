# Capture agent: design

Date: 2026-11-29. Status: approved by the owner ("build it with option 1").

## Why

During a match nobody wants to tap every goal on `/hq`. The PS4 picture is available on the MacBook through the AVerMedia GC311G2 capture card (a UVC webcam). The agent reads the score from the picture, logs goals automatically and cuts a short clip of each goal for the big-screen replay and `/highlights`.

## What was found in the test footage

`_testFootage/EA Sports FC 24 - PS4 Slim gameplay.mp4` is a full Barcelona v Real Madrid match at 640x360, 30 fps, 16 minutes.

- **The score display sits top left.** It shows a league logo with the match clock under it, team codes or crests that alternate, and two stacked white score boxes: home on top, away below. Its style depends on the league (LaLiga here), and the owner's nights mix leagues.
- **Text recognition works.** macOS Vision (`VNRecognizeTextRequest`, the Live Text engine) reads the clock and both scores from a crop of the top-left 22% x 18% of the frame in about 45 ms. Read once a second through the whole match, it gave the right sequence: 0-0, 0-1, 1-1, 2-1, 2-2, 2-3. There were single-frame misreads, for example the clock read as "79-87".
- **The display is hidden during celebrations and replays,** for 10 to 45 seconds after every goal. The new score appears only when play restarts. The goal happens just before the display disappears.

## Approaches

1. **macOS Vision text recognition (chosen).** No templates, works with any league's display style, offline and free. It runs on macOS only, which is the main machine.
2. Digit templates with OpenCV (the original CLAUDE.md plan): rejected, because it needs templates for each display style and the nights mix leagues.
3. A vision AI model every few seconds: rejected for score reading because of cost, internet and the API key. It's kept for naming scorers later.

## Design

- **A separate program:** `python -m capture.agent`, run next to FIFA HQ, with its code in `capture/`. It talks to the existing API with `X-PIN` and only logs goals while a match is live on `/hq`.
- **One ffmpeg process per run, with two outputs:**
  - Video and audio as 2-second H.264 segments (VideoToolbox), kept as a rolling buffer of a few minutes, plus a CSV segment list with each segment's start and end time.
  - The top-left crop, scaled up and sent through a pipe twice a second for reading.
- **Input** is the capture card (avfoundation, by name) or, for testing, a video file (`--file`). Files are processed as fast as the machine allows. All timing uses the stream's own clock (frame number / frame rate), never wall time, so fast file runs behave like live ones.
- **Reading a frame:** Vision returns text boxes, which are parsed like this:
  - the clock is `mm:ss`;
  - the scores are 1–2 digit texts in the right half of the crop, with the upper one home and the lower one away.
  - The display counts as visible when the clock is read.
- **Accepting a goal:**
  - Only a score exactly one higher on one side than the accepted score counts.
  - It must be read consistently for at least 3 seconds of stream time, in at least 3 readings.
  - The first stable reading after a match starts sets the baseline. Normally that's the server's score at kick-off.
- **Goal timing:** the goal time is the start of the last stretch of at least 3 s where the display was hidden, between the last sighting of the old score and the first sighting of the new one. Without such a stretch, it's 10 s before the new score was first seen. The minute is the clock minute last read before that moment, plus one, which is how FC shows minutes.
- **On a goal:**
  - If the live match on the server already has that many goals for that side (someone tapped it), the agent doesn't add one. It attaches the clip to the newest goal on that side that has no clip.
  - Otherwise it posts `{"type": "goal", "side", "minute", "source": "auto"}` to `/api/live/events`.
  - Results stay provisional until confirmed on `/hq`.
- **Clips:** from 15 s before to 8 s after the goal time, joined from the buffered segments without re-encoding into `data/clips/m<match>_<home>-<away>_<n>.mp4` (H.264, faststart), then attached with `POST /api/events/{id}/clip`. The clip is cut once the stream has passed the end time.
- **Settings:** a `capture` section in `data/config.json`, with defaults in code:
  - `device` (name contains "GC311", or an index)
  - `crop` (0, 0, 0.22, 0.18)
  - `read_fps` 2, `segment_seconds` 2, `buffer_minutes` 5
  - `before` 15, `after` 8, `hold_seconds` 3
- **Helpers:** `--list-devices` lists the capture devices, and `python -m capture.calibrate` saves the crop it reads and prints what Vision sees, for checking the crop on the real 1080p picture.
- **Dependencies:** `pyobjc-framework-Vision` and `pyobjc-framework-Quartz`, macOS only, in `requirements.txt` with a platform marker. ffmpeg comes from Homebrew.

## Non-goals (this round)

- Naming scorers or reading cards (the vision AI model, tier 2).
- Windows.
- Detecting kick-off or full time automatically; `/hq` still starts and ends matches.
- Correcting a score that goes down.

## Tests

- **Unit:** `tests/test_capture.py` covers the parser (from recorded Vision output), the tracker, segment selection and the client. None of these need Vision.
- **End to end:** run the agent with `--file` on the test footage against a scratch FIFA HQ with a live match. Expected: 5 auto goals in the order away, home, home, away, away, each with a clip that contains the goal.
