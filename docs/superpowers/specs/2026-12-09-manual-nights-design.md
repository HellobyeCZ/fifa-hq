# Manual nights: entered by hand, 7-8 pairs on 1 or 2 PS4s, corrections any time

## Why

The next nights will run without a capture card: every goal, scorer, card and result is entered by hand on /hq (laptop) or /remote (phone). The user expects 7 or 8 pairs, 1 or 2 PS4s, and wants to choose between everyone going to the playoffs and only the best 3 of each group, and between each group on its own PS4 and both groups sharing both. Because everything is typed, mistakes will happen: any goal, scorer, card or result must be correctable afterwards, even after later rounds were played.

## What exists today (don't rebuild)

- Formats: `groups_knockout` with `advance` 1-4; for 8 pairs, 2 groups of 4 with `advance: 4` (everyone to quarter-finals, plus 5th-8th place) or `advance: 3` (group winners to the semis, 2nd v 3rd quarter-finals); 7 pairs with `advance: 3`. `third_place`, `fifth_place`. `engine.options(n, ...)` lists formats with match counts and times; the Teams tab chooses one.
- `consoles` setting 1 or 2; `engine._plan` puts each scheduled match on whichever console frees first; `assign_consoles` at generate and when `consoles` changes.
- Entry: live match with quick goal buttons and a scorer sheet (G/H, keys 1..n), cards, end and confirm; "Enter the result without live tracking" on a scheduled fixture; for a played match under Fixtures: "Save corrected result", a scorers form and an events list; reset to not played. Undo for the last action.
- `engine.resolve` re-fills only matches still `scheduled`, so a corrected group result never changes the teams of a playoff match already played (the behaviour the user chose: keep, just warn).
- Capture-card parts in /hq: upload a match video, clips, "auto" and "colour from the video" labels, controller-colour links per match, help text about the card.

## Goals

1. **Manual-only switch.** A setting `results_by` = `hand` | `card` (default `card` keeps today's behaviour for existing data; a new tournament set up after this change defaults to `hand`). With `hand`, /hq and /remote hide everything that needs the capture card: video upload, clips and clip links, "auto" and "colour from the video" labels, the colour links section and colour chips in the goal dialog, capture help text. The TV still shows goal and full-time banners from what is entered, with no replays.
2. **Formats, asked as two plain questions** on the Teams tab for 7-8 pairs (other counts keep today's list):
   - Who goes to the playoffs: everyone, or the best 3 of each group (the best 2 and group winners only stay available as further options).
   - With 2 PS4s: each group on its own PS4 (Group A on PS4 1, Group B on PS4 2), or both groups share both PS4s (today's behaviour). Playoffs always use both PS4s.
3. **Everyone through with 7 pairs** (groups of 4 and 3): the 4-group's 4th slot exists, the 3-group's 4th is a bye, so the winner of the group of 4 goes straight to the semi-finals and the other six play three quarter-finals (same crossing as 8 pairs). With `fifth_place`: the two quarter-final losers with the best group places play for 5th; the third finishes 7th (shown in the final placings).
4. **One-screen match sheet** for manual entry, the same on /hq and /remote, for a live match or a played one: the score; one line per goal with scorer (the pair's two players, or own goal), optional minute, optional in-game footballer; cards (yellow or red against a player); extra time or penalties with the shoot-out score; a note; one Save. Quick goal buttons during a live match stay as they are.
5. **Corrections any time.** In hand mode every played match opens the same sheet, so any goal, scorer, card or result can be changed at any point of the night. When a correction changes a group's order after its playoff slots were filled by played matches, /hq shows a warning naming the group and the pair, e.g. "Group A has changed since the playoffs were drawn: Kuba & Petr are now 2nd but played their quarter-final as A3." Played matches stay as they are; the warning goes away if a later correction restores the order.

## Non-goals

- Changing playoff pairings automatically after a correction (the user chose keep and warn).
- New formats for other team counts; league formats; more than 2 PS4s.
- Removing capture code: it stays for `results_by = card`.

## Anti-goals

- Losing a correction silently: every save confirms with a toast and keeps the existing undo where it applies.
- A form that takes longer than today's quick buttons during a live match.

## Approaches considered

- **One setting plus a shared match sheet (chosen).** One switch hides the card parts; one sheet serves entry and correction on laptop and phone.
- **Separate "manual app" page.** Duplicates /hq; rejected.
- **Re-drawing the playoffs on corrections.** Rejected by the user (keep, just warn).

## Details settled with the user

- Keep played playoff matches on a correction, warn on /hq.
- 7 pairs everyone through: bye for the winner of the group of 4; 5th place between the two QF losers with the best group places; the third is 7th.
- Results entered by hand hides the controller colours entirely (scorers are picked by name).

## Settled after the review (calls made from the user's choices, marked as such)

- **Corrections to knockout results** (my call, extending "keep, just warn"): allowed at any time like group results. The warning covers every slot of a played match whose source now resolves to a different pair than the one that played it: group positions (`S...`), winners and losers (`W`/`L`), and the 7-pair 5th-place pick. E.g. "Quarter-final 1 has changed since Semi-final 1 was played: Ota & Eva won it, but Kuba & Petr played the semi-final."
- **Card mode keeps today's screens** (my call): the match sheet is used when results are entered by hand. With the capture card, the confirm view, the Fixtures correction forms, colour chips and clips stay as they are.
- **What Save does** (my call): on a live match it saves the score, goals and cards and the match stays live (ended with the usual button); on a finished, a scheduled (typed in afterwards, replacing "Enter the result without live tracking") or a confirmed match, Save confirms the result, with the same checks as today (one live or finished match per PS4, a pair not in two at once for a scheduled one). Undo reverses a whole save.
- **Defaults** (my call): `results_by` is `card` for a database that already has a tournament, `hand` after Start over or in a fresh data folder.

## Left to the builder

- Where the setting and the two format questions sit on the Teams tab, and their wording (sentence case, plain).
- How group-to-PS4 is stored (in `settings.format` as e.g. `"consoles_by_group": true`, or its own setting) and how `_plan` honours it (a group match only on its group's console; the timetable stays honest about waiting).
- How the match sheet saves (one endpoint taking the whole sheet, or the existing event endpoints in order) and how undo applies to a whole-sheet save.
- How "best group places" are compared across groups of different size for the 5th-place pick (e.g. group position, then points per match, then goal difference per match).
- Tests: engine tests for the 7-pair everyone-through format and the group-to-PS4 plan; API tests for the sheet and the warning; the whole suite green.
