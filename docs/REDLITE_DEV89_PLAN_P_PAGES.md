# dev89 plan, track P: the pages a user reads

> **For the implementer:** read sections 4 and 5 of [REDLITE_DEV89_PLAN.md](REDLITE_DEV89_PLAN.md) first, then this
> page up to "WP list", then only your work package. One work package at a time, in the order of the list.

**Goal:** what README, FINDINGS, the site and the index say is what the released program and `main` do, and a test
keeps it so. All of it is text and Python standard library: no model, no Metal.

## Where this comes from

Lens `pages` of the study of 2026-12-27 (`.deps/dev89/study/pages_findings.md`, not in git): 12 items, all confirmed
by the second reader with corrections. Line numbers are those of 2026-12-27 (commit `18658f5`). Every sentence below
is quoted: search for its words, not its line.

**Two pull requests of the owner are open and hold the same sentences.** 109 (`dev88/first-screen`) rewrites the first
screen of README and site; 110 (`dev88/readme-split`) moves README sections to `docs/INSTALL.md`, `USAGE.md`,
`CODING_AGENTS.md`, `QWEN4.md`, `PERFORMANCE_RECORDS.md`, `CORRECTNESS.md`, `LAUNCHER.md` and `DEVELOPMENT.md`. Before
a package starts, look at both (`gh pr view 109`, `gh pr view 110`). Merged: edit the sentence where it now lives.
Open: edit it on `main`, and tell the owner in the pull request's text which sentences the later merge must take from
`main`. Do not push to either branch. Each package below names the places.

**The guard.** `tests/test_public_text.py` holds `STALE`, a tuple of literal phrases that may not occur in the pages
of `PUBLIC`. Text is flattened first (`flat`: every run of whitespace is one space), so a phrase over two lines is
found. `docs/README.md`, `docs/ROADMAP.md`, the sub-agent guide and the dated `REDLITE_DEV*` pages are not in
`PUBLIC`: no phrase guards them. Every phrase quoted for `STALE` below was found once in the pages of 2026-12-27
(twice where said).

Test command of this track:
`PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_public_text*.py' -v`. Beside it `test_charts.py` and
`test_site.py` (which is skipped without `markdown-it-py`).

## WP list

1. **P1** Statements that are false or stopped at an old release (PG1, PG3, PG4, PG5, PG7, PG9, PG11). M.
2. **P2** The index names every page, and a test keeps it complete (PG10). S. After the decision on pull request 110.
3. **P3** What dev88 ran and FINDINGS calls not started (PG2). S. After dev88's tracks C3 and D are merged or closed.
4. **P4** A check that finds the "after 0.11.0" marks at a release (PG12, the part that can be built now). S.
5. **P5** The text of release 0.12.0 (PG12, with PG6 and PG8). M. Waits for the owner's word.

N6 of [track N](REDLITE_DEV89_PLAN_N_24GIB.md) edits the same paragraphs as P1: same branch, or right after it.

---

## P1: statements that are false or stopped at an old release

- **Source:** PG1, PG5, PG3 (text), PG4, PG7, PG9, PG11 without its FINDINGS 311 point. **Size:** M (text, many
  places). **GPU:** no. **Depends on:** nothing; see the note on pull requests 109 and 110. **Owner:** none.

**What is wrong today.**
- FINDINGS says that the launcher's default changes the model's output with a bounded cache. Ran: `redlite chat
  --cache-mib 4096 --dry-run` prints `prompt lookup speculative decoding (same output as plain decoding ...)` and
  passes `--lookup`; only `--no-lookup` brings cache-aware routing back. FINDINGS 373-375 says it right.
- FINDINGS: "`redlite download 24gb` fetches it", said of E3. Ran `resolve_variant`: `24gb` is F2, `e3` is E3.
- README offers `--state-dir` for "generate and server". Ran: `redlite chat` answers `unrecognized arguments`, and
  `serve --native` `--state-dir is an option of the native Qwen4 server`. The two Qwen3 binaries have it.
- README, twice: "any other request resets". Read (`native/redlite_native_server_cli.c`, near 266): with one slot, a
  prompt that begins with the whole last prompt goes back to its end. In releases since 0.9.4.
