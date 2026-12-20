# Game reports (issue tracker)

Single record of the `game report` issues: what each reporter gave us, what we asked
for, and where the report stands. A report is answered (thanked, with the follow-up ask
stated) and then closed; the row stays here as the tracking list until the report
graduates into a profile (then `docs/PORT_CHECKLIST.md` and the profile's own header take
over) — do not copy the facts elsewhere. Update the row in place when the state changes
(a closed issue whose reporter comes back with the asked-for log is reopened for the
chase).

Last checked: 2026-12-06.

| Issue | Game | Title ID | Device | App version | What the report says | Asked / status |
|---|---|---|---|---|---|---|
| [#239](https://github.com/zFitness/nx2androidX/issues/239) | Into the Breach | `010057D00B612000` (v1.2.27) | Retroid Pocket Duo (Adreno 722) | alpha06 | Plays through, steady 60; screenshot + log attached; credits OK | Complete report — profile candidate |
| [#235](https://github.com/zFitness/nx2androidX/issues/235) | Shepherd's Crossing | `010055D01B67C000` (v1.0.0) | POCO F1 | alpha06 | Runs smoothly, but freezes after the Redfox fight and after the credits | Waiting for a log at one of the two freeze points |
| [#234](https://github.com/zFitness/nx2androidX/issues/234) | Xenoblade X Definitive | `0100453019AA8000` (v2.0.0) | vivo V30 5G | not given | Self-contradictory: frame-rate field "not boot", state "plays through" | Waiting for the reporter to say which, plus log and app version |
| [#217](https://github.com/zFitness/nx2androidX/issues/217) | Captain Toad: Treasure Tracker | `01009BF0072D4000` (v1.4.2) | Snapdragon 7 Gen 4 | alpha04 | Tilt/gyro worked in 0.4.0-alpha03, gone since alpha04 | Told them the Motion row (pause menu → Game tab) is the switch now; asked to retest on alpha07 |
| [#200](https://github.com/zFitness/nx2androidX/issues/200) | High On Life | `0100C1101EE5A000` (v1.0.5) | Retroid Pocket 6 (SD 8 Gen 2, Android 13) | alpha02 | Plays through, 30 fps stable, brief stall on entering a new zone | Complete report — playable, minor zone-load stutter |
| [#196](https://github.com/zFitness/nx2androidX/issues/196) | Kirby and the Forgotten Land | `01004D300C5AE000` (v1.1.0) | Redmi K80 | alpha03 | Plays, crashes intermittently after days of play; log attached | Log received — crash trace to be read |
| [#187](https://github.com/zFitness/nx2androidX/issues/187) | Duel Princess | `0100EDD016562000` (v1.0.0) | realme GT Neo5 (SD 8+ Gen 1) | alpha02 | Plays through, stable 60, no problems; screenshot + log attached | Complete report — profile candidate |
| [#186](https://github.com/zFitness/nx2androidX/issues/186) | Chrono Ark Deluxe Edition | `010048F0251E6000` (v1.0.7) | realme GT Neo5 (SD 8+ Gen 1) | alpha02 | "Something is missing or wrong", notes empty; 60 fps stable | Waiting for the reporter to say what is wrong (screenshot or a line) |
| [#175](https://github.com/zFitness/nx2androidX/issues/175) | Rune Factory 5 | `010014D01216E000` (v1.0.0) | Redmi 15 | alpha02 | "Starts and stops" (crash, black screen or freeze), notes empty | Waiting for which of the three it is, plus a log |

Notes:

- Every report was thanked in the thread on 2026-12-06; the comments above link the asks.
- "Complete report" = state, version, device, evidence all present: enough to start a
  profile without going back to the reporter.
- When a game here ships in a release, move its credit per the usual rule (the commit that
  added `android.tsv`) and drop the row, leaving the issue closed with a pointer to the
  release.
