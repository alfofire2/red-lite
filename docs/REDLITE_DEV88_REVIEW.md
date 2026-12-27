# dev88: a review of everything since 0.11.0

Before the next release, everything that entered `main` after `v0.11.0` (up to `705465b`: 100 files, 21,172 lines
added, 730 removed) was read again on 2026-12-26 by reviewers that had not written it. They reported fifteen defects.
Each one then went to a second reviewer, who had to reproduce it or show it in the code and could refute it: all
fifteen were confirmed. Two matter to anyone who uses the servers or `redlite delegate`; thirteen are small. Fourteen
were fixed at once, each with a test that failed first; the last one (Q0) with track C, which changed the same file.

The review itself ran without a model and without the GPU: the servers with the echo backend, the launcher with fake
engines and a fake pi, the release scripts in temporary repositories with a fake `gh`, and once the real pi 1.3.0
against a stand-in server on localhost. The fixed server core then ran once against a real model (section *How the
fixes were checked*).

Two more rounds followed, on the evening of 2026-12-26 and on 2026-12-27 (sections *A second round* and *A third
round*): 24 and 19 more findings, every one confirmed. All are fixed but one, the missing checksum of Qwen3
checkpoints (Q3); three about the same files were fixed with track C.

## What was read

| Review | What it read | Findings |
| --- | --- | ---: |
| Server core: threads and ownership | `native/redlite_native_server.c` (transport, sinks, queue, worker, readers, bind and run), its header, both server CLIs, the echo backend; own scripts on a normal and a ThreadSanitizer build of the echo server | 2 |
| Server core: trust | the same files read as an attacker reads them (the key, the routes, the limits, what reaches the log and the client), and the launcher's host and key helpers | 3 |
| Launcher | `redlite/cli.py`, `worker.py`, `service.py`, `runner.py` whole, their pages, and the parts of pi 1.3.0 and of the pinned llama.cpp that parse what the launcher passes | 6 |
| Qwen4 state and tokenizer | the growing Metal state, the state files, the Qwen4 server CLI, the heap BPE merge; a fuzz of the heap merge against the scan under the sanitizers | 1 |
| Release chain | `scripts/release.sh`, `scripts/package_release.sh`, the bottle, CI and Pages workflows, the formula script, the build scripts | 3 |

Not read: the request parsers and template renderers of the server core (the fuzz of
[REDLITE_DEV88_FUZZ.md](REDLITE_DEV88_FUZZ.md) covers them), most Metal kernel sources, the test files of the
launcher, and code older than 0.11.0 except where a change led there.

## The two that matter

**An answer cut by a stop of the server was sent as a finished answer (T0).** Ctrl-C or SIGTERM while a native server
wrote an answer ended the stream as if the model had finished: HTTP 200, `finish_reason` `stop` on the OpenAI route,
`stop_reason` `end_turn` on the Anthropic one, streamed or not. An agent took half an answer, or half a tool call sent
as text, for the whole. Release 0.11.0 does the same; the login service of dev88 makes restarts an everyday event. Now
the server answers 503 `server is shutting down` when nothing was sent yet, and on an open stream it sends an `error`
event and nothing that marks a normal end (no finish chunk, no `[DONE]`, no `message_stop`). A stop while the prompt
is still read gives the same error. A client that leaves, and a stop sequence that matches, end as before.

**A `redlite delegate` task that starts with `-` or `@` never ran (L0).** pi 1.3.0 reads what follows `-p` as an
option when it starts with `-` and as a file to attach when it starts with `@`, so a task like `- Fix the bug in
a.py` or `@a.py has a bug: fix it` ended before any request reached the model, and the report did not say why.
Release 0.11.0 has the same line. Such a prompt now gets one newline in front; the three example tasks reach a
stand-in server through the real pi with one request each, and a task that starts with a letter is passed unchanged.

## All fifteen

"0.11.0" says whether the released version has the defect too.

