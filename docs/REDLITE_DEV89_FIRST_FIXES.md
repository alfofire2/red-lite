# dev89: the first fixes from a study of the whole project

On 2026-12-27 eight readers, one per area (speed, the agent, packaging, the native servers, the launcher, 24 GiB Macs,
the pages, tests and CI), read the project and wrote down 90 items for the next plan. A second reader checked each
one: 84 were confirmed, 5 were already known, 1 stayed unclear. The items are not in the repository. This page
describes the first eight, closed in three fixes, and one more that the check of the launcher's items added (the GPU
limit of the M4 Pro sweep). Each fix was written by one agent and reviewed by another; what the three reviews left was
then done on the merged branch. Everything here was tested without a model.

"0.11.0" in the tables says whether the released version has the defect.

## 1. Swap under a decimal-comma locale

macOS prints `vm.swapusage` in the user's locale: `used = 2116,50M` in Italian. The launcher read that as 2116 bytes.

| What was wrong | What happens now | Test (`tests/test_telemetry.py`) | 0.11.0 |
| --- | --- | --- | --- |
| `redlite pressure`, `doctor` and `sweep` said 0.00 GiB of swap, and `sweep --max-swap-delta` could not stop | the launcher asks macOS's tools for the C locale, and the parser takes a comma too | `test_parse_decimal_comma`, `test_run_asks_for_the_c_locale` | yes |
| `scripts/dev/qwen4_ctx_mem.py` ended in an error there | the same two changes | `ContextMemoryToolTests` | no, the script is newer |
| the M4 Pro sweep of 2026-09-02 was published as "zero swap growth" | about 16.6 GiB in use at its start, growth of about 0.17, 0.02 and 0.01 GiB at 2K, 4K and 8K, marked as inferred from the record | none (text) | yes |
| no page said that the GPU limit was very likely raised to 20 GiB that day | said beside the launcher's 36 to 38 tok/s in the README, the findings, the dev18 and dev51 pages and the chart, and explained on the field page and in `MEMORY.md`; two benchmark records (`m4pro-24gb-native-dev18.json`, `m4pro-24gb-dev51-full-residency.json`) quote it without the note | `tests/test_charts.py` for the chart; the rest is text | yes |

[FIELD_VALIDATION_M4PRO_24GB.md](FIELD_VALIDATION_M4PRO_24GB.md) has the arithmetic. No throughput number changed, and
40 plans (five memory sizes, two chips, four model sizes) are the same before and after, but for the reason's text.

## 2. Tool arguments with their type

In the Qwen4 and Qwen3-Coder formats the model writes every argument as text, and the tool's schema decides whether
the client gets a string or a JSON value.

| What was wrong | What happens now | Test (`tests/test_native_server_qwen4.py`) | 0.11.0 |
| --- | --- | --- | --- |
| only a plain `"type": "..."` was read, so an optional integer, an optional list or a nested object of a pydantic or MCP tool arrived as a string; pydantic refuses the list and the object (it accepts `"5"` for an integer, a strict client does not) | `$ref`, `anyOf`, `oneOf`, `allOf`, `enum`, `const`, lists of types and schemas without a type are read; where they leave no room for text the value is JSON | `test_schemas_that_are_not_text_give_typed_arguments`, `test_schemas_that_may_be_text_or_say_nothing_give_strings` | yes |
| `True`, `False` and `None`, as Python writes them, were strings too | alone, and where text has no room, they are `true`, `false` and `null` | `test_python_words_are_json_only_as_the_whole_value_of_a_typed_parameter` | yes |

A `$ref` is followed 16 times in a row at most, and one parameter may cost 2^20 schema members
(`test_a_wide_circular_schema_does_not_hold_the_server`). The rules, and the values that are written back in another
form in the next prompt, are in [REDLITE_DEV87_SERVER.md](REDLITE_DEV87_SERVER.md), section 4.

## 3. Download and first start

