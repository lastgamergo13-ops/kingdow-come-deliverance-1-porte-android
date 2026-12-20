# The fix flow: worktree → Mac gate → hot overlay → device rerun → PR → CR loop → merge

A farm build that fails on a **source bug** (not disk, not transient, not environment — the classification is in
SKILL.md) enters this flow. One fix per branch, one branch per worktree, and the phone never sees a fix that has
not passed the Mac gate.

## 1. Classify from the log tail

The device agent reports the failing stage and the log tail (`run_build.py` prints 40 lines on failure; the full
log stays on the phone at `files/tmp/farm/build-<tid>.log`). A compiler/linker error in tool-tree sources, or a
host crash with a code cause, is a source bug. The device agent does not fix; it hands the tail to the main
agent, which spawns the fix agent.

## 2. Branch and worktree

```sh
git worktree add ../nx2a-fix-<tid>-<slug> -b fix/<tid>-<slug> arm-quick
```

(Or `tools.opencode.worktree_create` when the session runs under OpenCode.) Rules from AGENTS.md §4: **never
link `tools/` into a worktree**; game dumps stay in the main checkout's `.gamedump`; do not touch another
session's uncommitted work.

## 3. Fix

Where the fix goes is `nx2android-dev`'s call: general rules in the core, per-game facts in the profile — no
game branches in core code. Read only what the failing file needs.

## 4. The Mac compile gate (mandatory, before any device push)

The phone compiles the tool tree's sources at build time, so a fix that does not compile on the Mac would burn a
device run to find out. Gate on the **rebased** tree — the farm's first red build was two batches that were each
green alone and red merged (case study below):

```sh
git -C <worktree> rebase arm-quick        # or merge arm-quick in; the gate must see the merged semantics
NDK=$(python3 -c 'from porter.toolchain import find_ndk; print(find_ndk()[0])')   # absolute path, from the main checkout
python3 nxnative/dm/android/build.py --game <tid> --lib --jobs 8 --ndk "$NDK" --out /tmp/nx2a-gate-<tid>
```

- `--ndk` by absolute path: the worktree has no `tools/`, and linking one in is forbidden. `find_ndk` resolves
  the configured/installed NDK (r27c preferred).
- `--lib` builds the real artifact (`libdmhost.so`, compile + link). `--only-compile` is the quick syntax pass
  while iterating, never the gate.
- A fix that touches the porter (Python) gates with the tests that cover it instead:
  `python3 -m unittest discover tests -k <pattern>`.

## 5. Hot overlay to the failing phone

```sh
git -C <worktree> diff --name-only arm-quick    # the changed files
# write overlay.json: {"files": [{"src": "<worktree path>", "dst": "<same relative path>"}]}
python3 scripts/push_overlay.py <serial> overlay.json
```

Only tool-tree paths (`nxnative/...`, `porter/...`) can ride the overlay — the phone compiles them. A fix that
needs a new payload (a new tool, a new rootfs package) is not overlayable: it goes through the APK/payload
release path, and the farm stops for it.

## 6. Rerun on the same device

```sh
python3 scripts/run_build.py <serial> <tid> <same dump path> --timeout 90
python3 scripts/verify_pack.py <serial> <tid>
```

Green = rc 0 **and** verify_pack ok. **A fix is not green until it builds on the oldest phone of the farm**: the
`CANNOT LINK` class (case study below) only fires on the old API levels. If the farm has one phone, say so in
the PR instead of claiming the old-API evidence.

## 7. Commit, push, PR

- Conventional Commits, header and every body line ≤ 100 chars; self-check before committing:
  `python3 .githooks/commit_msg.py <message-file>`. Commit only the fix; the worktree's gate outputs stay out.
- Push the branch, then:

```sh
gh pr create --repo zFitness/nx2androidX --base arm-quick --head fix/<tid>-<slug> \
  --title "<the conventional header>" --body "<the failure, the cause, the evidence: gate log line, device rc, verify_pack JSON>"
```

The base is **`arm-quick`, always**: `arm` is the frozen trunk (AGENTS.md §3) and no farm fix targets it.

## 8. The CR loop (independent reviewer)

The CR agent is a **separate session** with a fresh context: it gets the PR number, the failure's log tail, and
nothing else of the fix agent's reasoning — it reviews the diff against the code, not against the author's story.

- It reads: `gh pr diff <n> --repo zFitness/nx2androidX`, the surrounding source, and the two case studies below
  for the patterns this farm has already met.
