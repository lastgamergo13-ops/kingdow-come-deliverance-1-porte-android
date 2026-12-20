# The launcher's SPEC

The launcher is the ARM Linux line's front door: a desktop app whose library runs the
ported games and whose build page makes new packs from a game dump. The player sees three
tabs — **Library**, **Build** and **Community** — the first two exactly like the Android
app's home, the third the publish site's config packages (the phone's community page).

## The shape we ship (decided 2026-11-28)

- **PySide6 (Qt) on the system python3.** The pages are `launcher/ui/`: library grid,
  build page, settings. Single instance by flock (`launcher.lock` in the config dir) —
  the DroidDeck tablet's gamescope makes a second window look like a shell around the
  first, so a second start must do nothing.
- **Package shapes: thin / full / toolchain / toolchain-full** (the build's switches
  decide). The 2026-11-28 decision to ship one thick AppImage recorded below was reversed
  after the profiles-import flow came back: the package line builds all four today, and
  [packaging/arm-linux/README.md](../packaging/arm-linux/README.md) documents them.
- **Target: a plain ARM64 Linux machine.** The DroidDeck tablet's Droidspaces container
  is one of those (a bare Linux userland) and needs no special casing: the launcher is an
  ordinary desktop app, reads and writes its XDG paths directly, and starts games with
  `exec` — no mounts, no bridges, no container awareness.
- **Level of ambition for the library: the two proven games.** Mario vs. Donkey Kong
  (0100B99019412000) and 13 Sentinels: Aegis Rim (01008D7016438000), both 60 fps on the
  v2 dma-buf host. A pack scanned from the library folder shows up; arbitrary dumps are
  the Build page's business, not the Library's.

## The directories on the player's machine (pure XDG, the host owns the data)

```
~/.config/nx2a/
    launcher.json                     # settings (language, ui scale)
    launcher.lock                     # the single-instance flock
    sources.json                      # each game's last port (title ID → source + options)
    porter/config.json                # the porter's own config (keys, firmware, …)

~/.local/share/nx2a/
    library/<title ID>/               # the pack is the truth; the library is fixed at the
                                      # XDG data directory — no setting moves it
        nx2a-data.json                # what the game is (name, version, title ID)
        icon.png                      # the library card's icon
        host/dmhost                   # the host binary THE PACK CARRIES (one-click run)
        mods/                         # the rewritten modules with fixups
        env.txt  settings.txt  run.sh # the launcher's entry, as on Android
        romfs/                        # only when the profile keeps its RomFS in the pack;
                                      # the app's mode points at the work folder instead
                                      # (env.txt DM_ROMFS) — see the rules below
        save/  save_device/           # the live save (the host's DM_SAVE default) and the
                                      # device save; the pack moves with its save
        saves/                        # the player's save backups (the manage menu's
                                      # before-import one); kept across rebuilds
    work/                             # the porter's running resources (NOT a cache):
        <title>_build/extract/<v>/RomFS/   # what a pack's DM_ROMFS usually points at
        romfs_zstd/<v>/                    # the zstd-packed copy, when the profile asks
    engine/nxnative/                  # the engine tree's writable copy (AppImage runs;
                                      # a checkout uses its own tree)
    firmware/                         # the imported firmware zip, unpacked flat
    configs/                          # the build configs (porter/config_store.py's root):
        edge/                         # the built-in edge config, seeded from the package
        <title ID>--<label>/          # an imported config (a fix session's, a shared package)
        .edge-seeded                  # the seed marker: a deleted edge stays deleted
    community/                        # the community page's cache: games.json (+ its fetch
                                      # stamp) and the downloaded packages on their way in

~/.local/state/nx2a/
    logs/games/<title>-<name>-<stamp>.log   # one per run, kept (run records, not data)
```

Rules the whole code holds to:

- The pack **is** the library entry: a folder copied in by hand shows on its own, a folder
  deleted by hand is gone. No index beside it.
- The pack carries its own `host/dmhost`, so **running a game depends on nothing inside
  the AppImage** — the AppImage is the factory that makes packs and the shelf that lists
  them, not a runtime the games need.
- **One thing sits outside the pack by decision**: the RomFS. It stays persistent in the
  porter work folder (`~/.local/share/nx2a/work`), and the pack's `env.txt` points at the
  real thing with `DM_ROMFS` (a profile with `romfs zstd` points at the packed folder the
  build actually produced). The library therefore has two truths: the pack's presence
  decides the list, the referenced resources decide runnability (`romfs_ready`). The work
  folder is a running resource, **not** a disposable cache.
- A build writes the pack through a `.partial` staging folder and an atomic rename into
  the library, replacing an older pack of the same game only at the end. **A failed or
  cancelled rebuild keeps the previous pack, the referenced resources, the saves and the
  settings.**
- The `DM_VK_DMABUF_ZC` (v2 zero-copy) default ships ON; `env.txt` may override, as on
  Android.
- **Touch-first interaction rules** (the tablet is the target machine): a page tab switches
  on the press (a finger's release often never arrives), a card's selection frame is the
  card's own height, and a Steam shortcut is written even while Steam runs — on the tablet
  the desktop keeps Steam alive, so refusing would mean never being able to add a game; the
  player is told it appears at Steam's next start (Steam reads `shortcuts.vdf` when it
  quits/starts).
- **Machine-level vs per-game settings, the Android app's split**: the firmware (one zip,
  optional) lives on the Settings page, unpacked flat into `DATA_DIR/firmware/` and handed
  to the porter through its own config's `firmware` key — the Build page only shows where
  it stands. The game's language is not a build option: the pack lists the game's languages
  (`languages.txt`) and the library's manage menu writes the pick into the pack's `env.txt`
  (`DM_LANG`, `launcher/packenv.py`), effective from the next run. A game with no profile
  gets the experimental port ticked for the player, with the reason on the card.