- Sizes: 17,316 MiB is 16.9 GiB, not 17.3; the reference file is 17.97 GiB, not 18.4; `footprint_mib` 18211.5 in
  `benchmarks/m4-dev76-mlx-sameday.json` is 17.8 GiB, not 18.2.
- FINDINGS section 3 stops at 0.5.0 beside a chart that goes to 0.9.2. Section 2 gives the dev38 profile in the
  present.

**Files.** `docs/FINDINGS.md`, `README.md`, `site/index.html`, `docs/README.md`, `docs/REDLITE_DEV76_MLX_SAMEDAY.md`,
`benchmarks/charts.json` (chart `cache_ab_m4pro`), `docs/img/cache_ab_m4pro.svg` (drawn), `tests/test_public_text.py`.

**Decisions: old words, then new text.** The quoted old words of FINDINGS and README go into `STALE`, but for those
marked (no STALE).

FINDINGS:
- `default with a bounded cache since dev51c`: "the default with a bounded cache from 0.5.2 to 0.9.0".
- `` `redlite chat` uses it with a bounded cache``, the whole sentence: "It changes the output, but no quality
  measure moved. It was the default with a bounded cache from 0.5.2 to 0.9.0. Since 0.9.1 the launcher uses prompt
  lookup there, which routes exactly (section 9); cache-aware routing runs with `--no-lookup`, or with
  `RL_ROUTE_CACHE_BIAS` set by hand."
- `` `redlite download 24gb` fetches it``: "`redlite download e3` fetches it (`24gb` fetches F2, below)".
- `every expert resident (17.3 GiB)`: 16.9 GiB.
- `18.4 GiB of IQ2_XXS's`: "17.97 GiB of IQ2_XXS's".
- `Red Lite uses 18.2 GiB`: "Red Lite uses 17.8 GiB". "36.8 GB" is as `mlx-lm` printed it and stays.
- `a token takes 12.1 ms`, two sentences: "In the dev38 build (0.4.1), with every expert resident, a token took 12.1
  ms on the M4 Max. A third of that was the 10 routed experts." The rest of the paragraph goes to the past tense.
  Add: "On Qwen3-Coder-Next CF2, whose dense weights are Q4_K, the dense products weigh as much as the experts: about
  30 % each in an Xcode profile of dev74." (29.83 against 19.91 + 10.20 %,
  `benchmarks/m4-dev74-decode-kernels.json`.)
- `19 % in 0.5.0 (86.2 vs 72.5 tok/s), mostly`: "19 % in 0.5.0 (86.2 vs 72.5 tok/s) and 31 % in 0.9.2 (90.9 vs 69.3,
  both measured on 8 October 2026), mostly".

README:
- `` `--state-dir DIR` (generate and server)``: "`--state-dir DIR` of the binaries `redlite-generate` and
  `redlite-server` (Qwen3; the launcher has it only for Qwen4: `redlite serve --qwen4 NAME --native --state-dir
  DIR`)".
- `any other request resets` (two places). First: "A request that begins with the whole last prompt and then differs
  (an agent that writes the last answer again in its own way) goes back to the end of that prompt; with `--parallel
  2` it does not. Any other request starts over, unless `--state-dir` holds its beginning." Second (Limits): "a
  request that extends it, or begins with its whole last prompt, reuses it; any other request starts over."
- `` `INSTALL.md` in the tarball says the same``: "`INSTALL.md` in the 0.11.0 tarball gives an older alias; use this
  one." P5 takes it back.
- `on this one over 2551 tokens`: "on this one over the first 10,000 ids of a text (router tolerance 2e-04)"
  (`docs/REDLITE_DEV87_PARITY.md`).
- `runs the same on every pull request and push`: "runs the same on every push to `main`, and on pull requests with
  one of the three runs of the Qwen4 Metal test".
- `52.7 with MTP; llama.cpp launcher 36.4` (the alt text of the first chart): "52.7 with MTP; 37.6 and 53.3 in 0.9.3;
  llama.cpp launcher 36.4". Its dagger stays.
- (no STALE) After the panic sentence that ends in `FB25130929.`: "Release 0.9.8 stopped creating GPU memory off the
  engine thread, a pattern suspected of it; that is a precaution, not proof." And "once on a user's M5 16 GB" gets
  "(release 0.9.3)".
