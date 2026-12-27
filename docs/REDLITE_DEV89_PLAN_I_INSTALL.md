# dev89 plan, track I: install and first run

Read sections 4 and 5 of `REDLITE_DEV89_PLAN.md` first (the rules for every work package, and the format of the
report). Do one work package at a time, in the order below, each on its own branch.

## Where this comes from

The read-only study of 2026-12-27, lens `packaging` (`.deps/dev89/study/packaging_findings.md`, not in git): twelve
items, PK1 to PK12, each confirmed by a second reader. Line numbers are those of 2026-12-27; a string to search for
stands beside each. "Ran by the study" means that the study ran the command on the Apple M4 Max 48 GiB; "read, not
run" means that only the code was read.

Used in every work package:

- One test file: `PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_NAME.py' -k WORD -v`.
- **Final checks**, one sequence through the GPU job lock (`$GPU` is `scripts/dev/gpu_job.sh` of the main checkout):
  `"$GPU" bash -c 'ruff check redlite tests --select E9,F63,F7,F82 && python3 -m compileall -q redlite && make test'`.
  Where a package changes a shell script, `"$GPU" scripts/dev/local_ci.sh` instead.
- `CHANGELOG.md`, `CLAUDE.md`, `ROADMAP.md` and `docs/WHAT_DID_NOT_WORK.md` are shared by all tracks: write the entry
  in your report, do not edit them. `README.md` is edited only where the package names it.

Branches not merged on 2026-12-27 that touch the same lines: `dev89/download-models` (below), and the owner's pull
requests 109 (`dev88/first-screen`) and 110 (`dev88/readme-split`, which moves README text to `docs/INSTALL.md`,
`docs/USAGE.md`, `docs/QWEN4.md` and `docs/LAUNCHER.md`). A README passage that is not in `README.md` any more is in
one of those: change it there.

## The work packages, in order

1. In work: downloads that can be stopped, resumed and checked (PK1 step 1, PK2 option A, PK5, PK6, PK7).
2. I1: a real `redlite` command in the release tarball (PK4, first half of PK10).
3. I2: advice an installed copy can follow (PK11).
4. I3: the release check refuses a README that names another version (PK12).
5. I4: the engine and the download that work are named first (PK3, first half).
6. I5: `redlite models` and `redlite doctor` say what is on disk (PK8, second half of PK10).
7. I6: how to update and how to remove Red Lite (PK9).
8. I7: `--native` by itself when llama.cpp for Qwen4 is missing (PK3, second half; waits for the owner).

## I0, in work: downloads

- **Source**: PK1 step 1, PK2 option A, PK5, PK6, PK7 (and CP6 of track L).
- **State**: in work since 2026-12-27 on branch `dev89/download-models`, which reaches `main` through
  `dev89/first-fixes` (the three first fixes and what their reviews left). Do not plan or write it again.
- **Decisions taken there**: `hf` runs through `runner.call_native_foreground`, so Ctrl-C and `kill` reach it; an
  interrupted download says so and that the same command runs again (`hf` may start that file from the beginning).
  Without `hf` the command prints the files' addresses and the folder, exit 2 (with `--dry-run` exit 0). A download
  needs its size plus 2 GiB of free disk, else exit 2; `--force` goes on. An installed copy refuses the catalog
  entries that need an engine it does not have (`--force` here too), and `redlite models` marks them. A catalog file
  smaller than the catalog says by more than 0.01 GB is refused by name with the command that fetches it again,
  exit 2; a larger one passes, and `REDLITE_SKIP_SIZE_CHECK=1` skips the check.
- **What the later packages take from it**: `_catalog_bytes(paths)`, `_is_whole(v, size)`, `_partial_files`,
  `_installed_copy()`, `_check_catalog_size(model)` in `redlite/cli.py`, and `tests/test_cli_download.py`. Read them
  on the merged code: names may have changed in review. Run that test file with `PATH=/usr/bin:/bin`, so that no
  mistake can start a real `hf` download.

