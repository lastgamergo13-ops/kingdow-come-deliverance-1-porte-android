---
name: nx2a-build-farm
description: Run several adb-connected phones as one parallel porter build farm - the main agent takes the user's spoken game list, a download agent fetches each game from Quark Drive into .gamedump (hard links), one device agent per phone runs the headless porter build (nohup + rc file + a 90-minute cap), source fixes ride a sha256-verified hot overlay into the phone's tool tree (never an APK reinstall), and every fix lands through a worktree branch, a mandatory Mac compile gate, a PR against arm-quick and an independent CR agent. Use when building many game packs across several phones at once, or when a farm build fails and needs the fix-PR-CR loop.
---

# The build farm: many phones, one list, no wasted tokens

This skill is the protocol of a run that already happened: a spoken list of games, Quark Drive as the source,
every connected phone a build node, and the fix loop that took two real source bugs from red build to merged PR
in one afternoon. It is written to be reused as-is; the device facts in `references/device-ops.md` were measured,
not designed.

**Read only what your role needs:**

- `references/quark-flow.md` — the download agent: Quark search/download, `.gamedump` hard links, device staging.
- `references/device-ops.md` — the device agent: the exact adb/run-as/guest-env command shapes, the background
  build, the hot overlay, the disk line, the failure case library.
- `references/fix-mr-flow.md` — the fix and CR agents: worktree → Mac gate → overlay → rerun → PR → CR loop,
  with the two case studies.
- `scripts/` — the mechanical steps as commands (table below). Prefer them over re-deriving a command line.

## Roles and dispatch

- **Main agent** (one): holds the list and the state, assigns work, classifies failures, writes the summary.
  Reads `farm_state.py list` and the agents' one-paragraph reports; **never tails a device log itself**, never
  downloads, never pushes. Its context is the farm's scarcest resource.
- **Download agent** (one for the farm): loads `references/quark-flow.md` + the quarkclouddrive skill. One game
  at a time: search → download → hard link into `.gamedump/<Game>/` → record state. Reports one line per game.
- **Device agent** (one **per phone**): loads `references/device-ops.md` only. Owns its phone exclusively:
  probes it (`device_env.py`), receives the staged game, runs `run_build.py`, verifies with `verify_pack.py`,
  reports the state delta and, on failure, the failing stage + log tail. It does not fix and does not classify
  beyond the tail.