- Verdicts: **approve**, or **changes requested** with concrete, located comments. The comments go back to the
  fix agent (same worktree), which fixes and re-runs from step 4 — the gate and the device rerun repeat on every
  round, because every round changes the code.
- Merge only on an explicit approve with a green gate and a green device rerun. The merge itself
  (`gh pr merge <n> --repo zFitness/nx2androidX --squash`) is the maintainer's call — the farm asks; it never
  merges on its own authority, and never with unresolved CR comments. <!-- VERIFY: squash vs merge commit — match the maintainer's habit -->

## 9. After the merge

`git pull --ff-only` on `arm-quick` in the main checkout; the state records the fix
(`farm_state.py set-fix <tid> pr=<n> status=merged`). Other phones pick the fix up with their next overlay or
their next tool-tree refresh — the frozen `arm` payload never changes under the farm.

## Case study 1: the static assert that two green batches broke (`2542ee36`)

Batch 1 of the Vulkan pipeline work landed a `_Static_assert(sizeof(pkey) == 1000, ...)`; batch 3 appended the
NVN alpha-test fields to the same key (1008 bytes). Each branch compiled alone; merged, the assert fired and the
host did not build. The fix bumped the record magic (PPE3 → PPE4), taught `pipe_upgrade` the PPE3 layout, and
moved the assert to 1008 — a static assert that names its own upgrade path. Lessons baked into this flow:
- the Mac gate runs on the **rebased** branch, because merge semantics are what the device will compile;
- an assert that guards a binary format must come with its converter, or the next batch trips it again.

## Case study 2: the API-30 symbol that older phones refused to link (`43b5c954`)

`ANativeWindow_setFrameRate` (API 30) was called as a strong reference. On the farm's API 26–29 phones the
linker refused to load `libdmhost.so` at all — the Huawei P30 Pro's OT0 port died at the UE shader decode stage
with `CANNOT LINK`, a stage that has nothing to do with window frame rates, which made the log point nowhere.
The fix resolves the symbol with `dlopen("libandroid.so")` + `dlsym` (the APerformanceHint family's pattern) and
quietly does nothing when it is absent. Lessons:
- every new Android API symbol is `dlsym`'d, no exceptions;
- the failure surfaced on a *stage* unrelated to the cause — classify by the linker line, not the stage name;
- only the oldest phone in the matrix is honest evidence for this class (step 6).

## Case study 3: the TLS slot that is bionic's errno slot on API ≤ 28 (`fc871b8f`)

The host keeps the guest thread slot block in bionic's `TLS_SLOT_APP` (`tpidr_el0[2]`, `loader.c:106`; the
loader dies at `loader.c:124` if the slot is already taken). Bionic Q (Android 10, API 29) is the first that
documents the slot as the app's; on P (API 28) and earlier the same word is bionic's **errno slot**. The Huawei
P30 Pro (API 28) proved the boundary over three rounds: the port compiles, links and initializes NVN, and every
dmhost run — the UE shader decode's Oodle tool host included — still dies at runtime. The two candidate fixes
were moving the loader's slot contract (which the guest code's addressing depends on) or raising the floor; the
mainline chose the floor for the **app**: **minSdk 29** (`fc871b8f`). The build farm keeps the phone, though —
the third round showed compiling never runs the host (202 sources, 0 failures on API 28), so an API ≤ 28 phone
still builds games with no host-run stage (`nvn_only`, `references/device-ops.md`).

**This class belongs to the mainline, not to the farm's auto-fix flow.** Cases 1 and 2 were one-commit code
fixes with a gate that catches them (compile, link); an ABI-contract conflict is neither — no overlay repairs
it, and the "fix" is a support decision. The farm's only part is the dispatch split: `device_env.py`'s
`build_class` (`full` | `nvn_only`, from `sdk`), matched against the game's build chain so an Oodle/UE-decode
game never lands on an API ≤ 28 phone (SKILL.md's assign rule). Lesson for the matrix: a runtime ABI conflict
only shows on the oldest API you run — keep the oldest phone in the farm even when it is class-limited, and
treat "compiles everywhere, dies at runtime on the old one" as a contract question first, a code question
second.

## The failure case library

The four classes the farm has met, their classification and their first move are in
`references/device-ops.md` §"Failure case library". Two of them (the assert, the dlsym) are source bugs on this
flow; the disk check and the wiped work area are not — they retry or stop, and never reach a branch.
