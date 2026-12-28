# dev89 development plan

> **For whoever implements this, person or agent:** read section 4 of this page, then the page of your track, then
> only your work package. Steps use checkbox (`- [ ]`) syntax. Do one work package at a time, in the order its track
> gives. A work package says which files, which names, which messages and which tests; where it is silent, choose
> the plainest thing the surrounding code already does.

**Goal:** what a first user meets works and says the truth (the download, the first start, the tool calls of real
clients, the pages), the launcher's memory policy is right for the Macs it names, and the project can tell a 2 %
change of speed and can be checked on a 24 GiB Mac by a tester.

**Architecture:** eight tracks, each with its own page, made of work packages (WP) that land in order. Launcher,
server and page work is model-free and tested with fakes, except K7 and K10, which end with a check on the model,
and P5, which needs the regression suite on the release commit. Speed work runs as experiments with a rule that
ends them. Nothing is claimed for a Mac it did not run on.

**Tech stack:** as in dev88: C11 and Objective-C Metal under `native/` (one `xcrun clang` command per tool in
`scripts/build_*.sh`), Python 3.10+ standard library only under `redlite/`, `unittest`, GitHub Actions.

**Spec:** this page, and a read-only study of 2026-12-27 on the code of pull request 127. Eight readers (speed, the
agent, packaging, the server, the launcher, 24 GiB, the pages, the CI) wrote 90 items; a second reader tried to
refute each one: 84 were confirmed, none refuted, 5 were already known and 1 stayed unclear. The items are private
notes, not in the repository: each track page carries the evidence its packages need. Line numbers in the track
pages are those of that day, and every anchor also gives a string to search for.

Track pages:

| Track | Page | What it is | WPs |
| --- | --- | --- | --- |
| I | [REDLITE_DEV89_PLAN_I_INSTALL.md](REDLITE_DEV89_PLAN_I_INSTALL.md) | Install and first run | 8 |
| L | [REDLITE_DEV89_PLAN_L_LAUNCHER.md](REDLITE_DEV89_PLAN_L_LAUNCHER.md) | The launcher and its memory policy | 13 |
| K | [REDLITE_DEV89_PLAN_K_CLIENTS.md](REDLITE_DEV89_PLAN_K_CLIENTS.md) | What agent clients get from the native servers | 11 |
| W | [REDLITE_DEV89_PLAN_W_WORKER.md](REDLITE_DEV89_PLAN_W_WORKER.md) | The worker and its evaluation | 9 |
| M | [REDLITE_DEV89_PLAN_M_MEASURE.md](REDLITE_DEV89_PLAN_M_MEASURE.md) | Measuring speed before changing it, and the verify pass | 8 |
| J | [REDLITE_DEV89_PLAN_J_CI.md](REDLITE_DEV89_PLAN_J_CI.md) | The time the CI takes | 8 |
| N | [REDLITE_DEV89_PLAN_N_24GIB.md](REDLITE_DEV89_PLAN_N_24GIB.md) | What a 24 GiB Mac must show | 8 |
| P | [REDLITE_DEV89_PLAN_P_PAGES.md](REDLITE_DEV89_PLAN_P_PAGES.md) | The pages a user reads | 5 |

## 1. Where the project stands

Written on 2026-12-27. The only test machine is an Apple M4 Max with 48 GiB (macOS 27.3.1). The project has had no
24 GiB Mac since 2026-12-20, when the M4 Pro that produced the older numbers went away; the newest of those numbers
is of 2026-10-09 (release 0.9.5).

- Release 0.11.0 (2026-12-24) is the latest. `main` holds dev88, unreleased: section 3 of
  [REDLITE_DEV88_PLAN.md](REDLITE_DEV88_PLAN.md) has the state of each of its packages, and
  [REDLITE_DEV88_REVIEW.md](REDLITE_DEV88_REVIEW.md) the three review rounds that followed it.