## I1: a real `redlite` command in the release tarball

**Source**: PK4, and PK10 as far as the launcher and the engines of two versions can meet. **Size**: M. **GPU**: no.
**Depends on**: `dev89/first-fixes` merged (it edits the same INSTALL and README lines). **Owner**: none.

### What is wrong today

- The tarball has five programs in `bin/` and no `redlite`. Its INSTALL text and `README.md` (search
  `alias redlite=`) tell the user to define a shell alias.
- Ran by the study: the alias is unknown to `sh -c 'redlite --version'` and to scripts; it breaks when the tarball is
  unpacked in a folder named `a b`; with only `/usr/bin` on PATH, `python3` is Apple's 3.9 and Red Lite refuses it.
- INSTALL also offers `sudo install -m 0755 $NAME/bin/redlite-* /usr/local/bin/`. Those copies stay when the user
  unpacks the next version, so a new launcher starts old engines without a word.

### Files

- `scripts/package_release.sh`: the block that copies the five `bin/redlite-*`, the header comment that lists the
  contents, the INSTALL heredoc (search `alias redlite=`).
- `scripts/release.sh`: `assert_tarball()`.
- `README.md`: the tarball install passage (search `macos-arm64`, lines 84 to 101).
- `tests/test_release_script.py`: `FAKE_PACKAGE`, `PackageCopyTests`,
  `test_the_install_alias_imports_nothing_from_the_current_folder`; `tests/test_cli.py`:
  `StartFolderTests.test_the_alias_of_the_readme`; `tests/shadow_cwd.py` (`run_in_shadow`) is reused.
