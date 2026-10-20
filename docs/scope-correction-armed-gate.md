# Scope: arming the knowledge gate from the user's prompt

**Pre-registration. Written 2026-10-16, before the detector.** The bar below
predates every number. This file records the result whichever way it goes.

## The defect this addresses

The apology gate reads the assistant's own prose. The assistant chooses that
prose. So the assistant can concede an error in wording the pattern list does
not match, and no knowledge write happens. The operator caught this twice, on
two machines. One quoted instance: "the honest account of what went wrong".

A non-fire writes no audit row. So the log cannot show the bypass even once.
Five attempts to widen detection over assistant prose are recorded in
[apology-gate-what-worked.md](apology-gate-what-worked.md). Four failed. The
one that shipped is the original pattern list plus three small additions.

## Why a better matcher cannot fix it

Every previous attempt read text the gated agent writes. A matcher over that
text is a matcher the agent can route around. The unbypassable property comes
from authorship, not from the matcher.

The semantic route is already falsified here, twice, under pre-registration.
Similarity put a negative at 0.750 above five true positives. NLI entailment
reached no separation across 20 configurations. The surviving diagnosis is
that the gate needs a speech act, and off-the-shelf models carry topic and
lexeme instead.

## The change

Arm the gate from the user's prompt. The user does not evade the gate, so
recall over that text is a tractable problem. The assistant cannot edit that
text, so the bypass closes by construction.

Four parts:

1. UserPromptSubmit matches correction markers against the user's prompt. A
   hit writes `turn_correction` to `workflow_state.json` and one `arm` row to
   `gate_audit.jsonl`, carrying the marker and the matched sentence.
2. The exit widens to `refine_lesson` beside `add_lesson`. A correction about
   a rule that exists is a refinement, not new knowledge.
3. The escalation ladder. On arming, the hook ranks the correction against
   stored lesson triggers by word overlap, using stdlib `sqlite3`. A match
   means a lesson existed and failed. The exit then requires `refine_lesson`
   on that lesson and `add_enforcement_rule`. Prose has already been tried.
4. Missed variants are logged, not learned. When assistant prose arms the old
   gate and no marker matched the user's prompt, the prompt appends to
   `correction_candidates.jsonl`. Promotion stays a human or tool decision.

## What is deliberately not built

- No semantic or NLI detector. Measured and rejected on 2026-07-29.
- No quote stripper and no first-person subject check. Built once, and it
  silently disabled the canonical trigger. The contest exit absorbs quoted
  apologies in one call.
- No embedding tier. `daemon_status()` on the operator's machine reports
  `mode: in-process, reason: no daemon answering`. A tier that is dark by
  default repeats the opt-in multi-session mistake.
- No audit mode. The operator declined it. New rules the ladder demands ship
  enabled, and the `Precondition.type` Literal bounds them to types the
  deployed hook already handles.

## Falsification condition

The 2026-07-29 bar was full separation with a gap of 0.05 or more. That bar
suited a classifier that would REPLACE the pattern tier on assistant prose. A
keyword matcher over natural language cannot separate perfectly, and claiming
it would be an overreach. This arming source is additive, and its false
positives have a one-call exit. So the bar is a usable error rate.

Measured on a random sample of distinct real user turns, drawn with a fixed
seed, labelled before the marker list is written, and split into a calibration
half and a held-back half that stays unseen until the markers are frozen:

| Test | Bar | Drop if |
|---|---|---|
| Recall on labelled corrections | 0.80 or more | Below 0.80 |
| Precision on armings | 0.70 or more | Below 0.70 |
| Armings on plain new-task turns | 0 | Any |

Live bar, after the trial period:

| Test | Bar | Drop if |
|---|---|---|
| Contest rate over 20 or more `arm` rows | Below 0.30 | 0.30 or more |
| Operator judgement on the surface | Not annoying | Operator says drop |

The operator set the last condition. It is first class, not a tiebreak.