| What was wrong | What happens now | Test (`tests/test_cli_download.py`) | 0.11.0 |
| --- | --- | --- | --- |
| an interrupted download was said to resume, and Ctrl-C could kill `hf` before its clean-up | `hf` gets its time; the message says that the file may start from the beginning, and names the folder of partial files that are left | `test_ctrl_c_waits_until_hf_has_removed_its_partial_file`, `test_a_killed_hf_leaves_a_partial_file_and_its_folder_is_named`, `test_a_failed_download_is_not_called_interrupted` | yes |
| without `hf` even `--dry-run` ended in an error that named no file | the URLs and the folder are printed; exit 0 with `--dry-run`, else 2 | `test_without_hf_the_urls_and_the_folder_are_printed`, `test_the_tarball_text_says_that_download_needs_hf` | yes |
| free disk space was not checked | less than the size and 2 GiB: exit 2 with both numbers; `--force` goes on | `DiskSpaceTests` | yes |
| an installed copy downloaded files of 22 to 48 GB for which it has no engine | refused, and marked in `redlite models`; `--force` goes on | `test_an_installed_copy_refuses_files_only_a_checkout_runs` | yes |
| a cut or empty catalog file was taken as the best model | a file more than 0.01 GB smaller than the catalog says: exit 2 with both sizes and the command to run; a larger one passes; `REDLITE_SKIP_SIZE_CHECK=1` skips the check | `DamagedModelTests` | yes |
| `plan`, `run`, `serve`, `bench` and `sweep` accepted a folder, one part of a split model or a Qwen4 file; `chat` and `serve --native` a Qwen4 file | one line and exit 2; a split model is the sum of its parts | `ModelPathTests` | yes |

The sizes of all 22 catalog entries were read from the hub's headers on 2026-12-27, without a download. One was off by
more than the check's 0.01 GB: Q4_K_M has 48,410,988,384 bytes and the catalog said 48.40 GB; it says 48.41 now. The
other 21 are within 0.005 GB.

During the review a mutation run of these tests started a real `hf download` of a 19.3 GB file for about five minutes;
nothing was left on disk. The tests now name a command that cannot exist
([WHAT_DID_NOT_WORK.md](WHAT_DID_NOT_WORK.md)).

## For the owner

- **The comparison on the M4 Pro.** The launcher's 36 to 38 tok/s stands beside Red Lite's 32.5 (default limit) and
  46.0 (raised limit). If the GPU limit was 20 GiB on 2026-09-02, the like-for-like row is 46.0. Should the comparison
  use only that row? And was `iogpu.wired_limit_mb=20480` set by hand that day? No row was removed or ranked again.
- **Two sentences of the site** give the 36 to 38 without that note: `site/index.html`, the llama.cpp answer in the
  structured data (near line 46) and the same answer in the visible FAQ (near line 652). They were not changed.
- **A closed terminal during a download (SIGHUP)** ends the launcher at once, without a message, and the partial file
  stays. Not changed.
- **MTP heads are not size-checked,** so a cut one is not refused by this check.
- **A cut first part of an Unsloth build with a borrowed table passes.** The catalog has one size for both parts of
  these builds, so one whose own second part is missing is not checked. The ISTA-DASLab and Swift builds, which come
  without a table, are checked: their catalog size is the first part's.
- **Should `redlite download` stop needing `hf` and resume by itself (curl)?** With `hf`, an interrupted file may
  still start from the beginning.

## Not run

- No model was started and nothing was run on the GPU by hand; how often a model writes `True` or `None` is not known.
- No real `hf` run was part of the tests, and no complete download; the release tarball was not built.
- The cost of a turn that is read again because an argument is written back in another form was not measured.
- Nothing was measured on 24 GiB: the corrected numbers of the M4 Pro come from its record.

## Scope boundary

- **Tested without a model:** the three fixes, with fakes, sparse files, the echo backend and the server fuzz, on the
  Apple M4 Max 48 GiB (macOS 27.3.1, 2026-12-27).
- **Not claimed:** that the swap and the GPU limit of 2026-09-02 were measured (they are inferred); that every form of
  JSON Schema is understood (a `$ref` with an escape or a deeper path leaves the string); that a file of the right
  size is intact (its content is not checked, and a cut of a few MB may pass).
- **Still open:** the other items of the study; a file larger than the catalog says is counted as missing by
  `redlite download` (it asks for the whole free space again, or `--force`); the source of "no swap" for the 251K
  run of UD-Q4_K_XL (dev86) and in the dev87 MTP page was not found.