- What the study found, one line per track; the track pages have the evidence:
  - I: a first download and a first start can fail without saying why. An interrupted download starts again from
    zero while the launcher says it resumes, a cut model file is announced as fully resident, and the release
    tarball has no `redlite` command.
  - L: under a locale with a decimal comma the launcher reads zero swap, and the published M4 Pro sweep rested on
    that reading; `gpu-limit` does not cover every file of the catalog; the launcher's `ssd-cpu` mode cannot start.
  - K: tool arguments whose schema uses `$ref` or `anyOf`, as pydantic and MCP tools write it, reach the client as
    strings (K1, in work), and one stray byte turns the tool calls of a turn into text.
  - W: the evaluation does not keep the names of the failed cases, and the tool limit of 600 s is too long: a
    command that hangs costs half of an xhard task's 1200 s, and under the 540 s that the skill advises the limit
    is never reached.
  - M: the request bench cannot tell a 2 % change: in dev88's track D two series that compared the same switch off
    and on gave +2.58 % and +1.58 %.
  - J: the hosted macOS job is the slowest step of every merge.
  - N: no runbook exists that a tester with a 24 GiB Mac could follow, and the old session script exits 0 even
    when its build or its checks fail.
  - P: some sentences of the public pages are no longer true of the code, and the docs index misses pages.
- Three fix branches started on the day of the study; they are the four packages marked "in work" below (I0 and
  L0b are one branch).

## 2. What dev89 delivers

The package's own "Done when" is the check; this table is the summary.

| # | Track | Outcome | Done when |
| --- | --- | --- | --- |
| 1 | I | A newcomer gets from the install to a first answer, or is told in one line what is missing | I0 to I6 pass their tests; the packaging check runs the tarball's own `redlite` |
| 2 | L | The launcher's numbers follow its own rules: swap under any locale, `gpu-limit` for the 24 GiB files of Qwen3-Next and Qwen3-Coder-Next, a shorter Qwen4 context below 40 GiB (not known to fit there) | L0a to L7 pass their tests on faked hardware records; nothing is claimed for 24 GiB before N5 ran |
| 3 | K | Tool calls of real clients arrive typed and survive a bad byte; queue, readers and unload are fuzzed | K1 to K6 pass `make sanitize` and the server tests |
| 4 | W | An evaluation run keeps what a failure needs to be understood; a trial of a worker prompt ends in a number | W1 to W5 pass their tests; W6 to W8 each end with a verdict; W9 says what was and was not measured |
| 5 | M | A bench that tells a 2 % change, then the open speed decisions taken with it | M1's one series of two equal variants meets its own bound (the interval contains 0, half-width at most 1.0 %); M4 then has a verdict |
| 6 | J | A pull request's macOS check is much shorter; J2 loses no check, and what J5 or J7 would leave out of a pull request still runs on `main` | J1 shows where the time goes; J2 has landed |
| 7 | N | A tester with a 24 GiB Mac runs one command for steps 0 to 5 and sends back one folder | N4 rehearsed on the M4 Max as a simulated smaller Mac, and labelled so; N5 waits for the owner |
| 8 | P | The public pages say what the code does today | P1 to P4 pass their tests |

## 3. Work packages

70 packages. Size: S under 100 changed lines, M 100 to 400, L more. "GPU" says what must run on the M4 Max
through the job lock beyond the final checks, which every package runs through the lock; for track J it also names
the hosted runs. Of a package that "waits for the owner" only the part that section 6 names under "Without an
answer" is done before the answer: the marks of L8, the honest check of L9, and all of N5 up to its commit, which
stays on its branch. Nothing of the others is started. I0, L0a and L0b are the sections "in work" at the head of
the I and L pages; their sizes are given here only.