- **The build options mirror the Android build page's own**: 60 fps, touch, the
  experimental port and the low-memory mode (`--low-mem`: the shader translation runs with
  at most two workers — slower, but a machine low on memory is not killed mid-build). The
  low-memory mode and the experimental port each get a row of their own (four checks on
  one row crowd it); every option is remembered with the port and goes back on the form
  for a re-port.
- **The Build page's first card is the machine's side of a build**:
  `launcher/hostdeps.py` lists only what the package does not carry — SDL3's development
  headers and runtime, Vulkan's loader and render node, optionally FFmpeg's (cutscene
  movies); a checkout without `NX2A_TOOLCHAIN` also asks for a compiler and `glslc`,
  because there the machine is the toolchain. Each missing row says where it stands and
  one button copies the install command; a missing optional row degrades a feature and
  never disables Start — the pipeline is the authority and says why in the log. The
  installation table is the root README's “Building a game on the ARM64 launcher”.
- **The library's menus are choice sheets, never QMenus**: a QMenu is an xdg_popup on
  Wayland and gamescope's xdg_popup support kills the process, so the manage menu is a
  modal ChoiceDialog (a dim mask over the window, a centered glass
  card, the choices as rows). The manage sheet's language row shows the current language
  and opens a language sheet of its own (a nested ChoiceDialog — no popup, no inline
  list), the pick written at once; the settings dialog is frameless with our own title
  row and the window bar's drawn close control, and its interface-language picker is the
  same kind of sheet (no QComboBox either — its dropdown is an xdg_popup too).
- **The window's own chrome is minimize and close only**: it opens maximized (DroidDeck's
  compositor scales a screen-sized window, text with it) and its size is not the user's
  to change — no maximize control, no resize grips, no double-click maximize.