- Read only: `bin/redlite` (the checkout's), `scripts/dev/brew_formula.py`.

### Decisions

- `package_release.sh` writes `bin/redlite` in the staged folder, mode 0755, a `/bin/sh` script. The text sits in
  `package_release.sh` as a quoted heredoc; the checkout's `bin/redlite` is not changed.
- What the script does, in this order:
  1. Finds its own path through symbolic links with a `while [ -L ]` loop on `readlink` (a relative target is
     relative to the link's folder). `readlink -f` is not used. The folder above its `bin` is `ROOT`.
  2. Puts `ROOT/bin` first on `PATH`, so the launcher finds the engines of its own version.
  3. Chooses a Python: `python3.13`, `python3.12`, `python3.11`, `python3.10`, each on PATH and then in
     `/opt/homebrew/bin`; `python3` last, looked for in the same two places. A candidate is taken only when it runs
     and reports 3.10 or later. `/usr/bin/python3` can be the stub that offers to install developer tools, which is
     why it is tried last.
  4. No candidate: one line on stderr, `redlite needs Python 3.10 or later: brew install python`, exit 1.
  5. Exports `PYTHONPATH` and starts `redlite.cli` with `-I`, as the checkout's `bin/redlite` does, with `ROOT/python`
     as the folder. `exec`, so signals and the exit code are Python's.
- Every variable is quoted: a folder with a space works.
- INSTALL and README keep one way: `export PATH="$HOME/.../redlite-X.Y.Z-macos-arm64/bin:$PATH"` in the shell's
  profile. The alias and the `sudo install` line go. One sentence: a symbolic link to `bin/redlite` works, a copy does
  not, because the script looks for the files next to it.
- The Homebrew formula keeps its glob `Dir["bin/redlite-*"]`, which does not match `bin/redlite`, and its own wrapper.
- `assert_tarball()` also refuses a tarball in which `bin/redlite` is missing or not executable:
  `the tarball has no executable bin/redlite`.
- `package_release.sh` runs the staged `bin/redlite --version` before it packs, and stops when the answer is not
  `redlite X.Y.Z`. It is model-free and needs no Metal. That run leaves `__pycache__` folders in the staged
  `python/redlite` (`-I` ignores `PYTHONDONTWRITEBYTECODE`): remove them with the `find ... __pycache__` line the
  script already has for a tree without git, now after the run and in both cases.

### Steps

- [ ] `PackageCopyTests.setUp` writes `redlite/__init__.py` as the word `committed`, which `bin/redlite --version`
  cannot import: every packaging in the class would now stop. Write `__version__ = "1.2.3"` there and a
  `redlite/cli.py` whose `main()` prints `redlite 1.2.3` and returns 0; the working-tree edit of
  `test_only_tracked_files_as_they_are_in_the_working_tree` becomes a comment line added to `__init__.py`, and the
  expected files of the two tests that list them follow. Both then also prove that no `__pycache__` is packed.
- [ ] In `PackageCopyTests`, write `test_the_tarball_has_a_redlite_command`. It copies the repository's real
  `redlite/` package over the fixture's, with the version in `__init__.py` replaced by the fixture's `V` (`VERSION`
  and the package must agree), and unpacks into a folder named `a b`. Assert, each with exit 0 and the version in
  stdout: `a b/NAME/bin/redlite --version`; the same through a symbolic link in another folder; the same from `sh -c`
  with `bin` on PATH; the same from a folder prepared by `tests/shadow_cwd.py`.
- [ ] Write `test_the_redlite_command_wants_python_310`: PATH holds one folder with a fake `python3` that reports
  3.9 and links to the system's `dirname` and `readlink` (never `/usr/bin` itself: a Linux runner has a good `python3`
  there). The `/opt/homebrew/bin` candidates are switched off by a variable the script reads,
  `REDLITE_PYTHON_DIRS`, default `/opt/homebrew/bin`. Exit 1, stderr is the line of decision 4.
- [ ] Run `-p 'test_release_script.py' -k redlite_command`: both fail because `bin/redlite` does not exist.
- [ ] Change `package_release.sh`, then the two texts. Run again: both pass.
- [ ] Give `FAKE_PACKAGE` an executable `bin/redlite`, left out when `FAKE_NO_COMMAND` is set; add
  `test_a_tarball_without_the_redlite_command_is_refused`; change `assert_tarball()`.
- [ ] Remove the two alias tests: the first new test covers what they checked.
- [ ] Neighbours: `-p 'test_brew_formula.py'`, `-p 'test_public_text*.py'`, `-p 'test_cli.py'`.
- [ ] Commit `dev89: the release tarball has a redlite command`. Final checks: `local_ci.sh`.

### Must not change

The five engines in `bin/` and their names; the formula and what Homebrew installs; the checkout's `bin/redlite`;
`python/redlite` and `python/integrations` in the tarball; the `.sha256` file.

### Done when

The four calls of the first test print the version, and `grep -n 'alias redlite' README.md scripts/package_release.sh`
finds nothing.

### Not known

- Whether macOS asks about a quarantined shell script in a tarball that a browser downloaded, as it does for the
  binaries. The `xattr -dr com.apple.quarantine` line of INSTALL and README already covers the whole folder: keep it.
- The hosted packaging step runs on `main` and by hand only: on a pull request the model-free tests are the gate.

## I2: advice an installed copy can follow

**Source**: PK11. **Size**: S. **GPU**: no. **Depends on**: I1 (the message names the tarball's `bin`).
**Owner**: none.

### What is wrong today

Three messages in `redlite/cli.py` tell the user to run `make`, which an installed copy does not have:
`Native Red Lite runtime not built. Run: make native` (`cmd_chat`), `Native Red Lite server not built. Run: make
native` (`_serve_native`), `redlite-qwen4-server not found in .deps/redmetal or on PATH. In a checkout: make native`
(`_qwen4_cmd`). `EngineMissing` in `redlite/runner.py` already has two texts, one for a checkout and one for an
installed copy, but only for the llama.cpp engines.

### Files

- `redlite/runner.py`: `class EngineMissing`, `def _native(`.
- `redlite/cli.py`: the three `except FileNotFoundError` blocks around the strings above.
- `tests/test_cli.py`: `LauncherErrorsTests`, next to `test_a_missing_llama_cpp_engine`.

### Decisions

- `EngineMissing(name: str | None = None)`. Without a name the two texts of today stay. With a name:
  - checkout: `NAME is not built. Run: make native`;
  - installed: `NAME is not on PATH: add the bin folder of the release tarball to PATH, or reinstall with
    brew reinstall redlite` (one line; both ways are named because the launcher cannot tell them apart).
- `_native(name)` raises it with the name of the binary. It stays a `FileNotFoundError`, so other callers still work.
- The three blocks catch the error and pass its text to `_die`. The exit code stays 2.

### Steps

- [ ] Write `test_a_missing_native_engine`: patch `runner.ROOT` and `runner.REDMETAL_BIN` to temporary folders and
  PATH to an empty one. For `chat MODEL`, `serve MODEL --native` and `serve --qwen4 NAME --native` (small fake files,
  as the neighbouring tests make them), in both layouts: exit 2, one line, the binary's name in it. Checkout: contains
  `make native`. Installed: does not contain `make`, contains `on PATH`.
- [ ] Run it: the installed cases fail with `make native` in the text.
- [ ] Change, run again, then `-p 'test_cli.py'`, `-p 'test_runner.py'`, `-p 'test_qwen4.py'`.
- [ ] Commit `dev89: a missing engine is reported in words an installed copy can follow`. Final checks.

### Must not change

The texts for the llama.cpp engines, `redlite doctor`, exit codes, and the lookup order (checkout, then PATH).

### Done when

The new test passes, and in the installed layout none of the three commands prints `make`.

### Not known

Nothing.

## I3: the release check refuses a README that names another version

**Source**: PK12. **Size**: S. **GPU**: no. **Depends on**: I1. **Owner**: none.

### What is wrong today

The README's install commands name the tarball by version, seven lines of `redlite-0.11.0-macos-arm64`. `checks()` in
`scripts/release.sh` compares `VERSION`, `pyproject.toml`, `redlite/__init__.py` and `CHANGELOG.md`, not the README.
After the next version bump the commands would fetch the old release (read, not run).

### Files

`scripts/release.sh` (`checks()`), `tests/test_release_script.py` (`ReleaseScriptTests`: its `setUp` makes no
README), `README.md` (search ``bump `VERSION` ``).

### Decisions

- In `README.md`, and in `docs/INSTALL.md` when it exists, every `redlite-X.Y.Z-macos-arm64` must name the version
  asked for. The first other one is refused: `FILE:LINE names redlite-A.B.C-macos-arm64, not X.Y.Z`.
- No such name in either file is refused too: `no install command names redlite-X.Y.Z-macos-arm64`. Otherwise a
  rewording would switch the check off.
- The pattern is matched; the number of lines is not checked.
- The README's list of release steps names the README among the files to bump.

### Steps

- [ ] The fixture's `setUp` writes a README with the right name. Write
  `test_a_readme_with_another_version_is_refused` and `test_a_readme_without_an_install_command_is_refused`, with
  `self.write` and `self.refused(message)`; one case with the wrong name in `docs/INSTALL.md`.
- [ ] Run `-p 'test_release_script.py' -k readme`: they fail because `check` accepts.
- [ ] Change `checks()` and the README sentence, run again, then the whole file.
- [ ] Commit `dev89: the release check reads the version in the install commands`. Final checks: `local_ci.sh`.

### Must not change

The other checks and their messages, `publish` printing only without `--yes`.

### Done when

The new tests pass, and `grep -ohE 'redlite-[0-9.]+-macos-arm64' README.md | sort -u` prints one name, that of
`VERSION`. Do not run the real `scripts/release.sh check` for this: it wants a clean `main`, fetches and asks `gh`.

### Not known

Whether pull request 110 is merged by then. The check covers both states.

## I4: the engine and the download that work are named first

**Source**: PK3, first half. **Size**: S. **GPU**: no. **Depends on**: I2. **Owner**: none.

### What is wrong today

- An installed copy has no llama.cpp for Qwen4. `redlite serve --qwen4` looks for the model first and says `Download
  one: redlite download qwen4 (48 GiB) or qwen4-24gb`: 36.2 GB. Only after that download does it say that the engine
  is missing (`_qwen4_cmd` in `redlite/cli.py`, search `llama.cpp for Qwen4 not found`; read, not run).
- `redlite setup-pi --qwen4` writes a context of 262144 and prints `redlite serve --qwen4 --context 262144`
  (`cmd_setup_pi`, search `start the server:`), the command that cannot start there.
- `redlite delegate` reports `none answered in time` also when the server it started exited at once
  (`redlite/worker.py`, same string).

### Files

`redlite/cli.py` (`_qwen4_cmd`, `cmd_setup_pi`), `redlite/worker.py`, `tests/test_qwen4.py`
(`test_without_a_default_build_the_builds_present_are_named`), `tests/test_worker.py`
(`test_a_server_that_exits_fails_at_once`), `tests/test_cli.py`.

### Decisions

- In the llama.cpp path (no `--native`), `runner.qwen4_llama_server()` is asked before the model is chosen: in
  `_qwen4_cmd` right after its `--state-dir` check and before `qwen4_model_arg`, with a
  `_require_apple(detect(NATIVE_MODELS_DIR))` in front, so that an Intel Mac still gets its own message. Missing
  with `REDLITE_QWEN4_LLAMA_SERVER` unset, exit 2 with:
  `llama.cpp for Qwen4 not found. Red Lite's own server needs none: redlite serve --qwen4 --native (models: redlite
  download qwen4-ista-iq3s and redlite download qwen4-table). For llama.cpp: scripts/bootstrap_qwen4.sh in a checkout,
  or set REDLITE_QWEN4_LLAMA_SERVER to a llama-server built at the commit that script pins`.
- A variable that is set and points nowhere keeps today's error, also before the model.
- The worker's text becomes `none answered`: true in both cases. The line `exited with code N` stays.
- `setup-pi --qwen4`: when no `--context` and no `--base-url` were given, the host is a loopback one, llama.cpp is not
  found and the native server is, the context is `qwen4_native_context(ram)` and the printed command has `--native`.
  In every other case nothing changes.
- `redlite service` goes through `_qwen4_cmd` and gets the first decision with it. A server already running is not
  touched.

### Steps

- [ ] `tests/test_qwen4.py`: `test_a_missing_llama_cpp_is_said_before_the_model`: no engine, empty models folder;
  exit 2, stderr has `--native` and `qwen4-ista-iq3s`, not `redlite download qwen4 (48 GiB)`. A second case with the
  variable set to a missing path: `is not an executable`.
- [ ] `tests/test_cli.py`: `test_setup_pi_names_the_native_server_when_it_is_the_one_there`, with a temporary HOME and
  `ram_gib=48`: context 131072 in the written file, `--native` in stdout; with llama.cpp found: 262144, no `--native`.
- [ ] `tests/test_worker.py`: the error of `test_a_server_that_exits_fails_at_once` does not contain `in time`.
- [ ] Run them: they fail. Change, run again. `test_without_a_default_build_the_builds_present_are_named` now needs
  the engine lookup patched to a path.
- [ ] Neighbours: `-p 'test_qwen4*.py'`, `-p 'test_service.py'`, `-p 'test_worker.py'`, `-p 'test_cli.py'`.
- [ ] Commit `dev89: Qwen4 without llama.cpp names the native server first`. Final checks.

### Must not change

`serve --qwen4 --native`; what a checkout with llama.cpp prints; the models chosen; `setup-pi --base-url`.

### Done when

With a temporary HOME, no engine and no model, `redlite serve --qwen4 --dry-run` prints the new message, exit 2.

### Not known

Other tests that rely on the old order: run the four files above and patch the lookup, not the assertion.

## I5: `redlite models` and `redlite doctor` say what is on disk

**Source**: PK8; the last step is the second half of PK10. **Size**: M. **GPU**: no.
**Depends on**: `dev89/first-fixes` merged, I2. **Owner**: none.

### What is wrong today

`redlite models` prints keys, sizes and repositories, not the aliases that the README and every error message use
(`24gb`, `mtp`, `qwen4-ista-iq3s`), and not which files are here. `redlite doctor` lists engines and no model, so a
bug report does not say which file was used, although the README asks reporters for `redlite doctor`. A launcher and
engines of two versions are not noticed either.

### Files

`redlite/cli.py` (`cmd_models`, `cmd_doctor`), `redlite/model_catalog.py` (`ALIASES`, `VARIANTS`),
`tests/test_cli.py` (`test_models_json_flag` pins the exact set of keys; `DoctorTests.run_doctor`).

### Decisions

- `redlite models` gets two columns: `names` (the aliases, comma separated) and `on disk`, one of `yes`, `no`,
  `incomplete`, `part missing`. `incomplete` is a size more than 0.01 GB below the catalog's, the rule of
  `_check_catalog_size` (a larger file is `yes`; `_is_whole` is stricter: it refuses a larger one too).
  `part missing`: the catalog entry has a second part (`extra_files`) and only one of the two is there.
- Its JSON keeps `key`, `repo`, `filename`, `nominal_gb`, `quality`, `recommended_mode`, and adds `aliases` (list),
  `extra_files` (list), `subdir` (string) and `on_disk` (the four words).
- One helper, `_on_disk(v) -> str`, serves both commands. It reads names and sizes only, never a GGUF header.
- `redlite doctor` gets a block `Models`: the folder, with the home folder written `~`; each catalog file present
  with its size in GiB and its state; then `redlite chat takes: NAME` and `redlite serve --qwen4 --native takes: NAME`
  (or `none`), from `select_native_model` and `select_qwen4_native_model`. The first reads headers: any `OSError`,
  `ValueError` or `struct.error` prints `unreadable` and `doctor` goes on.
- `doctor --json` gets one key, `models`: `folder`, `files` (`key`, `on_disk`, `gib`), `chat`, `qwen4_native`.
- Versions, the last step and its own commit: `doctor` runs `--help` of `redlite-generate`, `redlite-server` and
  `redlite-qwen4-server` with a 5 second limit; the first line is `NAME VERSION - ...`. Another version than the
  launcher's prints `NAME is VERSION, the launcher is X.Y.Z:` and `rebuild with make native` (checkout) or `reinstall`
  (installed). `dev`, or a line that does not match, prints nothing. JSON key `engine_versions`.
- The exit code of `doctor` stays: 0 on Apple Silicon, else 1.

### Steps

- [ ] `test_models_says_what_is_on_disk`: a temporary models folder with sparse files (`truncate`) of the right size,
  of half the size, and none; expect `yes`, `incomplete`, `no` in text and JSON, and `24gb` in the row of the
  24 GiB reference file. Update the key set in `test_models_json_flag`.
- [ ] `DoctorTests.run_doctor` first gets a temporary `NATIVE_MODELS_DIR` and, for the last step, a patched version
  lookup: without them its tests read the developer's real models and start the real engines.
- [ ] `test_doctor_lists_the_models`: the folder with `~`, the two `takes` lines; a file of 100 random bytes under a
  known name leaves the exit code 0.
- [ ] Run them (they fail: no such text), change, run again. Commit `dev89: models and doctor say what is on disk`.
- [ ] `test_doctor_names_an_engine_of_another_version`: a fake engine script whose first line of help is
  `redlite-generate 0.0.1 - test`; then `dev`, then a script that sleeps past the limit (patch the limit to 0.2 s).
- [ ] Commit `dev89: doctor names an engine of another version`. Final checks.

### Must not change

The JSON keys of today, in both commands; the marks `dev89/download-models` puts on rows; no new line contains the
full home folder.

### Done when

`redlite models` in the main checkout says `yes` for the files that are in `models/`, and `redlite doctor | tail -30`
has the block.

### Not known

- The first line of the three engines' help was `redlite-generate 0.11.0 - native Qwen3-Next generation ...` and the
  like on 2026-12-27 (read from the main checkout's binaries). It has no commit: two builds of one version look alike.

## I6: how to update and how to remove Red Lite

**Source**: PK9. **Size**: S (text). **GPU**: no. **Depends on**: I1. **Owner**: none.

### What is wrong today

No page says how to update or remove. Red Lite can leave a root LaunchDaemon
(`/Library/LaunchDaemons/com.redlite.gpulimit.plist`), a login service, a skill for Claude Code, a provider in pi's
`models.json`, and tens of GB of models. After `brew uninstall`, the commands that undo the first two are gone.

### Files

`README.md` (after *Install*; `docs/INSTALL.md` if pull request 110 is merged), the INSTALL heredoc of
`scripts/package_release.sh`, the caveats in `scripts/dev/brew_formula.py`, `tests/test_release_script.py`,
`tests/test_brew_formula.py`.

### Decisions

- **Update**: `brew upgrade redlite`, or the new tarball and its PATH line; then, only for those who use them,
  `redlite setup-claude-code` (the skill is a copy) and `redlite service restart`.
- **Remove**, in this order because the first two need the command: `redlite service uninstall`; `redlite gpu-limit
  --off` (asks for the password; needed only after `gpu-limit`); the folder `~/.claude/skills/redlite-worker`; the
  provider `redlite-qwen4` or `redlite` in pi's `models.json`; the package; the models
  (`~/.redlite/models`, or the folder in `REDLITE_MODELS`); `~/.cache/redlite` and `~/Library/Logs/redlite`.
- **When the package is already gone**: `sudo launchctl bootout system/com.redlite.gpulimit` and
  `sudo rm /Library/LaunchDaemons/com.redlite.gpulimit.plist`; the limit itself goes at the next restart. For the
  login service, the text gives the two commands that `redlite service uninstall --dry-run` prints today (run it once
  and write them with `gui/$(id -u)` and `~`, not with your own number and home folder).
- The caveats get two lines: run `redlite service uninstall` and `redlite gpu-limit --off` before `brew uninstall`.
- No `uninstall` command is written.

### Steps

- [ ] Tests: the INSTALL text built by `PackageCopyTests` contains `redlite gpu-limit --off` before `sudo rm
  /Library/LaunchDaemons/`; the formula's caveats contain `service uninstall`. Run (fail), write the texts, run
  (pass).
- [ ] `test_public_text*.py`: every documented command must parse.
- [ ] Commit `dev89: how to update and remove Red Lite`. Final checks: `local_ci.sh`.

### Must not change

`gpu-limit --off` and `service uninstall` themselves.

### Done when

The tests pass, and each command in the text was run with `--dry-run` where it has one.

### Not known

What launchd does with a login service while Homebrew replaces the files under it. It is hand test 14 of
`docs/REDLITE_DEV88_SERVICE.md` and needs the owner's Mac; until then the text says `redlite service restart` after
an update and claims nothing more.

## I7: `--native` by itself when llama.cpp for Qwen4 is missing

**Source**: PK3, second half. **Size**: M. **GPU**: no. **Depends on**: I4.
**Owner**: may `serve --qwen4` and `delegate` use Red Lite's own server when llama.cpp for Qwen4 is not installed?
Options: (a) yes, with a line that says so; (b) no, the message of I4 is enough. It changes a default. Without an
answer: (b), nothing is done.

### What is wrong today

On an installed copy `redlite delegate "TASK"` starts `redlite serve --qwen4`, which exits because llama.cpp is not
there. The working form is `redlite delegate --native --build ista-iq3s`. The user has to know it.

### Files

`redlite/cli.py` (`cmd_delegate`, `cmd_serve`, `cmd_service`, `_qwen4_cmd`, `DELEGATE_EPILOG`),
`integrations/claude-code/redlite-worker/SKILL.md` (lines 45 to 55),
`docs/REDLITE_DEV86_SUBAGENT.md` (search `An installed copy has no Qwen4`),
`tests/test_qwen4.py`, `tests/test_worker.py`.

### Decisions (if the answer is a)

- One function, `_native_implied(args) -> bool`: true when `--native` was not given, `REDLITE_QWEN4_LLAMA_SERVER` is
  unset, `qwen4_llama_server()` is not found and `native_qwen4_server` is. Called once in `cmd_serve` (with `--qwen4`,
  before its `--state-dir` check), in `cmd_service` for the arguments of `serve`, and in `cmd_delegate` before its
  `--state-dir` check and its context.
- It sets `args.native = True` and prints to stderr `[redlite] llama.cpp for Qwen4 is not installed: using Red Lite's
  own runtime (--native)`. `delegate` passes `--native` to the server it starts.
- In `cmd_delegate` not when a server already answers on the port (`worker.server_ok(args.port)`), the login service
  holds it (`service.serves(args.port)`) or `--no-start` was given: then nothing is started.
- With llama.cpp there, nothing changes, `delegate`'s 131072 included.

### Steps

- [ ] Tests, with both lookups patched: `serve --qwen4 --dry-run` prints a `redlite-qwen4-server` command and the
  line; with llama.cpp found, `llama-server` and no line; with the variable set to a missing path, today's error;
  `delegate` hands `native=True` and `qwen4_native_context(ram)` to the worker.
- [ ] The answer now depends on what is built on the machine that runs the tests: every test that calls `serve
  --qwen4` or `delegate` without `--native` patches both lookups,
  `test_without_a_default_build_the_builds_present_are_named` and `DelegateNativeAndKeyTests.run_cli` (which expects
  `native` false) among them.
- [ ] Run (fail), change, run (pass); the neighbours of I4. Change the skill, the epilog and the page.
- [ ] Commit `dev89: Qwen4 without llama.cpp runs on the native server`. Final checks.

### Must not change

Everything on a Mac with llama.cpp for Qwen4; an explicit `--native`; the login services already installed.

### Done when

In an installed layout with fake engines, `redlite serve --qwen4 --dry-run` prints the native command, exit 0.

### Not known

Whether people read the added line. The skill's own text says `--native` already; keep it.

## Not planned

- PK1 step 2 and PK2 option B, a downloader of our own with `curl` in place of `hf`: more code to keep, and it needs
  first a request to the model host to see whether resuming works. It is an owner question: (a) write it, (b) stay
  with `hf`. Without an answer: (b).

## Every item and where it goes

| Item | Work package |
|---|---|
| PK1 | step 1 in work on `dev89/download-models`; step 2 not planned |
| PK2 | option A in work on `dev89/download-models`; option B not planned |
| PK3 | I4 (messages), I7 (default, waits for the owner) |
| PK4 | I1 |
| PK5 | in work on `dev89/download-models` |
| PK6 | in work on `dev89/download-models` |
| PK7 | in work on `dev89/download-models` |
| PK8 | I5 |
| PK9 | I6 |
| PK10 | I1 (one PATH line, no copies), I5 (versions in `doctor`) |
| PK11 | I2 |
| PK12 | I3 |