- (no STALE) Tools table, row `Launcher`: add `models`, `pressure`, `gpu-limit`, and `service` with "(after 0.11.0)".

Elsewhere:
- `docs/README.md`, the dev51 row: "cache-aware routing by default (until 0.9.1)".
- Site diagram: `cache-aware routing` becomes `prefetch · exact routing` (as long as the line above it that fits).
- Chart `cache_ab_m4pro`: the note's "Cache bias changes the output (opt-in)." becomes "Cache bias changes the
  output: the default from 0.5.2 to 0.9.0, today only with --no-lookup."; the bar `cache bias 0.5 (opt-in)` becomes
  `cache bias 0.5`. Then `python3 scripts/dev/make_charts.py`.
- `docs/REDLITE_DEV76_MLX_SAMEDAY.md`: `18.2 GiB footprint` becomes `17.8 GiB footprint`.
- **MLX's file, "32.5 GB" or GiB:** no record holds its size. The arithmetic says GiB (79.7 billion weights at 3.5
  bits are 34.9 GB = 32.5 GiB). The integrator, who may use the network, looks at the file sizes on the public page
  of `NexVeridian/Qwen3-Coder-Next-3bit` and adds them. About 34.9 GB: README (two places) and site (lines 46 and
  652) become "34.9 GB", since they stand beside a file size in GB; dev76 becomes "32.5 GiB". About 32.5 GB: FINDINGS
  59 and dev72:52 become "30.3 GiB". Until then none of the seven places changes.

Where the README's sentences are on the owner's branches: on 109 all in `README.md` (search the words). On 110:
`--state-dir` and the first "any other request" in `docs/USAGE.md`, the second in `README.md`; the tarball's
`INSTALL.md` in `docs/INSTALL.md`; 2551 in `docs/QWEN4.md`; the hosted CI in `docs/DEVELOPMENT.md`; the tools table
in `docs/LAUNCHER.md`; the panic and the alt text in `README.md`. FINDINGS is changed by neither at these sentences.

**Steps.**
- [ ] Add the phrases to `STALE`. Run the track's command: `test_stale_claims_are_gone` fails and its list names each
  phrase with its page. A phrase that is not in the list is misspelled: correct it before you go on.
- [ ] FINDINGS, then README, then the rest. Run again: `OK`, with `test_24gib_speeds_are_dated` and
  `test_llama_cpp_headlines_name_the_commit_and_date`.
- [ ] Change `charts.json`; `test_charts.py` fails with `cache_ab_m4pro.svg is stale`; draw; it passes.
- [ ] `git diff` once more against the records for each number. Two readers who did not write the text check every new
  sentence against the code: on 2026-12-27 that found seventeen wrong ones in a branch.
- [ ] A CHANGELOG entry under Unreleased. Commit `dev89: the pages say what the launcher does since 0.9.1`.
- [ ] Final: `$GPU scripts/dev/local_ci.sh`.

**Must not change:** measured numbers, dates, daggers; the dated page `docs/REDLITE_DEV51_24GB_DECODE.md`; README
50-51 ("prompt states saved to disk"), which is true for Qwen4 through the launcher.

**Done when:** the three test files are `OK`, and `git grep -n "since dev51c" docs/FINDINGS.md README.md site` is
empty.

**Not known:** the stage shares of IQ2_XXS after 0.9.2 (a GPU run, not needed for these sentences).

---

## P2: the index names every page

- **Source:** PG10. **Size:** S. **GPU:** no. **Depends on:** the owner's decision on pull request 110, which adds
  eight pages and edits the index. **Owner:** none.

**What is wrong today.** Ran: 13 pages of `docs/` are not linked from `docs/README.md`: `REDLITE_DEV88_EVIDENCE`,
`_PUBLIC`, `_RELEASE`, `_TOKENIZER`, `_PLAN` and the eight `_PLAN_A` to `_PLAN_H`. The pages of this plan will add to
them. The review's row says "the fifteen defects"; the page has three rounds with 15, 24 and 19 findings.
`docs/REDLITE_DEV87_STATE.md` line 3 says "Not released."; it shipped in 0.11.0. The table "Milestones of 0.5 to
0.11" has nothing on dev88.