## Threat to validity, stated up front

One agent labels the sample and writes the markers. That is contamination, and
the earlier corpora avoided it by authoring blind. No blind author is available
in this session. Two mitigations: the labels are written to disk before any
marker exists, and the held-back half is scored once, after the markers are
frozen. Neither mitigation removes the risk. A reader should weight the live
contest rate above the sample numbers.

The sample holds real user prompts, so it stays out of this repository. Only
totals are published. The regression corpus committed with the code is
authored, in the style of `tests/benchmark_data/apology_sentences.yaml`.

## Result, 2026-10-16

**The planned real-turn labelling did not happen.** The harness PII classifier
refused a bulk print of real user prompts. That refusal is correct, and no
attempt was made to route around it. Two substitutes were used instead.

First, an authored corpus at
`tests/benchmark_data/correction_prompts.yaml`, 22 positives and 26 negatives,
written before the marker list. Both earlier corpora here are authored too.

| Test | Bar | Measured |
|---|---|---|
| Recall | 0.80 or more | 1.000 |
| Precision | 0.70 or more | 1.000 |
| Armings on plain new-task turns | 0 | 0 |

**Read those two numbers as close to worthless.** One agent wrote the corpus
and then wrote the markers against it. The threat-to-validity section above
predicted exactly this, and the live contest rate remains the honest test.

Second, an aggregate-only measurement over real transcripts. The script
emitted counts and never any user text, so it cleared the same classifier.
Population: 1,362 distinct real user prompts across 1,194 transcripts.

| Marker set | Would arm | Rate |
|---|---|---|
| First draft, 23 markers | 83 | 6.1% |
| Shipped, 22 markers | 49 | 3.6% |

Three markers changed after seeing those aggregate counts, which is post hoc
and is declared here for that reason. `\bstop\.` drew 20 hits and was
redundant, since its positive also matches "making it worse", so it was
dropped. `\brevert\b` and `\b(?:second|third) time\b` were ambiguous between
a correction and a task, so each narrowed to a longer phrase rather than
gaining a condition. Recall on the authored set did not change.

A rate of 3.6% is about one arming every 28 turns. 12 of the 22 markers draw
no hits at all on the real corpus, so they are untested rather than proven.

## First live fire, 2026-10-20

The gate was deployed as payload 26 and armed once. That arming was a false
positive, and it exposed two defects that had nothing to do with the markers.

The marker `\bi (?:told|asked) you\b` matched this prompt:

> If i asked you to rewrite all of MGCP and make it better, how small could
> you get it while still delivering something exceptional?

The marker is written for a complaint in the indicative mood, such as "I told
you not to touch that". It has no guard for a conditional. The word "if" turns
the sentence into a question about future work. The agent contested the fire and
the verdict stands.

**The marker list is not changed.** One observation is not a calibration. A
narrowing applied on one example is how the quote stripper in
[apology-gate-what-worked.md](apology-gate-what-worked.md) silently disabled the
canonical trigger. The `arm` rows stay the only source for that decision.

**Two defects are fixed in payload 27.**

The first was in the audit record. `server.py` wrote `"gate": "apology"` on
every adjudication, whichever gate fired. One adjudication call opens both
gates, so the single value was never enough. The live bar above is the contest
rate over `arm` rows, and that rate was not computable from the log it reads. A
run of twenty arms and twenty contests would have published twenty arms and a
clean record. The row now names the gate the verdict answers, and it carries
`correction_marker` so each contest joins its arm row. The gate name comes from
the armed correction in `workflow_state.json`, which is the only evidence the
server has. A correction that armed and was then satisfied, followed by a
contested apology fire in the same turn, still reads as `correction`.