- **The manage menu's runtime rebuild runs in place** (no jump to the Build page): a
  choice sheet first asks which build config to compile with — the same rows the Build
  page's selector offers (`configs.choice_rows`: main, the built-in edge, the game's own
  configs), pre-selected with the config the pack records in its `built_from` (main when
  that folder is gone); an explicit `main` pick is passed as `--config main`, while no
  choice sheet pick would mean the porter's own fallback. The porter then runs on the
  Build page's machinery off-screen while the card shows a walking-dots busy state and
  Run waits; a toast (auto-closing, never modal) carries the end — a cancel the player
  did themselves stays quiet. The rebuild uses the profile the pack itself carries;
  there is no profile fingerprint check and no drift question.
- **The manage menu's re-port only fills the form**: the remembered source file and the
  last port's options go back on the Build page and the player is taken there — nothing
  starts by itself. A pack with no remembered source, or one whose source file is gone,
  stays in the library with a toast that says why.
- **The manage menu's log export bundles the game's run logs** (the per-run files under
  `~/.local/state/nx2a/logs/games/`) into one zip in a folder the player picks — a single
  file travels well (a chat, an issue). A game with no logs gets a message instead.
- **The manage menu's save export and import speak the Android app's package**: a zip of
  the live save (`save/`, plus `save_device/` when the game mounts one) under one folder
  named after the package, so a save travels between the phone and the Linux machine
  unchanged (the format is the Android app's `SaveBackup`). An import refuses a package
  whose name carries another game's title ID, backs the current save up into the pack's
  `saves/` (`<stamp>-before-import.zip`), and swaps the new tree in with
  stage-and-rollback. Both wait for the game to stop: the host commits the save
  periodically, and a tree copied mid-commit is not a save.
- **Deleting the game data removes the pack and the game's work folder**
  (`work/<title ID>_build/`: the RomFS extraction the pack's `DM_ROMFS` points at, the
  packed RomFS copies, the shader work) — the confirm dialog says so, and the remembered
  port source and the run logs stay. Removing from the library (the rename-away) touches
  neither the pack's files nor the work folder.

## The build configs (decided 2026-12-04)

The porter's configs root (`porter/config_store.py`) lives at
`~/.local/share/nx2a/configs/`, next to the library. `runner.porter_env` injects it as
`NX2A_CONFIGS` into every porter child (and `run_text`/`run_json`), so the build page's
picker and the porter's `--config` resolution read the same variable — an override lands
both on the same folders. The folder is created lazily on first use (the seed, an
import); the picker lists an empty one happily.

- **The Build page's options card carries a 构建配置 selector** (a button opening a
  choice sheet — a QComboBox's dropdown is an xdg_popup, which gamescope kills): **main**
  (the default; no folder, no `--config` flag), **edge** (the built-in upstream-merge
  config, listed while a valid one sits in the configs folder), then the inspected game's
  own configs (`config_store.list_configs` on the title ID the inspect read; an
  experimental port with no configs simply leaves the two built-ins). The choice is a
  per-game option: it persists in `sources.json` with the rest and comes back on a
  re-port. A choice whose folder is gone falls back to main at the next inspect (a
  per-game choice is kept while no game is read, so the re-port's prefill survives until
  then), and Start refuses with a message if it vanishes mid-way — never a silent build
  with another config.
- **A picked config that drifts shows the app's badge words** (`config_store.drift`
  against the porter root — the tree the build runs from): a small note beside the
  selector, and the same badge on the settings page's rows.
