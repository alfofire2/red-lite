# dev91: does a Qwen4 file find a known security bug, and does thinking help?

A model reads one C or C++ function and names the line of the bug, or 0. Three Qwen4 files were asked the same 138
questions, without thinking and with low effort. **No difference between the files is proven**, so ISTA IQ3_S stays
the recommended one. Without thinking each file finds more of the bugs, and sees one in most of the corrected
functions too. With low effort it often reaches the token limit without an answer. Record:
`benchmarks/m4max-dev91-qwen4-security.json`.

## Scope boundary

- Measured on one Mac, an Apple M4 Max 48 GiB with macOS 27.3.1, on 2026-12-31. One greedy run per file and effort.
- No code of Red Lite changed. The cases and the scripts are not in the repository: the functions come from projects
  with licences of their own.
- One function at a time, without the code around it. This is not an audit of a project, and nothing here says that a
  function called clean is clean.
- The corrected functions have the known bug removed. A model that reports another, real one there counts as wrong.
- The model was released in December 2026 and the fixes are from April to November, so it may have seen some of them.
- No cloud model and no other local model was asked the 138 questions. Two cloud models helped to make the key.

## The questions

The source is VulSpot `v2026-11-12`, its C and C++ pairs: a function before and after the fix of a published
vulnerability. One hundred fixes that change a single function of 10 to 130 lines were taken, published between April
and November 2026, at most six per project, none from Linux.

VulSpot's own line labels can point away from the bug, for one when the fix adds a missing check. Two language
models (Claude Sonnet and Claude Opus) read the hundred pairs again, each on its own, and gave the lines of the bug
and whether the function alone shows it. Kept: the pairs where both said it does, less four dropped by hand before
any run. That leaves 69 pairs from 39 projects, 138 questions. The lines of the two readers overlap in all 69, and
in 57 they also meet VulSpot's.

An answer within one line of the key is right; a corrected function wants 0. A line picked at random would be right in
17 % of the vulnerable functions.

The server was `redlite-qwen4-server` with two drafts behind the launcher's gate, a context of 16384 and at most 8192
tokens per answer.

## Results

| file | effort | right of 138 | bugs found of 69 | corrected, said clean, of 69 | no answer |
|---|---|---:|---:|---:|---:|
| ISTA IQ3_S | none | 63 | 48 | 15 | 0 |
| ISTA IQ3_S | low | 58 | 30 | 28 | 53 |
| UD-IQ3_XXS | none | 64 | 47 | 17 | 0 |
| UD-IQ3_XXS | low | 57 | 33 | 24 | 61 |
| UD-Q4_K_XL | none | 70 | 49 | 21 | 0 |
| UD-Q4_K_XL | low | 54 | 32 | 22 | 63 |

Compared question by question with an exact sign test, not corrected for the number of comparisons:

- **Between the files nothing is proven.** Each pair of files was compared at both efforts on all questions, on the
  vulnerable functions and on the corrected ones: the smallest p of the eighteen is 0.24 (ISTA IQ3_S against
  UD-Q4_K_XL at low effort, corrected functions: 12 only the first has right, 6 only the second). With 138 questions a
  small difference would not show.
- **Without thinking each file finds more bugs:** 48 against 30, 47 against 33, 49 against 32 (p at most 0.0013).
  Most of the gap is missing answers. On the vulnerable functions where low effort did answer, the counts are 36
  against 30 (of 48), 35 against 33 (of 43) and 34 against 32 (of 45).
- **Without thinking it also names a line in most corrected functions:** in 54, 52 and 48 of the 69. Fewer than half
  of those lines are within one of where the old bug was.
- **With low effort, when it answers, it raises fewer false alarms.** ISTA IQ3_S answered on 37 corrected functions
  and named a line in 9; without thinking it named one in 26 of the same 37. UD-IQ3_XXS: 10 and 23 of 34. UD-Q4_K_XL:
  8 and 19 of 30.
- **Low effort gives no answer in 38 to 46 % of the questions,** every time because it reached 8192 tokens. Counted as
  wrong, they undo the gain.
- **Time:** about 5 s per question without thinking and about a minute with low effort (means of 56 to 65 s, while
  the charger gave 70 to 100 W).

At the default effort, high, the first ten questions gave six without an answer on ISTA IQ3_S. It was not run further.

## Not tried

- Asking without thinking first, then checking only the reported lines with thinking. The numbers suggest it, nothing
  here measures it.
- A limit on the thinking that forces an answer before the token limit.
- More than one answer per question, a larger token limit, other languages than C and C++.