The second was the cost of a false arm. The gate refused `read_soliloquy`,
`get_project_context` and `query_lessons`, which is the checklist
`session-init.py` orders at the start of every session. A correction arms on the
first user prompt, so the session could not load its own memory. Those three
reads and `get_lesson` are now permitted while a correction is armed. Reading
the store is never an evasion of a knowledge write. `get_lesson` is included
because a repeat demands `refine_lesson`, and a refinement written without
reading the lesson is worse than none. The apology gate keeps the narrower set,
because it arms on assistant prose, which cannot precede the bootstrap.

**The one contest already on the record stays mislabelled.** It was written by
the old code, so `gate_audit.jsonl` holds the 2026-10-20 contest as an
`apology` row. The log is append-only and it is not rewritten. The published
contest rate therefore reads 0 of 1 armings until the next correction fire is
contested. It under-counts by one, and it cannot affect any decision, because
the rate stays undecidable below 20 armings.

**Neither fix touches detection.** The markers, the repeat floor and the arming
rate are unchanged, so `arm` rows written before payload 27 stay comparable with
rows written after it. What changed is the price of a fire: a false arm now
costs one adjudication call instead of a session's memory. That is what makes
waiting for twenty rows affordable.

## Cut back, 2026-10-20

The operator named surface as the problem across three sessions. Measured: the
gate cost 555 net source lines in the session that built it and 130 in the
session that fixed it, 685 in all, with about 640 lines of tests. Its live
record at that point was one arming, which was false, four denials from that
one arming, zero true positives and zero lessons captured.

Three parts were removed, about 130 source lines and 350 test lines:

| Removed | Size | Why |
|---|---|---|
| The escalation ladder (`trigger_words`, `trigger_coverage`, `repeat_of`) | 47 lines | It read lesson triggers out of SQLite from inside a hook. By the measurement published above it missed about two in five real repeats, and it scored the correction that motivated it as a first offence. Deciding that a repeat needs an enforcement rule is a judgement the agent can make after writing the lesson. |
| The missed-variant log (`_log_variant_candidate`) | 26 lines | `correction_candidates.jsonl` was never created, so it recorded nothing in its whole life. Nothing read it either. |
| The dashboard contest rate | about 60 lines | The audit log answers the drop criterion with one `jq` command. A rate nobody asked for does not need an endpoint, a tile and a callout. |

What remains is the arming, the denial, the two write exits, the contest exit
and the four permitted memory reads. That is the part the evidence supports:
the arming source is text the agent cannot author, which is the one finding
that survived five attempts at this problem.

The markers and the kill switch are unchanged, so the arming rate and every
`arm` row written so far stay comparable. The pre-registered live bar below
still applies and is still read from the log.

## Verification

- 41 new tests in `tests/test_correction_gate.py`, and the full suite at
  1,416 passed with 1 skipped and 1 xfailed. `ruff` clean.
- Both hooks were driven as real subprocesses against a temporary data
  directory, which confirmed seven behaviours: a plain task does not arm, a
  correction arms and names the lesson it repeats, the denial asks for both
  calls, all five exits stay reachable, a refinement alone does not pay a
  repeat, a refinement with a rule does, and the config switch holds.
- The exit-reachability test is parameterised over all five permitted tools.
  This gate's history includes a workflow that spent 183,000 tokens and
  produced nothing, because it could not reach the tool that reports results.
- `commit-complexity-ratchet` refused the first attempt. One new function sat
  at cyclomatic 11, `main` grew while already over two limits, and two broad
  excepts lacked the sanctioned marker. All three were reshaped rather than
  bypassed. `main` is now one line shorter than before this change.

**Cost: 457 net lines across the two hooks**, in 220 and 258 added. The
`commit-diff-budget` rule is in audit mode and will record a `would_deny` row
against its 300 line budget. That number belongs in the drop decision. The
soliloquy of 2026-10-11 is blunt about this project adding surface faster than
it removes it, and this change adds surface.

## Kill switch

`MGCP_CORRECTION_GATE=0` disables the arming source and leaves every other
gate untouched. Removal is one constant and one call site. The operator asked
for a feature that can be dropped, so dropping it must not be a revert of a
tangled hook.
