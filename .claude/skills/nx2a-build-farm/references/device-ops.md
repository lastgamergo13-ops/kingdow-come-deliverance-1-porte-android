# Device operations: the exact command shapes the farm runs on every phone

Everything here ran on the farm's phones (a Redmi and a Huawei P30 Pro among them). The scripts
(`scripts/device_env.py`, `push_overlay.py`, `run_build.py`, `verify_pack.py`) wrap these shapes; read this when
a script fails or a step has to be run by hand.

## adb and the app

- adb resolves in this order: `<checkout>/tools/platform-tools/adb` → `~/Library/Android/sdk/platform-tools/adb`
  → `PATH`. Every command takes `-s <serial>`; the farm never relies on "the only connected device".
- Package: `com.nx.arm`. The app's files: `F=/data/user/0/com.nx.arm/files` (via `run-as com.nx.arm`, never
  `adb root`).

## Two build classes: `full` (API ≥ 29) and `nvn_only` (API ≤ 28)

Every farm phone builds, but not every phone builds everything:

- **API ≥ 29 → `full`**: builds every game.
- **API ≤ 28 → `nvn_only`**: builds only games whose port has **no host-run stage** — the NVN+GLSLC kind
  (Silver Pines is the proven one), where the phone only compiles and never runs a dmhost tool. Games with an
  **Oodle/UE decode job** need a dmhost run (the game's own Oodle decoder, `DM_OODLE_JOB` / the uepak host) and
  are `full`-only.

The root cause, kept from the P30 Pro's three rounds (API 28): the host's TLS contract puts the guest thread
slot block in bionic's `TLS_SLOT_APP` (`tpidr_el0[2]`, `loader.c:106`, in-use check at `loader.c:124`); bionic Q
is the first that documents the slot as the app's, on P and earlier it is bionic's **errno slot**. So the API 28
phone **compiles** fine (202 sources, 0 failures) and initializes NVN — what dies is every *run* of a dmhost
tool host, decoder init hitting the errno slot. Compiling never runs the host; Oodle/UE decode always does.

Telling a game's class: look for an Oodle/UE decode job in its build chain (the profile's engine, the port log's
Oodle/uepak stages). When in doubt, treat the game as `full`-only — the conservative dispatch rule is the main
agent's, by engine type (SKILL.md). `device_env.py` reports `sdk` and the derived **`build_class`**
(`full` | `nvn_only`).

The app's **minSdk 29 stays** (`fc871b8f`): it gates where the app can *run* a game, a different question from
which phone can *build* one.
- The tool tree is `$F/tool/` (`porter/phone_cli.py`, `nxnative/dm/**`, `toolchain/`, `pylibs/`, `tools/`), the
  rootfs `$F/rootfs/`. Packs land in `$F/ports/<name>-data/` (`nx2a-data.json`, `shaders.dmsv`, the profile, the
  icon); a game's runtime lands in `$F/runtimes/<tid>/` (`libdmhost.so` + the adrenotools hooks).
- `run-as` works on every farm phone. OEM differences that shaped the flows:
  - **Redmi**: `run-as` cannot read `/sdcard` at all, but reads `/data/local/tmp`. Keys and overlays therefore go
    through the app-private copy / the `/data/local/tmp` staging.
  - **Huawei P30 Pro (API 29)**: `run-as` reads `/sdcard` directly. `/data/local/tmp` works here too, so the farm
    uses it uniformly.

## Keys (never printed, never committed)

- The shared copy sits at `/sdcard/Download/prod.keys` on every phone (pushed once, by hand).
- A phone whose `run-as` cannot read `/sdcard` (the Redmi) keys the porter from the app-private copy
  `files/import/prod.keys` (mode 0600, the same folder the app itself imports into).
- The porter takes the path with `-k`; `run_build.py` probes the two in that order. Only existence is ever
  checked (`test -r`), the content is never read into a log, a state file, or a chat.

## Profiles, zero UI

The 216-game profiles zip (cut from the merged tree by `devtools/profiles_zip.py`) imports with no tapping:

```sh
adb -s <serial> push nx2arm-profiles-r*.zip /data/local/tmp/farm/
adb -s <serial> shell run-as com.nx.arm sh -c "cp /data/local/tmp/farm/nx2arm-profiles-r*.zip files/tmp/"
# guest env (below), then:
python -m porter.phone_cli profiles import /data/user/0/com.nx.arm/files/tmp/nx2arm-profiles-r*.zip
```

A single game profile can be topped up the same way: `devtools/profiles_zip.py --games <folder holding one
<tid>/ profile> --out one.zip`, then the same import. The app must not be running a port while a farm build
runs on the phone; the farm owns the phone.

## The guest environment and the runner script