**Files.** `docs/README.md`, `docs/REDLITE_DEV87_STATE.md`, `tests/test_public_text.py`.

**Decisions.**
- The test, `test_the_index_links_every_page`: for each `docs/*.md` but `README.md`, `(NAME.md)` or `(NAME.md#`
  occurs in `docs/README.md`; a page `REDLITE_DEVnn_PLAN_*.md` may be linked from `REDLITE_DEVnn_PLAN.md` instead.
  The failure lists the missing names.
- New rows after the dev88 ones: the tokenizer, the evidence, the release script, the public pages, each in the words
  of that page's own first paragraph; one row for `REDLITE_DEV88_PLAN.md` and one for `REDLITE_DEV89_PLAN.md`: "The
  development plan of devNN and its track pages". `RUNBOOK_24GB.md` and other new pages get a row from their own
  package.
- The review's row: "Three review rounds of everything since 0.11.0 (dev88): 58 findings, what was fixed, what was
  left".
- `REDLITE_DEV87_STATE.md`: "Not released." becomes "Released in 0.11.0."
- The heading "Milestones of 0.5 to 0.11" stays until P5.

**Steps.**
- [ ] The test; it fails with the names above. The rows; it is `OK`. `test_site.py` too.
- [ ] Commit `dev89: the index names every page, and a test keeps it so`.
- [ ] Tell whoever merges dev88's C3 and D: a new page without a row now fails the tests. That is wanted.

**Must not change:** existing rows but the review's.

**Done when:** the test is `OK` with the plan pages of dev89 present.

**Not known:** which rows pull request 110 already adds: take its version of a row where both exist.

---

## P3: what dev88 ran and FINDINGS calls not started

- **Source:** PG2. **Size:** S. **GPU:** no. **Depends on:** dev88's track C3 (the growing state as the default,
  branch `dev88-wip/C3-fix1`, commit `809ec4f`) and track D (branch `dev88/verify-conc`, commit `470a710`) merged or
  closed. Done once, after both. If one of them is still open on the day a release is prepared, do the other's half
  and P5. **Owner:** none.

**What is wrong today** (read). FINDINGS section 12, search `did not:`, lists under "What dev88 set out to measure and
did not" the speed of the growing state, five xhard runs per engine and the third token of a draft pass, and says
"Neither of the last two was started." All three have been run or begun since the GPU recovered on 2026-12-26. ROADMAP
line 3 says "State of 2026-12-24 (release 0.11.0)", and its "Next", items 1 and 2, know nothing of it.

**Files.** `docs/FINDINGS.md`, `docs/ROADMAP.md`, `README.md` ("After 0.11.0 a 21.6K-token prompt"; on pull request
109 also in README, on 110 in `docs/QWEN4.md`), `docs/README.md`, `tests/test_public_text.py`, and what the branches'
own lists name.

**Decisions.**
- **C3's sentences are already written.** `git show 809ec4f:docs/REDLITE_DEV88_MEMORY.md`, section "Entries for shared
  files": old and new wording for CHANGELOG, `CLAUDE.md`, FINDINGS, README, ROADMAP item 2, the index, the chart
  `qwen4_context_memory` and its record. Use them as they stand. The study's own first wording ("is still not measured
  on a GPU at full speed") is false: two series of three pairs were measured on 2026-12-26.
- **D's result, as it is today:** `git show 470a710:docs/REDLITE_DEV88_VERIFY.md`, section "Entries for shared
  files". Not kept: +2.58 and +1.58 % in two series against a bar of more than 2.0 %. FINDINGS and README get
  nothing. ROADMAP, "Next", item 1, one more sentence: "Running the experts of a pass's rows side by side gives the
  same bits and gained 2.58 and 1.58 % in two series on the M4 Max, under the bar in the second: not kept (dev88)."
  If [track M](REDLITE_DEV89_PLAN_M_MEASURE.md) decides otherwise later, that package rewrites it.
- The FINDINGS bullet "Because the GPU was held back" keeps only what is still open. The xhard runs: "were started
  after the GPU recovered; their results come with their own page", until their record is in `benchmarks/` with all
  runs. No number of an unfinished set.