| Tag | Where, at `705465b` | 0.11.0 | What was wrong | What happens now | Tests that pin it |
| --- | --- | --- | --- | --- | --- |
| T0 | `native/redlite_native_server.c:2419` | yes | see above | 503, or an `error` event on an open stream | `test_native_server_clients.py`: `test_an_answer_cut_by_a_shutdown_is_an_error`, `test_a_shutdown_while_the_prompt_is_read_is_an_error`, and one for a half-written tool call; check 5 of `scripts/dev/qwen4_server_check.py` on a real model |
| T1 | `native/redlite_native_server.c:2791` | yes | requests whose client had left kept their places in the queue, so a live client got `503 server busy` behind nobody | a full queue is swept of them before a request is refused; the request the worker holds during a model load is never freed by the sweep | `test_clients_that_left_give_their_queue_places_back`, `test_a_sweep_of_the_full_queue_leaves_the_request_that_waits_for_the_load` |
| S0 | `native/redlite_native_server.c:2424` | yes | the log lines of a failed generation and of an unparsed tool call wrote client or model text as it came: terminal escapes, a forged line | one escaping helper (`log_text`) for every line that holds such text, the failed-load line included | `test_client_and_model_text_is_escaped_in_the_log` |
| S1 | `native/redlite_native_server.c:2706` | yes | a server without a key took a POST from any web page open in a browser on the same Mac (a `text/plain` request needs no preflight) | without a key, `Origin: null` or an `http(s)` origin whose host is not `localhost`, `127.0.0.1` or `[::1]` is a 403 before the body is parsed | `test_without_a_key_a_request_of_a_web_page_is_refused`, `test_other_origins_and_a_key_pass` |
| S2 | `native/redlite_native_qwen4_server_cli.c:237` | no (idle unload is new) | when the model could not be loaded again after an idle unload, the client got the loader's message, with the absolute path of the file | a fixed sentence; the reason stays in the server's log | `test_a_failed_load_is_an_error_and_the_next_request_tries_again` |
| L0 | `redlite/worker.py:399` | yes | see above | one newline in front of such a prompt | `test_a_prompt_that_looks_like_an_option_or_a_file_reaches_pi_as_text` |
| L1 | `redlite/cli.py:979` | yes | a closed terminal or a dropped ssh session (SIGHUP) ended `delegate` without its clean-up: pi, its command and a server still loading lived on | the clean-up of SIGTERM, exit code 129; a run under `nohup` goes on; a further signal does not cut the clean-up short | `StoppedDelegateTests` in `test_worker.py` |
| L2 | `redlite/service.py:164` | no (the port check is new) | the port check before `serve --qwen4` refused what llama-server takes as `--host`: a comma-separated list and a UNIX socket path; a label of 70 characters was a traceback | each address of a list is checked, a `.sock` path is not; a bad host name is one line | `test_the_port_check_takes_the_hosts_llama_server_takes`, `test_a_host_that_cannot_be_looked_up_is_a_port_error` |
| L3 | `redlite/worker.py:672` | yes | `delegate --review N` showed the half sentence of a review that was stopped as its verdict | `(the review did not finish: REASON; the work is NOT reviewed; its last text follows)`; the exit code stays 0 and `reviews[].ok` is false | `test_a_review_that_did_not_finish_is_not_shown_as_a_verdict` |
| L4 | `redlite/worker.py:135` | yes | event logs, sessions and the server log under `~/.cache/redlite` were readable by every user of the Mac; they quote tasks, source files and command output | the folder is 0700 (set so when it exists), a log written to a folder the caller names is 0600 | `PrivateStateTests` in `test_worker.py` |
| L5 | `redlite/worker.py:443` | yes | a `--cwd` that is not a directory ended in a traceback, after a server might have been started | `DELEGATE FAILED: --cwd DIR: not a directory`, before any server is probed | `test_a_missing_cwd_fails_before_any_server_is_probed_or_started` |
| Q0 | `native/redlite_native_qwen4_server_cli.c:229` | half | without `--ple`, an n-gram table (part 2 of a build) replaced on disk is not noticed by the reload after an idle unload (new) nor by the tag of a checkpoint, which hashes part 1's size twice (in 0.11.0) | fixed with track C: the server names part 2 itself, so the reload refuses a replaced one and the tag holds its size | the table path cases of `redlite-qwen4-offline-test`; on a real model `scripts/dev/qwen4_server_check.py MODEL_PART_1 --unload` without `--ple` (the reload only; the tag was read, not tested) |
| R0 | `scripts/release.sh:140` | no (the script is new) | `build` accepted binaries of another commit when `HEAD` moved while they were compiled | the commit the checks were made on is kept: `build` refuses and removes its tarball when `HEAD` is elsewhere, `BUILDINFO` is compared with that commit, and `publish` tags it | `test_build_refuses_when_head_moves_during_the_build`, `test_publish_without_yes_changes_nothing` |
| R1 | `scripts/package_release.sh:64` | yes, the released tarball is clean | the Python part of the tarball was a copy of two folders, so a file git ignores (`.DS_Store`, a log) went into the public tarball; the clean-tree check does not see such files | only tracked files are copied, with the content of the working tree; the list and content of the packaged Python files did not change, and nothing of the 0.11.0 tarball is lost | `test_only_tracked_files_as_they_are_in_the_working_tree`, `test_without_git_the_folders_are_copied_whole` |
| R2 | `scripts/release.sh:121` | no | `--allow-no-macos-ci`, meant for a job the runner dropped, also let a macOS job through that ran and failed | a failure is refused with the flag too; for the rest the refusal and the note say what was found (cancelled, still running, none); a successful rerun wins | `test_a_macos_job_that_failed_is_not_waived`, `test_the_macos_refusal_and_the_note_name_what_was_found` |