| WP | What | Size | GPU | Depends on | State |
| --- | --- | --- | --- | --- | --- |
| I0 | In work: downloads that can be stopped, resumed and checked | M | no | dev89/first-fixes reaching main | merged, pull request 129 |
| I1 | A real redlite command in the release tarball | M | no | dev89/first-fixes merged | done, pull request 137 |
| I2 | Advice an installed copy can follow | S | no | I1 | done, pull request 137 |
| I3 | The release check refuses a README that names another version | S | no | I1 | done, pull request 137 |
| I4 | The engine and the download that work are named first | S | no | I2 | done, pull request 141 |
| I5 | redlite models and redlite doctor say what is on disk | M | no | dev89/first-fixes merged, I2 | done, pull request 141 |
| I6 | How to update and how to remove Red Lite | S | no | I1 | done, pull request 141 |
| I7 | --native by itself when llama.cpp for Qwen4 is missing | M | no | I4 | waits for the owner |
| L0a | In work: swap telemetry under every locale and the sentences that rested on it | S | no | dev89/first-fixes reaching main | merged, pull request 129 |
| L0b | In work: what is not a servable model file is refused before an engine starts | S | no | dev89/first-fixes reaching main | merged, pull request 129 |
| L1 | gpu-limit gives the value the documented uses need | M | no | nothing | done, pull request 138 |
| L2 | The Qwen4 memory warning also below 40 GiB | S | no | L1 | done, pull request 138 |
| L3 | The Qwen4 context below 40 GiB | S | no | L2 | done, pull request 138 |
| L4 | MTP is checked against the GPU limit with --batch too | S | no | L1 | done, pull request 138 |
| L5 | An Intel Python on Apple Silicon | S | no | nothing | done, pull request 141 |
| L6 | A warning for options the chosen engine ignores | M | no | L1 to L4 | open |
| L7 | Three small ones | S | no | L6 | open |
| L8 | What the llama.cpp launcher commands are | M | no | L7 | waits for the owner |
| L9 | ssd-cpu cannot run | M | no | L8 question 1 | waits for the owner |
| L10 | kill and Ctrl-C for run, bench and sweep | M | no | L8 question 1 | waits for the owner |
| L11 | sweep keeps its results and says when it measured nothing | S | no | L8 question 1, dev89/first-fixes | waits for the owner |
| K1 | Typed tool arguments behind $ref, anyOf, enum | S | no | nothing | merged, pull request 129 |
| K2 | One bad byte no longer loses the good tool calls of a turn | M | no | K1 | merged, pull request 134 |
| K3 | A literal <tool_call> in prose does not stop the stream | S | no | K2 (same branch) | merged, pull request 134 |
| K4 | Retry advice and a request id on every answer | S | no | nothing | merged, pull request 134 |
| K5 | A missing or null content of an assistant or tool message is empty text | S | no | nothing | merged, pull request 134 |
| K6 | A fuzz stage that storms the queue, the readers and the unload | M | no | nothing; before K11 | done, pull request 144 |
| K7 | A named tool is really called (Qwen4) | M | server check with one forced call, under 5 minutes | K1, K2 | done, pull request 144 |
| K8 | response_format and logprobs: refuse instead of silence | S | no | the owner's answer; better after K7 | waits for the owner |
| K9 | Times and draft counts in the core's log line | S | no | nothing | merged, pull request 134 |
| K10 | A side request does not cost a long conversation its state | M | state and unload checks, about 20 minutes (estimate) | C3 of dev88; its own measurement first | open |
| K11 | A slow reader does not hold the worker, Ctrl-C does not wait for one | M | no | K6 | open |
| W1 | The evaluation keeps the names of the failed cases and the work | S | no | nothing | merged, pull request 132 |
| W2 | The tool limit follows the time that is left | S | no | nothing | merged, pull request 132 |
| W3 | A stopped run's report says when a file last changed | S | no | W2 | merged, pull request 132 |
| W4 | A switch that passes a trial text to the worker | S | no | nothing | merged, pull request 132 |
| W5 | The worker is told what exit code 137 means | S | no | W2, W4 | merged, pull request 132 |
| W6 | Trial: test scripts in files, not sent again inline | S | config_parser, ten runs, about 2 hours | W1, W4, W5 | open |
| W7 | Trial: a time budget in the prompt | S | c_port and worker_pool, twenty task runs, at most 7 hours | W1, W4, W6's decision | open |
| W8 | A small test of the reviewer on known defects | M | 15 reviews, about 75 minutes (estimate) | nothing; W1 makes later trees free | open |
| W9 | The brief and the review name every public name | S | only if W8 left room: 8 to 13 reviews, about an hour | W8 | open |
| M1 | A bench that can decide a 2 % change | M | equal-variant series, 13 servers, about 20 minutes | nothing | open |
| M2 | What a pass costs by what was kept, by sampling and by new text | S | server and generate runs, about 1 hour | M1 | open |
| M3 | Profile 2 counts and times the products of a verify pass | M | Metal test, local_ci.sh, about 10 minutes on the model | nothing | open |
| M4 | The experts side by side, decided again with M1's bench | S | checks and one six-round series, about 1 hour 30 minutes | M1 with 'the bench can decide' | open |
| M5 | Attention rows and split products side by side too | M | group timings, checks and one series, about 2 hours | M4's branch and the integrator's word that D3's cancellation is overruled | open |
| M6 | Why the all-barriers control has two levels | S | twenty profile runs with clamp checks, about 30 minutes | M5 going on | open |
| M7 | One dispatch for all experts against several side by side | M | model-free bench, about 20 minutes | M4's result | open |
| M8 | The draft head on Italian text, simulated | S | no, or about 10 minutes to generate the answers | nothing | open |
| J1 | The hosted log says where the time goes | M | Metal test and local_ci.sh once; one hosted run | nothing | done, pull request 136 |
| J2 | Three macOS jobs instead of one | M | local_ci.sh once; one hosted run | J1 | done, pull request 136 |
| J3 | The Python test files side by side | M | no Metal; lock for about 20 minutes, then local_ci.sh | nothing (J1's list helps) | done, pull request 143 |
| J4 | A Metal library compiled once per process in the tests | M | local_ci.sh and regress_m4.sh --quick; one hosted run | J1's figure at 1.5 s or more per open | done, pull request 139 |
| J5 | Each K/V precision in one of the two builds on a pull request | S | local_ci.sh once; one hosted run | J4 stopped by its rule or by J1's; J2 | not needed: J4 was done |
| J6 | The two extra Metal runs move to a manual or nightly run | M | no; one hosted run | J2 | waits for the owner |
| J7 | Pull requests without native changes skip the native steps | S | no; hosted runs | J2 | waits for the owner |
| J8 | Merged branches on GitHub | S | no | the owner | waits for the owner |
| N1 | fake_mac.sh: a simulated smaller Mac | S | no | nothing | open |
| N2 | The regression suite asks the launcher's rule | M | full suite once, about 9 min | N1 | open |
| N3 | Reference hashes without llama.cpp | S | full suite twice, about 18 min, one shared with N2 | N2 | open |
| N4 | Session script for a small Mac | M | one rehearsal, about 90 min (estimate) | N1, N2, N3, and dev89/first-fixes merged | open |
| N5 | Runbook for a tester with a 24 GiB Mac | M | step 8 about 15 min (estimate); step 6 only its start | N1 to N4; step 7 on L1; dev89/first-fixes merged | waits for the owner |
| N6 | The 24 GiB statements of README, FINDINGS and site | S | no | L1, N1; with or after P1; dev89/first-fixes merged | open |
| N7 | Uncached Qwen4 expert reads with a bounded cache | S | 12 runs, about one hour | the GPU of the M4 Max at full speed | open |
| N8 | Two honest sentences | S | no | nothing | open |
| P1 | False or old statements in the public pages | M | no | dev89/first-fixes merged; look at PRs 109 and 110 first | open |
| P2 | A complete docs index, with a test | S | no | the owner's decision on PR 110 | open |
| P3 | What dev88 ran and did not run | S | no | dev88 C3 and D merged or closed | open |
| P4 | release.sh checks the 'after 0.11.0' marks | S | no | nothing | open |
| P5 | The text of release 0.12.0 | M | regression suite on the release commit, about 9 min | P1 to P4, PRs 109 to 111, dev88 C3 and D | waits for the owner |

## 4. Rules for implementers

Sections 4 and 5 of [REDLITE_DEV88_PLAN.md](REDLITE_DEV88_PLAN.md) are part of every dev89 work package (the machine,
the environment variables, one heavy job at a time, the checks before a branch is handed over, what must not
change, when to stop, the form of the report, how a package is written), with these changes and additions.

**Names.** Commits start `dev89:` and carry no tool attribution trailer. Logs go to
`$REDLITE_MAIN/.deps/dev89/<WP>/`, outside git, and the report of dev88's section 4 to `report.md` in that folder.
The version stays 0.11.0. Only P5, after the owner's yes, bumps the version and commits as `release: 0.12.0`; the
other rules hold there too. Never push, merge, tag or publish.

**Environment.** `REDLITE_MAIN`, `MODEL`, `PLE`, `MODEL_Q4`, `MTP_HEAD`, `GPU` and `REDLITE_GPU_LOCK` mean what
dev88's section 4 says; on the development Mac `.deps/dev88/env.sh` of the main checkout sets them.

**The lock.** Since pull requests 123 and 126 the lock follows the whole job and serves waiting scripts in the order
they came; a script that asks again goes to the back. A sequence that must not be interrupted is therefore one job:
`$GPU bash sequence.sh`. `make test`, `make sanitize`, `make native` and `scripts/dev/local_ci.sh` are heavy jobs
too and go through it. Never signal a `gpu_job.sh` that is not yours, never touch the lock directory.

**Before and after every timed run.** `$GPU scripts/dev/gpu_clamp.sh 10` must exit 0 with `verdict: full`. And the
plain decode check, twice in one job through the lock, the second run counted: put this command twice into a
script and run `$GPU bash script.sh`, or put it twice into the sequence that already holds the lock.

```bash
.deps/redmetal/redlite-qwen4 generate "$MODEL" --ple "$PLE" --prompt 'Explain how a refrigerator works.' --chat \
  --metal --batch 512 --cache-mib 17408 --max-tokens 200
```

It gave 75.3 to 75.9 tok/s on 2026-12-27. Under 70, do not measure: find out why first (the entry on a GPU that
macOS holds back in [WHAT_DID_NOT_WORK.md](WHAT_DID_NOT_WORK.md)). A run whose check fails is thrown away whole.

**Tests first, results after.** A test that fails for the stated reason comes before the change. A result is written
into a page only after its run. Before a pull request two readers who did not write the text check every new
sentence of a page, one against the code and one against the records.

**Tests stay on this machine.** A test never reaches the network or a real tool. A command that a test replaces gets
a path that cannot exist, never a real name: on 2026-12-27 a mutation run of a test that replaced `hf` by the words
`hf download` started the real download of a 19 GB file, which ran for about five minutes before it was stopped. A
stand-in process that has to act on a signal is a Python script that sets its own handler, not a shell with a
trap: bash 3.2 missed 2 of 1100 such signals on a hosted macOS runner.
Timing in tests allows ten times what the operation needs and does not sleep that long when all is well. Where a
track page gives a tighter upper bound (W2, K11), widen it to this rule; where the wider bound would no longer tell
the two outcomes apart (W2's call with `"timeout": true`), move the outcomes apart instead, for example with a
larger `own_limit`, or check the limit that is printed.

**Shared files.** `CHANGELOG.md`, `CLAUDE.md`, `docs/README.md`, `docs/ROADMAP.md`, `docs/FINDINGS.md` and
`docs/WHAT_DID_NOT_WORK.md` belong to the integrator, except where a work package names the file under "Files" or
in a step (P1 to P3, P5, N1, N3, N5 to N8). `README.md` is edited only where a package names it. For the others an
implementer writes the entries where its track page says: under "Entries for shared files" of the track's result
page (K, W, M, J), or in its report (I, L, and N and P, whose pages do not say).

**24 GiB.** Nothing is claimed for 24 GiB. A run on the M4 Max that imitates a smaller Mac says "SIMULATED" wherever
it names the machine (N1's chip string, `chip` in the result file), and every page that quotes it says "simulated".

## 5. How a work package is written

As in the track pages: Source (the study's items), Size, GPU, Depends on, Owner, then "What is wrong today" (the
evidence), "Files", "Decisions" (names, messages word for word, exit codes, numbers with their reason), "Steps"
(checkboxes, the failing test first), "Must not change", "Done when", "Not known". A package gives decisions, not
code.

## 6. Decisions that stay with the owner

As in dev88: a release, a download of a model file, anything published or posted, anything installed on a Mac, a
changed default that users see. Changed defaults that go ahead without an answer: L3 (on a 24 GiB Mac a UD-Q4_K_XL
or ISTA build started through llama.cpp gets a context of 262144 or 131072 beside the launcher's own note to start
with a short one, and `delegate` asks for 131072; read in the code, not run on such a Mac) and W2 (the 600 s limit
never fires under the 540 s that the skill advises), because each repairs a default that contradicts the project's
own advice; L1 (the value `gpu-limit` sets) and I4 (the context `setup-pi --qwen4` writes when only the native
server is installed), as their pages say. The questions the packages wait for, and what happens without an answer:

| Question | Package | Without an answer |
| --- | --- | --- |
| May `serve --qwen4` and `delegate` use the native server by themselves when llama.cpp for Qwen4 is not installed? | I7 | nothing is done; I4's message names what is missing |
| Should Red Lite get its own downloader (curl) in place of the Hugging Face CLI? | I, not planned | it stays with `hf` |
| What happens to the llama.cpp launcher commands (`plan`, `run`, `bench`, `sweep`) and the `ssd-cpu` mode: repair, retire or freeze? | L8, then L9 to L11 | only marks in the help and an honest `doctor`; nothing is removed, L10 and L11 are not done |
| Does the 4096 default context made for the M4 Pro 24 GiB stay? | L8 | 4096 stays |
| Was the GPU limit raised to 20480 MiB for the M4 Pro sweep of 2026-09-02? | L0a | the pages say very likely, marked as derived from the record |
| Qwen4 below 40 GiB: a 32768 context with a note, the native server by default, or called unsupported? | L3 | the 32768 context with a note |
| Should the native servers refuse `response_format` and `logprobs` with a 400 that names the field? | K8 | nothing changes |
| Should the ceiling of `delegate`'s tool limit go from 600 to 240 seconds? | W2 | 600 stays; the rule that follows the time left is built all the same |
| If the concurrent verify pass passes its rule with the new bench, may it be on by default? | M4, M5 | it is merged off by default |
| May the extra Metal runs move to a nightly or manual run, may pull requests without native changes skip the native steps, and may merged branches be deleted on GitHub? | J6, J7, J8 | nothing changes |
| May the 24 GiB runbook be published, and is a tester looked for? | N5 | the page stays on its branch; nobody is asked |
| Are pull requests 109, 110 and 111 merged or closed? | P2 (110), P5 (all three) | P2 and P5 wait; the other packages edit the pages of `main` |
| Is release 0.12.0 to be made? | P5 | nothing of P5 is done; `main` keeps its "after 0.11.0" marks |

## 7. Risks

- **Anchors move.** The three first fixes, dev88's track C3 and the hand-over of dev88's track D merge after these
  pages were written. Names such as `_check_catalog_size` come from them: search for the quoted string, and where a
  page and the code differ, the code of the day wins and the package's report says so.
- **L1's numbers are computed.** The `gpu-limit` values of L1's table come from the launcher's formula, with sizes
  read from one file's header (IQ2_XXS) and derived for two more (F2, CF2); the table has none for E3 and the
  Qwen3-Coder-Next IQ2_XXS. None comes from a 24, 32 or 36 GiB Mac. Only N5 with a tester can confirm them.
- **W2 changes the evaluation.** With a time limit of 1200 s the tool limit becomes 300 s where it was 600 s: an
  xhard run after W2 does not compare directly with the runs before it.
- **Speed near the bench's resolution.** No M package starts before M1: a gain of 2 % cannot be told today.
- **The hosted macOS runner is slow and loaded** (3 cores; a load average of 120 one minute after boot on
  2026-12-27). Anything a test times there needs the ten times of section 4.
- **The owner's open pull requests 109 and 110** move README passages that I, L, N and P packages edit: the track
  pages name where to look.

## 8. Integration, for the integrator

The steps of section 8 of [REDLITE_DEV88_PLAN.md](REDLITE_DEV88_PLAN.md) hold, with three changes that dev88
taught. Both hosted jobs, Linux and macOS, are green at the branch's last commit before a merge, not the Linux job
alone. After every merge the hosted run of `main` is read. And before a pull request two readers who did not write
the text check the new sentences of every page.

- **Order.** First what is in work: I0, L0a, L0b and K1 are one branch, `dev89/first-fixes`. Then the model-free
  packages: the tracks in any order, inside a track the order of its page and the "Depends on" column (I1 to I6,
  L1 to L7 and the parts of L8 and L9 that need no answer, K2 to K6, K9, K11, W1 to W5, N1, P1, P4; P2 after the
  decision on pull request 110, P3 after dev88's C3 and D). N6 goes with P1 after L1 and N1, and N8 at any time.
  N2 to N5, N7 and W6 to W9 need the M4 Max and follow their dependencies. M1 comes before every other M package,
  J1 before every other J package, and each J package is its own pull request, merged before the next starts. K7
  and K10 need the model; K10 also needs dev88's C3 on `main`. I7, K8, L10, L11, J6 to J8 and P5 wait for their
  answers in section 6.
- **Decided for the points the pages left to the integrator.** L1's tip for a raised but too low limit and L10's
  exit code 128 + N stand as written. J4 is kept when a hosted suite is at least 20 % shorter and reverted below
  that. M5 does not start unless M4 has kept the concurrent verify pass: until then the cancellation of dev88's D3
  stands.