- FINDINGS, "No new speed is given here", gets: "The GPU was back at full speed on 2026-12-26 after a restart."
- ROADMAP line 3: "State of DATE: release 0.11.0 and what `main` has after it."
- `STALE`: `Neither of the last two was started`.

**Steps.**
- [ ] Ask the integrator, or look in `git log main`, what became of C3 and D. The phrase into `STALE`; the test fails.
- [ ] Apply C3's list, then D's sentence. Draw the charts if `charts.json` changed. The three test files are `OK`.
- [ ] Commit `dev89: FINDINGS and the roadmap know what dev88 measured`.

**Must not change:** the memory figures of 2026-12-25 and their dates.

**Done when:** `git grep -nE "opt-in.{1,3}RL_QWEN4_GROW|Neither of the last two" README.md docs/FINDINGS.md
docs/ROADMAP.md` is empty (with C3 merged).

**Not known:** if C3 is closed without a merge, the state stays opt-in: FINDINGS and ROADMAP then say that its speed
was measured on 2026-12-26 within the 2 % allowed, and why it is still opt-in, in the words of whoever closes it.

---

## P4: a check that finds the "after 0.11.0" marks at a release

- **Source:** PG12, corrections 1, 2, 3 and 5. **Size:** S. **GPU:** no. **Depends on:** nothing. **Owner:** none.

**What is wrong today.** `main`'s pages mark what no release has yet: README seven times "after 0.11.0" and once "in
no release yet", FINDINGS "no release has it yet", FINDINGS, ROADMAP and the guide "since dev88". At the release each
must go, and nothing checks it: after 0.11.0 some stayed behind. Three of README's begin with a capital, one stands
over two lines, so a plain grep misses half.

**Files.** Create `scripts/dev/release_marks.py`. Change `scripts/release.sh` (in `checks()`, after the line with `has
no \"## $V\" heading`), `tests/test_release_script.py`, `tests/test_public_text.py`.

**Decisions.**
- `release_marks.py VERSION [ROOT]`: prints `PAGE: ...30 characters MARK 30 characters...` per mark, exit 1 if any,
  0 if none, 2 on a bad call. A function `marks(root, version) -> list[str]` serves the test.
- The marks, case-insensitive, in text whose whitespace is flattened: `after (release )?v?PREVIOUS`, `in no release
  yet`, `no release has it`, `since dev88`. PREVIOUS is escaped, and followed by no digit.
- PREVIOUS is the first `## X.Y.Z` heading of `CHANGELOG.md` below VERSION, compared as numbers. Not "the last tag":
  `publish` runs the same checks when VERSION's tag may exist. Not a tag at all: the CI's clone may have none. No such
  heading: only the fixed marks are looked for.
- The pages: `README.md`, `site/index.html`, `docs/FINDINGS.md`, `docs/ROADMAP.md`, `docs/README.md`,
  `docs/REDLITE_DEV86_SUBAGENT.md`, `docs/INSTALL.md`, `docs/USAGE.md`, `docs/CODING_AGENTS.md`, `docs/QWEN4.md`,
  `docs/PERFORMANCE_RECORDS.md`, `docs/CORRECTNESS.md`, `docs/LAUNCHER.md`, `docs/DEVELOPMENT.md`; a missing one is
  skipped. Not CHANGELOG and not the `REDLITE_DEV88_*` pages: there the words are history.
- `release.sh`: prints the marks on stderr, then `die "the pages still say what only main had before $V (see above)"`.
- `test_public_text.py`, `test_no_mark_of_an_unreleased_main`: when `CHANGELOG.md` has no `## Unreleased` heading, the
  list of `marks(ROOT, VERSION)` is empty; otherwise the test is skipped with `main is ahead of the release`. So the
  pull request of the release fails, not `main` after it.

**Steps.**
- [ ] `tests/test_release_script.py`, with the class's own helpers (`write`, `commit_and_push`, `refused`): the
  temporary repository gets `scripts/dev/release_marks.py` and a CHANGELOG with `## 1.2.3` and `## 1.2.2`. A README
  with `After\n1.2.2 it also counts` is refused and the output names `README.md`; `after 1.2.20` is not; `In no
  release yet` in FINDINGS is; the same words in CHANGELOG are not; the existing good run still passes.
