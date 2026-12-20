# The Quark flow: search → download → .gamedump hard link → device staging

The download agent (one for the whole farm) runs this. It calls the **quarkclouddrive skill** for every Quark
operation — that skill owns auth, install checks and the CLI's rules; this file only fixes the farm's shape on
top of it. Read it before the first call of a session.

## The quarkclouddrive rules the farm lives by

- Before the first CLI call after each user input: `bash scripts/install.sh` (the skill's own gate), and pass
  `--session-input "<the user's original words, verbatim>"` and one `--session-id` of the form
  `{unix-seconds}-{6 random alnum}` reused for the whole farm session.
- Search: `node scripts/quark-drive.cjs search --keyword "<game name> <dump words>" --stdout-only` — the farm
  searches as an intermediate step (it needs the FID, not a table), so `--stdout-only` is mandatory. Keep the
  user's game name and the dump-type words (NSP / XCI / NSZ) in the keyword. **No result: report it, never
  reword the search yourself** (the skill's hard rule); the user adjusts the name.
- The full results land in an artifact JSONL; pick the entry by name and size from there, not from a preview.
- Download: `node scripts/quark-drive.cjs download --fid <FID> --output-dir <staging dir>`. Multi-file dumps
  (base + update + DLC) download one call per FID into the same staging folder.

## Into .gamedump (hard links, never copies)

Game files live only in the main checkout's `.gamedump/<Game>/` (AGENTS.md §4):

```sh
mkdir -p .gamedump/<Game>
ln <staging>/<file>.nsp .gamedump/<Game>/     # hard link, same volume; never cp
```

- Download the staging folder onto the same volume as the checkout so the link is possible (a cross-volume
  download forces a copy — move the staging, not the rule).
- After linking, every file has at least two links; only then may the staging entry be removed (the unlink keeps
  the data alive). Never delete the last link of a dump without asking the user.
- Verify the size against the search artifact (`stat -f %z` vs the listed bytes) before linking; a truncated
  download porters as a "broken dump" hours later.

## Push to the phone's staging

The porter on the phone reads the dump from a folder the app's uid can read. Probe once per phone
(`device_env.py` reports `keys.sdcard_run_as`, the same probe answers for staging):

- `run-as` reads `/sdcard` (Huawei): stage at `/sdcard/Download/farm/<Game>/`.
- `run-as` cannot read `/sdcard` (Redmi): stage at `/data/local/tmp/farm/<Game>/` and `chmod -R a+rX` after the
  push (the files arrive owned by `shell`).

```sh
adb -s <serial> push .gamedump/<Game>/. <staging>/<Game>/
adb -s <serial> shell chmod -R a+rX <staging>/<Game>
```

Then verify on the device: every file's byte count equals the local one (`stat -c %s` / `wc -c` per file, or a
spot check of the largest plus the total). A farm build that starts on a half-pushed dump fails an hour in.

## Record the state delta

After each step, one `farm_state.py` call — the main agent reads state, not chat history:

```sh
python3 scripts/farm_state.py set-game <tid> status=downloaded gamedump=.gamedump/<Game> quark_fid=<fid>
python3 scripts/farm_state.py set-game <tid> status=staged assigned=<serial>
```

## Boundaries

- Game files and dumps never enter the repository, the state file, or a chat message; paths and sizes only.
- The download agent does not port, does not drive devices, and does not retry a failed download more than once
  (a second failure is reported with the CLI's own message).
- The app's own guard applies to anything under a netdisk-synced folder: a file still syncing reads as a broken
  dump — the farm downloads to a local staging dir first, never straight out of a sync folder.