One more thing a review saw and did not list: the pages and the help said `delegate` never opens the key file. In
0.11.0 that was so; since dev88 it reads the file once to check that it holds one usable line. It keeps, prints and
sends no key. The four sentences are corrected (`README.md`, `docs/REDLITE_DEV86_SUBAGENT.md`, `CLAUDE.md`, the help
of `--api-key-file`).

## What a client or a user can notice

- **An agent that talks to a native server** gets an error, not a short answer, when the server is stopped under it.
  A client that retried only on errors now retries; one that showed whatever came now shows an error.
- **A web page cannot use a local server that has no key.** Tools without an `Origin` header (curl, the SDKs, pi,
  Claude Code, Hermes) and installed apps with their own scheme (`app://`, `vscode-webview://`, `tauri://`,
  `chrome-extension://`) are not affected. A web interface whose page comes from another origin cannot call the API
  from a browser at all, with or without a key, because the server sends no CORS headers: it needs a proxy that serves
  the page and the API under one name, and a key. A page that reaches the server through a name it rebinds to this
  Mac posts with that name as its origin and is refused as well. `GET /health` is always answered.
- **`redlite delegate`**: exit code 129 after a hangup; a report that says when its review did not finish; a
  `~/.cache/redlite` that other users cannot read.
- **`scripts/release.sh`**: the flag for a dropped macOS job no longer covers a failed one.

## What the reviews found sound

- **Threads of the server core.** What the readers (a `count_tokens` runs on one) and the worker share, who closes
  which descriptor on every path of a connection, unload and load on the worker thread only, a request that arrives
  while an unload starts, the counters and the condition variables. A ThreadSanitizer build of the echo server gave no
  report under the reviewer's scripts (a reset in the backlog, dead queued clients, staggered requests).
- **The key.** The key file (empty, a blank first line, CRLF, blanks, an over-long line, a directory), `Bearer` and
  `x-api-key` given twice or in another capitalisation, the exemption (only `GET` on `/health` and `/v1/health`), the
  exact route matching, the limits, and the rule that `redlite serve --qwen4 --native` beyond loopback needs a key
  (the other servers start there with a warning).
- **The growing Qwen4 state.** Sizes and offsets are 64-bit, a grow that fails partway leaves a state the next grow
  handles, and K/V steps in flight are finished before a grow.
- **The heap BPE merge.** A fuzz of the heap merge against the scan under ASan and UBSan: 80,000 words on 400 random
  vocabularies, none differs. Not covered there: words of exactly 64 symbols at the default limit, and very long
  words.
- **The workflows.** No input is expanded inside a `run:` block, permissions are read-only except in the bottle's
  publish job, CI uses `pull_request`, and `publish` without `--yes` makes no tag, push or release.

## How the fixes were checked

Three branches, one per area, each by one implementer and one reviewer who had not written it. Per finding: a test
that fails for the stated reason, kept with its failing output, then the smallest change, one commit. Each reviewer
reverted the fixes one at a time in a worktree of its own and saw the tests fail.