- [ ] Run `... -p 'test_release_script.py' -v`: the refusals fail (the script goes on). Write the script and the two
  calls. `OK`, and the test in `test_public_text.py` is `skipped 'main is ahead of the release'`.
- [ ] `python3 scripts/dev/release_marks.py 0.12.0` prints the marks of today and exits 1: the list for P5.
- [ ] Commit `dev89: a release refuses pages that still say "after 0.11.0"`. Then `$GPU scripts/dev/local_ci.sh`.

**Must not change:** the order and text of the other checks of `release.sh`; what `publish` does without `--yes`.

**Done when:** both test files are `OK` and the command of the third step lists README, FINDINGS, ROADMAP and the
guide.

**Not known:** marks in other words. When P5 finds one, add it to the list with its test.

---

## P5: the text of release 0.12.0

- **Source:** PG12, with PG6 and PG8. **Size:** M. **GPU:** the regression suite on the release commit, about 9
  minutes. **Depends on:** P1 to P4; the decisions on pull requests 109, 110 and 111 and on dev88's C3 and D.
- **Owner:** QP5. Is 0.12.0 to be made now? Options: (a) yes, with what `main` holds; (b) after C3 or another package
  the owner names; (c) not yet. Without an answer: nothing of this package is done, and `main` keeps its marks.

**What is wrong today.** Nothing: the marks are right until the release. Five places on `main` lack one and are wrong
for whoever installs 0.11.0 (ran against the launcher of tag `v0.11.0`): `delegate` "refuses any other" server on its
port (0.11.0 asks only `/health`), `--idle-unload` "with either server" (0.11.0 refuses it with `--native`), `service`
in the list of `redlite --help`, `redlite service uninstall` under "Stop a server", and "or another server holds the
port" in the exit codes (its mark reads as if it covered only 129, 130 and 143). The guide and the site say "no token
counting", true for 0.11.0 only. If the owner chooses (b) or (c) for more than a month, add "(after 0.11.0)" to those
five as a package of its own.

**Files and decisions,** in this order, on a branch `release/0.12.0`:
1. `VERSION`, `pyproject.toml`, `redlite/__init__.py`. `CHANGELOG.md`: "## Unreleased" becomes the version and the
   date, in the form of the 0.11.0 heading. The formula comes after the upload
   (`docs/REDLITE_DEV88_PLAN_F_RELEASE.md`).
2. CHANGELOG, an opening paragraph like 0.11.0's, with what changes for a user: `serve --qwen4 --native` without a
   name takes ISTA IQ3_S first; `input_tokens` no longer holds the reused part; a request with a web page's `Origin`
   is a 403 without a key; a client that closes its half gets no answer; a busy port and a bad `--state-dir` end the
   start; `--batch` above 3276 is refused. Check each against the entries below it. The line `Pages, one help string
   and the site builder, after release 0.11.0; nothing in the runtimes changed.` stands under the tokenizer's
   entries: it gets its own bold heading "Pages" and loses its second half, which is false for the release.
3. README, the tarball block: seven times `redlite-0.11.0-macos-arm64` becomes 0.12.0. The tarball does not exist
   until the upload: merge and publish on the same day. P1's sentence on `INSTALL.md` becomes "`INSTALL.md` in the
   tarball says the same." again; take the phrase out of `STALE`.
4. Every mark that `release_marks.py 0.12.0` prints: "After 0.11.0 (on `main`, in no release yet) it also" becomes
   "From 0.12.0 it also"; "after 0.11.0" becomes "from 0.12.0"; "since dev88" becomes "since 0.12.0".
5. README, "all passed ... for release 0.11.0": only after `scripts/regress_m4.sh` has passed on the release commit.
6. FINDINGS, "It describes `main` after release 0.11.0; no release has it yet (2026-12-26)": "It describes release
   0.12.0".