The headless tools run with the app's own guest environment (`Env.kt`'s guestEnv(), as
`devtools/device_cli.py` carries it): `PATH` = tool tree clang/bin + toolchain/bin + rootfs usr/bin, `HOME`,
`TMPDIR`, `PYTHONHOME`, `PYTHONPATH` (pylibs), `LD_LIBRARY_PATH` (toolchain lib first, then the rootfs),
`SSL_CERT_FILE`, `NX2A_HOME`, `NX2A_NDK`, `NX2A_REPO` = the tool tree, `NX2A_CONFIGS`, `NX2A_TOOLCHAIN`,
`DOTNET_ROOT`, `NX2A_NX_EXTRACT`, `NX2A_WORK` = `files/work`, `NX2A_RUNTIMES` = `files/runtimes`,
`NUGET_PACKAGES`, and the DOTNET/PYTHON switches. `NX2A_PLAYER_API_REVISION` stays unset: the app sets it, and a
hand-set value makes the porter refuse to work.

Every guest command is written as a script into the app's temp folder and run there (adb shell's nested quoting
breaks easily; one `cat > f` once wrote a file to the wrong place and broke the phone's compiler):

```sh
adb -s <serial> shell run-as com.nx.arm sh -c "cat > /data/user/0/com.nx.arm/files/tmp/nx2a_run.sh" < script
adb -s <serial> shell run-as com.nx.arm sh /data/user/0/com.nx.arm/files/tmp/nx2a_run.sh
```

## The background build (run_build.py's shape)

The build line is the app's own (`PortRunner.kt`): `python -m porter.phone_cli port <dump> -k <keys>
--progress lines --app --language system`. Backgrounded, with an rc file and a log:

```sh
( /system/bin/nohup $LOADER $PYTHON -m porter.phone_cli port <dump> -k <keys> \
    --progress lines --app --language system; echo $? > build-<tid>.rc ) </dev/null >>build-<tid>.log 2>&1 &
echo $! > build-<tid>.pid
```

- `$LOADER` = `files/rootfs/usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1`, `$PYTHON` =
  `files/rootfs/usr/bin/python3.13`. The guest program is invoked **through the loader explicitly**: the rootfs's
  own launcher binaries carry a stale INTERP pointing at the fexdroid loader, so calling them by name fails or
  picks the wrong loader. The same trap rules out the rootfs's `nohup`/`sh` — `nohup` here is `/system/bin/nohup`.
- The subshell's fds all point at the log and `/dev/null`: adb shell waits for its pipes, and an inherited pipe
  would hang the launching call for the whole build.
- Polling: `run-as com.nx.arm sh -c "cat .../build-<tid>.rc"`; the pid's liveness (`kill -0`) only guards against
  a wrapper that died without writing its rc. The log tail (`tail -n 5`) is the progress line source.
- Kill on the 90-minute cap: `run-as com.nx.arm sh -c "pkill -f porter.phone_cli"` plus the recorded pid. One
  build per phone, so the pattern matches exactly one build.
- **The 90-minute cap** is real: the rewrite stage alone took 37 minutes on the Kirin (the Huawei). A build that
  needs longer is a finding, not a number to raise silently.

## The hot overlay (never reinstall the APK)

The phone compiles the host from the tool tree's sources at build time, so a source fix only has to land in
`files/tool/<relative path>`:

```sh
adb -s <serial> push <file> /data/local/tmp/farm_overlay/<name>
adb -s <serial> shell chmod 0644 /data/local/tmp/farm_overlay/<name>
adb -s <serial> shell run-as com.nx.arm sh -c "cp /data/local/tmp/farm_overlay/<name> files/tool/<relative path>"
# verify: sha256 of the landed file must equal the local one
adb -s <serial> shell run-as com.nx.arm sh -c "sha256sum files/tool/<relative path>"
```

`push_overlay.py` does this per manifest with the sha256 check. **Reinstalling the APK is forbidden in the fix
loop**: it wipes `files/work` and the unpack cache, and one farm game died exactly that way (the work area was
gone under a running investigation).

## Disk

`adb -s <serial> shell df -k /data`. The porter's own `check_space` stops a port whose volume cannot hold the
build plus the pack; on the Redmi at 92% full that line was 12.1 GiB for the extract stage. The farm's answer is
not a bigger phone: clean the staging first (`files/work/<tid>_build` leftovers of failed runs, `files/tmp`),
then retry once. A second refusal is an environment stop — report it, do not delete anything else.

## Failure case library (what the farm has actually met)

1. **Static-assert merge conflict** — two batches each green alone, red merged (the `pkey` assert at 1000 vs the
   new fields at 1008). Caught by the Mac compile gate on the *rebased* branch. Case study:
   `references/fix-mr-flow.md`.
2. **API-30 symbol as a strong reference** — `ANativeWindow_setFrameRate` linked directly; on the API 26–29
   phones the linker refused `libdmhost.so` at load (`CANNOT LINK`), the P30 Pro's OT0 port dying at the UE
   shader decode stage. Fix pattern: `dlsym` like the APerformanceHint family. Only the old phone in the matrix
   catches this — a fix is not green until it builds on the oldest phone.
3. **Extract disk check on a 92%-full phone** — clean staging, retry once (above).
4. **Work area wiped by an APK reinstall** — the reason the overlay flow exists; never reinstall mid-fix.