- **Fix agent** (one per failing game, as needed): loads `references/fix-mr-flow.md` + the failing file's
  context. Works in its own worktree; owns the fix, the Mac gate, the overlay and the device rerun (it may reuse
  the device agent's phone — the main agent serializes that hand-off).
- **CR agent** (one, a **separate session**): reviews the PR diff against the code with fresh eyes; approves or
  sends located comments back to the fix agent. It never edits code and never merges.

Dispatch rule: the main agent spawns agents with the smallest brief that names their role, their reference file,
and the game/device ids. Everything else they read themselves.

## The main loop

1. **The list.** The user speaks it; the main agent records each game in the state
   (`farm_state.py set-game <tid|name> status=pending`). A name without a title ID is fine at this point.
2. **Download.** The download agent fetches the next pending game into `.gamedump/<Game>/` (hard links, size
   verified) and records `status=downloaded`.
3. **Assign.** The main agent picks an idle phone (`set-device <serial> status=busy current=<tid>`) and hands the
   device agent the game. One build per phone at a time, always. The match is by build class
   (`references/device-ops.md`): a game with an Oodle/UE decode job goes only to an API ≥ 29 phone (`full`); a
   game with no host-run stage (NVN+GLSLC) may go to any phone, API ≤ 28 (`nvn_only`) included. In doubt: by
   engine type, conservatively.
4. **Build.** The device agent stages the push if the download agent has not (`quark-flow.md` §Push), runs
   `run_build.py <serial> <tid> <dump> --timeout 90`, then `verify_pack.py`. Success: `set-build` + `status=done`,
   the pack stays on the phone for the app to use.
5. **Failure → classify** (below), route, and keep the other phones building. A farm never stops for one game.
6. **Summary.** When every game is `done` or parked: one table — game, phone, minutes, shader count, pack path,
   or the failure class and where it stands (fix PR number, waiting-on-user). State file first, table second.

## Failure classes

| Class | Signs | Route |
|---|---|---|
| Disk / transient | `check_space` refusal (the Redmi's 12.1 GiB extract line), a truncated push, an adb drop | Clean the staging (`files/work/<tid>_build` leftovers, `files/tmp`), re-push if the sizes disagree, retry **once**. A second failure is environment. |
| Source bug | Compiler/linker error in tool-tree sources, a host crash with a code cause in the tail | The fix flow: `references/fix-mr-flow.md` (worktree → Mac gate → overlay → rerun → PR → CR). |
| Environment | `run-as` refused, tool tree incomplete, keys unreadable, rootfs broken, a second disk failure | **Stop that phone**, mark `set-device status=broken`, report to the user with the probe JSON. Never improvise a repair on a farm phone. A probe with `sdk` < 29 is not broken but **limited** (`nvn_only`, the TLS contract, `references/device-ops.md`): mark `status=limited` with its class noted — it keeps building games with no host-run stage; only Oodle/UE-decode games are withheld from it. |

The four cases the farm has actually met, with their first moves, are the failure case library in
`references/device-ops.md`.

## The hot overlay — the farm's core token saver

The phone compiles the host from `files/tool/` at build time, so a source fix needs **only the changed files
pushed into the tool tree** (`push_overlay.py`, sha256-verified per file) — minutes and a few hundred tokens,
against a full payload reinstall's gigabytes. **Reinstalling the APK mid-fix is forbidden**: it wipes `files/work`
and the unpack cache (one farm game lost its work area exactly that way), and it changes nothing the overlay does
not. A fix that needs a new payload is not overlayable — the farm stops for it and says so.

## Token discipline

- Sub-agents load only their own reference file; the main agent loads none of them.
- Mechanical steps are scripts, not prose: state writes, probes, pushes, builds, verifies are one command each.
- Agents report **state deltas and failure summaries**, not narration. Logs stay on the device and in
  `files/tmp/farm/`; only tails travel.
- The build's polling prints a line only when the progress line changes; a 90-minute build is ~20 lines, not 180.
- No agent re-reads the repository to re-derive what `references/` already fixes.

## Hard constraints

- **`arm` is frozen** (AGENTS.md §3): farm PRs target `arm-quick`, always. No farm commit touches `arm`.
- **Keys are never printed** — existence checks only; game files only ever in `.gamedump/<Game>/`, hard-linked.
- **Never reinstall the APK** in the fix loop; the hot overlay is the only way code reaches a farm phone.
- **Zero UI automation**: every device step is adb + run-as; no tapping, no `input`, no screen scraping.
- **The 90-minute cap is real** (the Kirin's rewrite alone took 37). A timeout is a finding, not a bigger number.
- **One build per phone**, and the farm owns the phones it builds on — no app use mid-build.
- Commits: only when the fix flow says so, Conventional Commits, `python3 .githooks/commit_msg.py` self-check.
- Merges: only on the CR agent's explicit approve plus a green gate and rerun, and the maintainer's go-ahead.

## Scripts

All in `scripts/`, python3 stdlib only, each with a full `--help`. adb resolves
`tools/platform-tools/adb` → `~/Library/Android/sdk/platform-tools/adb` → PATH; the package defaults to
`com.nx.arm`.

- `farm_state.py init|list|set-game|set-device|set-build|set-fix` — the state file
  (`~/.local/state/nx2a/farm/state.json`; `NX2A_FARM_DIR` relocates it, e.g. to the gitignored `/.farm/`).
- `device_env.py <serial> [--manifest overlay.json]` — the phone's capability JSON: model/API/run-as/keys
  placement/disk/tool-tree integrity, and whether a fix's files are already in place.
- `push_overlay.py <serial> <overlay.json>` — changed files → `/data/local/tmp` → `run-as cp` into `files/tool/`,
  sha256-verified per file.
- `run_build.py <serial> <tid> <dump...> [--timeout 90]` — the nohup build, rc polling, the cap, the log tail.
- `verify_pack.py <serial> <tid>` — `nx2a-data.json`, `runtimes/<tid>/libdmhost.so`, the shader count from the log.

## State

One JSON document, four sections — `games`, `devices`, `builds`, `fixes` — is the whole farm's memory. The main
agent reads it at every step and trusts it over its own recollection; every agent writes its delta the moment the
step ends, so a crashed session resumes from `farm_state.py list`, not from chat history.