7. ROADMAP: line 3, a section "Released in 0.12.0 (DATE)" after that of 0.11.0, and "Next" without what is done.
8. `docs/README.md`: "through 0.11.0", "from 0.11.0 back", "Milestones of 0.5 to 0.11", and "(dev88)" in the rows.
9. The guide, search `no images, no token counting`: "From 0.11.0 it also answers `POST /v1/messages`, the Anthropic
   Messages endpoint. From 0.12.0 it counts tokens too and reads a line of text in place of an image. Two Claude Code
   tasks ran through it on a model; the Anthropic SDK ran on the server core with a fake model only."
   Site, search `without images or token counting` (two places): "with token counting; a line of text stands for an
   image"; and `updated in 0.11.0`. "Release 0.11.0 gives ..." stays: it is history. `docs/REDLITE_DEV88_CLIENTS.md`,
   "For the release": say that this was done, with the date. `STALE`: `without images or token counting`.
10. `CLAUDE.md`: `latest release 0.11.0, tag` and `the Homebrew wrapper from the next formula`.
11. Only after the first published bottle: the replacement texts of `docs/REDLITE_DEV88_PLAN_F_RELEASE.md`, search
    `After the first published bottle`.

If pull request 110 was merged first, 3 is in `docs/INSTALL.md`, 4 in `docs/QWEN4.md` and
`docs/PERFORMANCE_RECORDS.md`, 5 in `docs/CORRECTNESS.md`; `release_marks.py` finds the marks there.

**New numbers the notes may give,** all M4 Max 48 GiB, macOS 27.3.1: the peak at a 21.6K-token prompt (26.0 GiB with
the whole context, 21.2 with the growing state, the default since track C's pull request), idle unload from 24.6 to
0.2 GiB, a 200,000-letter word tokenized in 0.22 s against 664 s. **The notes say that no speed changed:** every tok/s
of the pages is still 0.11.0's. Not claimed: the login service on a real Mac (only dry runs), anything on 24 GiB.

**Steps.**
- [ ] The owner says yes in so many words. Then step 1 of the list: `test_no_mark_of_an_unreleased_main` stops being
  skipped and fails with the list of marks.
- [ ] Items 2 to 10. The three test files are `OK`. Two readers check every new sentence against the code.
- [ ] `$GPU scripts/regress_m4.sh REF` on the branch's last commit, output to a file: `fail=0`; then item 5.
- [ ] Commit `release: 0.12.0`. From here `scripts/release.sh check 0.12.0`, `build` and `publish` as
  `docs/REDLITE_DEV88_RELEASE.md` says; `publish --yes` only on the owner's word.

**Must not change:** the CHANGELOG of older releases; the dated numbers.

**Done when:** `python3 scripts/dev/release_marks.py 0.12.0` prints nothing and exits 0, and
`scripts/release.sh check 0.12.0` passes on `main`.

**Not known:** what else `main` holds by then: read every Unreleased entry for a sentence of the pages it makes false.

---

## In work

None of this track's items. Neighbours: `dev89/swap-locale` changes the README's launcher section and
`docs/MEMORY.md`; `dev89/download-models` adds lines on `redlite download` to the README. Start P1 after both merge.

## Not planned

- **`--state-dir` for Qwen3 through the launcher** (the second half of PG3): Qwen3 checkpoints have no checksum;
  decide that first.
- **A new profile of IQ2_XXS** (PG9): the sentences are true without it.
- **"found three problems, all fixed" in FINDINGS** (PG11): the text below counts two causes in one point; not wrong
  enough to touch.
- **PG6 and PG8 as packages of their own:** they vanish with the release (P5).

## Every item of the lens

| Item | Where |
|---|---|
| PG1 cache-aware routing called the default | P1 |
| PG2 work called not started that was run | P3 |
| PG3 `--state-dir` in the README | P1 (text); the option not planned |
| PG4 "any other request resets" | P1 |
| PG5 `24gb` said to fetch E3 | P1 |
| PG6 three things without the "after 0.11.0" mark | P5 |
| PG7 four sizes in the wrong unit | P1 |
| PG8 "no token counting" in the guide and on the site | P5 |
| PG9 FINDINGS sections 2 and 3 stop at 0.5.0 | P1; a new profile not planned |
| PG10 the index | P2 |
| PG11 six small ones | P1; the FINDINGS one not planned |
| PG12 the text of release 0.12.0 | P4 (the check), P5 (the text) |