- **Settings → 构建配置 manages the folders**: main (built in, not deletable), edge
  (deletable), and every imported config (`<title ID>--<label>`, with its description
  and drift badge). Delete removes the folder (the app `Configs.delete`'s semantics);
  packs already built with a config are not touched. **导入配置…** takes a config folder
  or a `.zip` (the folder zipped flat — the phone's package shape — or zipped whole):
  the manifest is validated (present, a known schema, every listed file's sha256
  matching, the content paths under `profile/`/`overlay/` with overlay targets the
  porter may carry), then the config lands under its own name — a `<tid>--<label>` name
  is kept (the manifest's game must agree), anything else files under the manifest's
  game. An existing name asks replace/cancel; an invalid package errors and lands
  nothing. Only the manifest-listed files (plus `spec.md`) are copied — an extra file
  that rode along does not travel.
- **The package stages `configs/edge`** (see
  [packaging/arm-linux/README.md](../packaging/arm-linux/README.md)); the launcher seeds
  it into the configs home at startup. An existing local edge is never overwritten, and
  the `.edge-seeded` marker (the payload's digest) keeps a deleted edge deleted until a
  package brings a different one. Seeding is silent and never blocks the start.

## The community page (decided 2026-12-04)

The third tab browses the publish site's config packages
(`zfitness.github.io/nx2a-config-packages/games.json`) and lands them in the configs
home — the desktop side of the phone's community page, with the same rules
(`launcher/community.py`, Qt-free; the page is `launcher/ui/community_page.py`).

- **The index is cached with a TTL** (6 h, `community/games.json` + its fetch stamp):
  inside the TTL the page reads the cache, past it the page fetches again, and when the
  network is away the last fetched list still serves, marked stale. A broken answer is
  never written over the cache. The list loads on the page's first show, not at the
  launcher's start; the refresh button fetches past the TTL. The search filters by the
  name in either language or the title ID.
- **A row says what the package is**: the name in the launcher's language, the status
  (verified / compile-verified / pending — an unknown word reads as pending), the
  source (the index's label, or "a player's fix" for kind user), and the adapted-against
  version when it is a *known* mismatch with this machine's porter version (the app's
  `Configs.fitsApp` rule: a package without a version is no verdict).
- **A download asks for its route first** (the phone's picker): auto (the direct URL
  first, the four proxy lines after it), the direct link, or one of the proxies
  (GH-Proxy, GH-Proxy 2, LLKK, GitMirror — the names the publish site uses). A picked
  route tries its one URL only; the route that last succeeded is remembered in
  `launcher.json` (`community_route`) and pre-selected next time. The transfer runs on a
  worker thread with its events on a queue the interface drains (the runner's pattern),
  shows its progress on the row, and can be cancelled at the next chunk, between the
  retry attempts, after the connect, and at the download→import boundary (a stuck
  connection still waits out the 60 s socket timeout first); the row confirms the
  cancel at once and reports it when the worker stops. One download at a time.
- **The finished package goes through the community import's red lines** before it
  lands as `configs/<tid>--community` (one slot per game): no keys, no game files (by
  name, suffix and content magic), no paths that escape, schema `nx2a.config.v2` only,
  every listed file's sha256 matching. The same content already here under any folder
  changes nothing; a taken community slot asks replace/cancel (the package is kept for
  the replace, swept either way after). An imported row becomes **去构建页选择** and the
  Build page's config selector lists the config from then on.
- **The about card is words only**: what an ai-fix config is and how a fix is shared
  (fork the repository, change the game's folder under `configs/`, self-check with
  `tools/config_unpack.py --dry-run`, paste the report into the PR; the red lines). No
  part of the contribution flow is integrated.

## The two entries (decided 2026-11-29; the run-mode switch removed 2026-11-29)

A game is started through one of two small scripts the launcher writes into the pack's
folder. Both end in the same line — `DM_ROOT="$dir" exec "$exe" "$dir/mods"` — so the data
root, the modules folder and the executable check exist exactly once and the two entries
cannot drift apart.

| Entry | Script | Used by | Environment |
|---|---|---|---|
| **ordinary** | `run.sh` | the launcher's Run, the system app menu | No video driver pinned — SDL picks Wayland or X11 after the desktop; the gamepad comes through SDL; `WAYLAND_DISPLAY` and the gamescope WSI switches are left alone. |
| **gamescope** | `run-gamescope.sh` | a Steam shortcut | `SDL_VIDEODRIVER=x11`, `XDG_SESSION_TYPE=x11`, `WAYLAND_DISPLAY` cleared — the shape a gamescope session (Steam Big Picture, DroidDeck's run mode) gives games. Then it execs `run.sh`. |

The **FROG WSI fallback lives only in the gamescope entry**: when gamescope's own
`ENABLE_GAMESCOPE_WSI` marker says the FROG layer is active for this client, the entry
sets `DISABLE_GAMESCOPE_WSI=1` (the display-timing path crashes FROG — the investigation
is in `my-docs/armlinux/10-frog-wsi-恢复.md`). The entry never sets `ENABLE_GAMESCOPE_WSI`
itself; the session's own state decides. The ordinary entry never touches these switches.

The launcher's Run always uses the ordinary entry — there is no run-mode switch (the
per-game direct / DroidDeck choice was removed when DroidDeck's own AppImage install flow
gave the games their gamepad: a game that should join a session is started from there or
from its Steam shortcut, not from the launcher). Run, the Steam shortcut and the app menu
each land on one of the two entries — there is no third behavior.

## The four steps (each anchored on: MvDK runs with one click)

| Step | What | Done when |
|---|---|---|
| 1 | The two proven packs land in `~/.local/share/nx2a/library/` (copied from the container's `/opt/nx2a-data/library/`), `runner.py` runs `run.sh` with cwd and `DM_ROOT` on the pack | The launcher's Run puts MvDK on screen at its 60/52 fps baseline |
| 2 | Desktop entries and Steam shortcuts (existing `steam.py`/appmenu code) onto the new layout | A desktop icon starts the game; the game appears in Steam's library |
| 3 | The Build page drives the porter pipeline (dump in → seven stages with times and log → staging → into the library) | A pack built by the launcher runs the game it was built from |
| 4 | `build_appimage.py` thick package proven from zero on the tablet and a bare Linux machine | A fresh machine installs the AppImage, builds and runs MvDK with no step outside it |

## What exists and what is new

Existing, reused: `ui/` (five pages), `runner.py`, `library.py`, `settings.py`,
`steam.py`, `appimage.py`, the single-instance lock, `packaging/arm-linux/build_appimage.py`.

New: `buildjob.py` (the pipeline driver for the Build page: process handle, stage events,
staging-then-move, cancel), `configs.py` (the build configs' desktop side: the seed, the
import's validation, the delete — the folder format itself is porter/config_store.py's),
`community.py` + `ui/community_page.py` (the community tab: the index's cache, the
download routes, the import's red lines).
Everything else is adjustment to the layout above and the usual Qt polish of the library
grid.

## Out of scope (deliberately)

- The thin AppImage and the profiles-import settings flow — decided against, then
  re-decided: the thin package and the profiles import are back (the shipped shapes are
  thin / full / toolchain / toolchain-full, see
  [packaging/arm-linux/README.md](../packaging/arm-linux/README.md)). The original
  "one thick AppImage" decision below is kept as the record of 2026-11-28's intent; the
  package README is the authority for what is built today.
- FUSE bridging of any kind — the launcher reads host paths directly.
- Container lifecycle management — if the player's machine happens to run its Linux
  inside Droidspaces, that is the machine's business, not the launcher's.
- Window management experiments (maximize/drag-resize): games run fullscreen, as on
  Android.

## Where the line stands (checked 2026-11-28; the day-by-day truth is the change's tasks)

- **Runs the two proven games** (MvDK, 13 Sentinels, 60 fps, Droidspaces container,
  v2 dma-buf host). Other games are unverified.
- The **shared pause menu** (`nxnative/dm/menu/`, ImGui) is on Linux only in its first
  phase — two tabs, the FPS switch, resume and quit, device-tested (build
  B20261128T060816Z-798e6ad3); the panel migration, the settings store's finishing work and
  the Android migration are open (`openspec/changes/imgui-overlay-menu`). The Android app
  keeps its existing menu until that change lands.
- The **virtual on-screen gamepad on Linux is not verified**.
- The **AppImage's packaging migration** (native PyInstaller + appimagetool chain) is in
  progress in a parallel session; the current shipped shape is what
  [packaging/arm-linux/README.md](../packaging/arm-linux/README.md) documents.