| Branch | Findings | Reverts that a test caught | Last full run (Apple M4 Max 48 GiB, macOS 27.3.1, 2026-12-26) |
| --- | --- | --- | --- |
| launcher | L0 to L5 | 12 of 13 (the one that survives is the mode given to `mkdir`, which the `chmod` on the next line repeats) | `make test`: 496 tests, 15 skipped (the SDKs are not installed in that Python) |
| release tools | R0 to R2 | 3 of 3 | `make test`: 488 tests, 15 skipped |
| server core | T0, T1, S0 to S2 | 10 of 11 (the one that survived, the escaping of a refusal's message, got its test at integration) | `scripts/dev/local_ci.sh`: PASS; then `scripts/dev/qwen4_server_check.py MODEL --ple TABLE --mtp --mtp-depth 2` on ISTA IQ3_S: every check passed, the changed check 5 included |

The server's reviewer also ran a storm on a ThreadSanitizer build and on an ASan and UBSan build of the echo server:
20 rounds of 8 clients that leave and 5 new requests around each reload after an idle unload, then a SIGINT; neither
gave a report (a planted unlocked counter was reported, so the build does see races). Of 24 hostile forms of `Origin`
(capitalisation, a trailing dot, userinfo, IPv6 forms, the header twice, blanks, 20,000 characters) all got the 403;
no `Origin`, local origins, `app://`, `vscode-webview://` and `tauri://` got through.

The real pi was run by the launcher's implementer and again by its reviewer: the three tasks of L0 and a control each
gave exit 0 and one request. The signals of L1 were sent for real against fake programs: a hangup during the task,
during a server's load, twice, followed by Ctrl-C or SIGTERM during the clean-up, a closed pseudo-terminal, and under
`nohup`; the nine interrupted cases exit with 129 and leave no process.

## Left as it is

- **Q3** (second round): Qwen3 checkpoints have no checksum, so a file damaged in place with the right length is
  loaded. A checksum changes the file format in the engine's state path, which is more than a review fix;
  [REDLITE_DEV43_STATE_CACHE.md](REDLITE_DEV43_STATE_CACHE.md) says so.
- `redlite serve --qwen4` on llama.cpp without a key warns that the server "answers anyone who reaches it" also for a
  list of loopback addresses and for a socket path. The warning is wrong there and errs on the safe side.
- In a `--host` list that holds `::`, llama-server listens on IPv6 only, while the port check also looks for an IPv4
  listener: such a list can be refused although llama-server could start.
- `redlite service install` still takes `--host` as one host, so a list or a socket path is refused there.
- A signal in the few milliseconds between the start of pi or of a server and the code that cleans up after them
  skips the clean-up. This was so for SIGTERM before; it was read, not reproduced.
- Logs written before this change keep mode 0644 inside the 0700 folder: the folder protects them, a copy would not.
- `scripts/release.sh`: `gh run view` shows the last attempt of a run, so a failed macOS job whose rerun was cancelled
  or is not finished counts as cancelled or running, and the flag lets it through (from how `gh` is known to behave,
  not tried against GitHub). `HEAD` that moves away and back during a build is not seen. Only the conclusion
  `failure` is refused with the flag.
- With `RL_SERVER_DEBUG_REUSE` set, `redlite-server` prints up to twelve decoded tokens of a prompt as they are: an
  opt-in debug line outside the core, which the escaping does not reach.
- No allowlist of `Host` names: Tailscale Serve and other proxies reach the server under their own names.

## A second round, the same evening

A second round read the branch with these fixes through five other lenses: the server core after the fixes, the files
the servers keep on disk, what a new user meets in a checkout and in the release layout, whether the pages are true,
and whether the tests can fail. It reported 24 findings, each confirmed by a second reviewer; four are important.

Corrected in this pull request, because they are about the fixes above or about pages written today:

- The new 403 told the user to start the server with `--api-key-file`, and this page said the same. A key does not
  help a page of another origin: the server sends no CORS headers and answers a preflight with 401. The text of the
  403 and the pages now say what is true.
- `CLAUDE.md` still described two threads of their own for `count_tokens`; a count runs on the reader that read the
  request, up to eight at once.
- Seven false or stale sentences: this page on which server needs a key beyond loopback, the fuzz page and the
  changelog on "no real model", the release page on the bottle's dry run and on the CI limit, the README's exit codes
  of `delegate`, the sub-agent page on the skill's advice.

Fixed in pull request 127 (commits from the evening of 2026-12-26 on), each with a test that failed first, for the
gaps in the tests on a defect planted for it:

| What was wrong | What happens now |
| --- | --- |
| Started with `python3 -m` (the checkout's `bin/redlite`, the tarball's alias, the Homebrew wrapper, the server `delegate` starts), the launcher imported Python files from the current folder: a project's own `random.py` broke it or ran inside it. Important; release 0.11.0 does | It starts with `python3 -I -c '...' ROOT ARGS` and imports nothing from that folder. The Homebrew wrapper that 0.11.0 installed keeps the old form until the next formula |
| `serve --native --coder` and `chat --coder` without a Coder file named the download of the Instruct model. Important | They name `redlite download coder` and `coder-48gb` |
| Launcher commands that need the llama.cpp engines ended in a traceback when they were missing, and the advice `redlite bootstrap` cannot work in an installed copy. Important | One line that fits the installation, exit 2; `redlite bootstrap` outside a checkout says that it needs one |
| A mistyped model or brief path gave a bare path or a traceback; `redlite doctor` did not report `redlite-server`; a bad `REDLITE_PORT` made every command a traceback | One sentence with the full path, exit 2 (`serve --qwen4` lists the builds it finds instead); `native_redlite_server` in `doctor`; the variable and its value in one line, exit 2 |
| No test noticed a sanitizer report, a crash or a hang of the echo server while it shut down | `FakeServer.stop()`: any status but 0, a report on stderr or a kill after 10 s fails the test or its class |
| No test noticed a `redlite serve` path that does not hand `--api-key-file` to its engine, nor a real server that reads the key file and does not hand the key to the core | One test over all four paths; `server_check.py` and `qwen4_server_check.py` check 401 without the key, 200 with it and an open `/health` (they need a model) |
| No test noticed the one-server-per-port lock released before the server had loaded, nor a `count_tokens` limit that no longer grows with the context | `test_the_lock_is_held_while_the_server_loads`; `test_the_count_limit_grows_with_the_context`, at a context of 262144 |

The sanitized protocol tests, run with the stricter helper, showed no report that had been hidden until then.

Four were about the files in `--state-dir`. Three are fixed with track C, which changed the same code; the tests are
in `redlite-statecache-offline-test`, without a model:

| | What was wrong | What happens now | Test |
| --- | --- | --- | --- |
| Q1, important | After an upgrade, or a change of `--mtp` or `--batch`, an old checkpoint of `redlite-qwen4-server` was neither restored nor replaced: its prompt was read cold every time until the size limit evicted the file | A file counts as stored only when its header, length and ids fit; any other file under that name is replaced (a directory there is not: the store fails and is logged at each try) | `replaced_test`; with a model `scripts/dev/qwen4_server_check.py --state` |
| Q2 | `redlite-server` and `redlite-generate`: a checkpoint larger than `--state-max-mib` removed every other checkpoint and then itself | It is not written and removes nothing; one line on stderr per process. The Qwen4 server uses the same guard in place of its own | `limit_test` |
| Q3 | Qwen3 checkpoints have no checksum | Not fixed: see *Left as it is* | |
| Q4 | A checkpoint write that was killed left a `.tmp` file for good | The trim removes it when no process has its pid; it also runs when a folder is opened | `leftover_test`; with a model `qwen4_server_check.py --state` and `server_check.py --state-restart` |

What that round ran and found sound: the Anthropic event stream on twelve kinds of ending, and a storm of SIGTERMs
with requests running, queued, half sent and counting, on ASan and ThreadSanitizer builds of the echo server: every
process exited, every live client got an answer or an error, no report.

## A third round, on 2026-12-27

A third round read what the second had not: the login service against launchd's states, every option of the two native
servers and of the launcher's `serve`, how `redlite delegate` reads pi's event stream and stops pi, and the command
lines the pages give. Nineteen findings, each confirmed by a second reviewer who ran it or showed it in the code; five
are important. All are fixed in pull request 127, each with a test that failed first (the two about `CLAUDE.md` are
corrections of its text). The last column says whether release 0.11.0 has the defect, where that was read in its code.

| | What was wrong | What happens now | In 0.11.0 |
| --- | --- | --- | --- |
| S0, important | `redlite service status` printed another program's `/health` as the service's own and exited 0 while the job was not loaded or kept failing; with a key file it advised `uninstall`, which does not stop the other program | It says that something else answers on HOST:PORT, gives launchd's state and the next step, and exits 1 | no: the service is new |
| S1 | The launcher's probes of its own server used the proxy of the environment or of macOS: `service install` would wait its 600 s for a server that is up (seen with a fake `launchctl` and the wait cut to 5 s), `service status` and `delegate` saw no server | One opener without proxies for every probe of a local server | `delegate`'s probe: yes |
| S2 | `service install` printed no note about a folder macOS protects when a link leads there | The path is compared as given and resolved; the plist keeps the link | no |
| O0, important | An empty `--host` (`--host "$HOST"` with `HOST` unset) is every interface, and `redlite serve --qwen4 --native` started it without a key | The launcher treats it as 0.0.0.0: refused without a key, or a warning. Both native servers refuse an empty host | the start without a key: no |
| O1, important | Qwen3-Next: a `--batch` above 3276 was accepted, then a prompt chunk above 3276 tokens failed with `invalid batched top-k pair layout` whenever the expert cache had 1024 slots or more, which the 4096 MiB default has (seen on the M4 Max with the binary of 2026-12-26 on a 5596-token prompt, with every expert resident and with the 4096 MiB cache) | Refused at the start with the Metal backend: `--batch N: at most 3276 (32768 / top-k)` | yes |
| O2 | `redlite-server` and `redlite-generate` ended with exit code 2 and no line for a bad option value | `invalid value for OPTION: VALUE`, exit code 2 | yes |
| O3 | `redlite-server` loaded the model before it found its port busy, its host wrong or its `--state-dir` unusable | Port and `--state-dir` come before the model; an unusable `--state-dir` is exit code 1 (it was a warning); `serve --native` checks the port first | yes |
| W0, important | `redlite delegate` split pi's event stream with `splitlines()`: an event that held U+2028, U+2029 or U+0085 was dropped, and a cut answer became `DELEGATE DONE` | The stream is split at line feeds only | yes |
| W1, important | A pi that does not end on SIGTERM, or a process it left on its output, kept `delegate` waiting for ever | SIGKILL 5 s after the SIGTERM; a few seconds for the rest of the output once pi has exited; a signal to `delegate` during those waits leaves nothing of pi's process group behind | yes |
| W2 | More than a pipe's worth on pi's stderr blocked the run until the time limit | stderr goes to a temporary file, its end is read afterwards | yes |
| W3 | One byte that is not UTF-8 in pi's stream gave a traceback, no report and no event log | Such bytes are replaced | yes |
| W4 | Every update of a printing command was kept in the event log, about 1 MB/s | Only the newest update of each tool call | yes |
| W5 | With `--review`, the files the reviewer changed were only in `--json`, its event logs nowhere | Both are in the report | yes |
| W6 | After a fix round the report's commit range left out the task's commits | From the HEAD before the task to the HEAD after the last fix | no: its report has no commit range |
| W7 | The loop guard stopped a drafted grid of equal values and missed a loop in text without spaces | The copies must fill 2000 characters; text without spaces is compared by character | yes |
| C0 | `delegate`'s exit code 2 (a wrong option, a key or task file that is not there, an unknown build to start: nothing started) was in no list | In `--help`, the guide, the README and the skill | yes |
| C1 | The banner of `serve --qwen4 --native` said "two drafts, first-draft gate 0.7" whatever `--engine-args` set | `MTP as given in --engine-args` | yes |
| C2 | `CLAUDE.md` gave 512 as `redlite-generate`'s default `--batch`; it is 2048 since dev34 | Corrected | |
| C3 | `CLAUDE.md` said the Qwen4 Metal test runs twice; it runs three times | Corrected | |

Limits that stay, and are named in the pages: the loop guard can still take a grid from about 24 by 24 on, or a long
table or log whose lines differ in one word, for a loop; it does not find a loop in one long run of Latin characters
without a space, nor one whose passage of 12 words or fewer carries a counter; a process that a command of pi moved to
a session of its own goes on after the run; `--batch` is refused only with the Metal backend, so not on Linux; with an
expert cache under 1024 slots a chunk above 3276 tokens could work, because the prefill split it whenever its tokens
used more experts than half the cache holds, and it is refused now as well.

## Scope boundary

- **Tested without a model:** every fix, by the tests named above with the echo backend, fake engines, a fake pi and a
  fake `gh`.
- **The state files (Q0, Q1, Q2, Q4), on 2026-12-27:** tested without a model by the tests named above. On the Apple
  M4 Max 48 GiB (macOS 27.3.1), `scripts/dev/local_ci.sh` and, with models, the Qwen4 state, idle unload and reserve
  checks with one draft on ISTA IQ3_S, the check of a replaced part 2 on UD-Q4_K_XL (the server from before the fix
  answers 200 there and fails it), a stale file replaced and then restored on ISTA IQ3_S, and
  `scripts/dev/server_check.py --state-restart` on Qwen3-Next IQ2_XXS passed on `fbb1e7d`, before `main` was merged
  into the branch; on the merged branch `scripts/dev/local_ci.sh` passed again (2026-12-27, 10:48 to 11:01), the
  checks with a model were not repeated there. The Qwen4 state check now plants a stale checkpoint and a killed
  write's file, `--state-restart` such a file for `redlite-server` and one for `redlite-generate`; on the programs
  from before the fixes both checks fail on those lines and on nothing else. Q2 was not provoked with a model, and
  nothing of the state files was built on Linux before the hosted run of this pull request.
- **Validated on a real model, of the first round:** only the server core's fixes, once, by the Qwen4 server check on
  ISTA IQ3_S with MTP depth 2 on the Apple M4 Max 48 GiB (macOS 27.3.1, 2026-12-26). `redlite-server` (Qwen3-Next)
  shares the core and was not run with a model before the merge. After it, on 2026-12-27 from 02:00 to 02:15, the
  merged fixes (`00c6459`) ran `scripts/dev/local_ci.sh` and three checks with a model on the same Mac, all passing:
  the Qwen4 server check with MTP depth 2, the idle unload check, and `scripts/dev/server_check.py` on Qwen3-Next
  IQ2_XXS. The fixes of the second and third rounds, merged (`982c19b`), ran on the same Mac on 2026-12-27 from 05:27
  to 05:48: `scripts/dev/local_ci.sh`, the Qwen4 server check with MTP depth 2 and `scripts/dev/server_check.py` on
  Qwen3-Next IQ2_XXS, all passing; `redlite-server --batch 4096` refused at once, and the binary from before that fix
  failing on a 5596-token prompt with `invalid batched top-k pair layout` (every expert resident, and the 4096 MiB
  cache); two xhard tasks through `redlite delegate` and the native server, whose runs both ended normally: one
  solution passed its hidden check (16/16), the other did not (20/30). The first hosted macOS job of that pull request
  then failed in one of the five new tests of the test helper, very likely because its stand-in for the server, a
  shell script, missed its SIGINT (trap 6 of the entry in [WHAT_DID_NOT_WORK.md](WHAT_DID_NOT_WORK.md), with the
  counts measured on a hosted runner). The stand-in was rewritten as a Python script; no code of the servers or of the
  launcher changed.
- **Not run:** a browser against a server without a key (the rule for `Origin` was tested with hand-made requests); a
  restart of the login service under a running request (the service has never been installed on a Mac); the real
  llama-server with a list or a socket path as host; a real release, the real `gh` or `origin`; a Mac with 24 GiB;
  Linux before the hosted CI of this pull request.
  Of the second and third rounds: the login service on a real Mac (every test used a fake `launchctl`), a proxy
  set in System Settings, and the `--batch` refusal on Linux, where the Metal backend does not exist.
- The review read what changed since 0.11.0 and what those changes touch. It is not an audit of the repository, and
  fifteen confirmed findings do not show that there is no sixteenth.
