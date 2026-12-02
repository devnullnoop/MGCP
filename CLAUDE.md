# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**MGCP** (Memory Graph Core Primitives) is a Python MCP server providing persistent, graph-based memory for LLM interactions. The system stores lessons learned during LLM sessions in a graph structure, allowing semantic querying without loading full context histories.

**Status**: Alpha/Research project. Package version 3.0.0 (`pyproject.toml`, `mgcp.__version__`); the deployed hook payload is counted separately in `src/mgcp/hook_templates/VERSION`, which now holds a plain counter and reads **28**. It is not a release number. Its only job is to differ from the marker in `~/.mgcp/hooks/.mgcp-hook-version` so `mgcp-init` re-copies the hooks, and it changes when a hook changes rather than when the package does. It used to be written as `2.17`, which read as a release a major version behind 3.0.0 and caused exactly that confusion. **Increment it in the same commit as any hook change.** `install_global_hooks` re-copies only when the counter differs from the installed marker, so a hook edit that leaves the counter alone does not deploy, and `mgcp-init` reports success while the old hook keeps running. Feature names like v2.11 and v2.16 stay in the documents as historical labels for when something shipped, and v2.2 through v3.0 is released under CHANGELOG `[3.0.0]`. Phases 1-7 complete plus v3 multi-session (Qdrant server mode, compare-and-swap writes, shared embedding daemon). Server mode is the default as of 2026-10-06: `mgcp-init` installs and starts a local Qdrant server, writes `qdrant_url`, and rebuilds the index from SQLite. Embedded takes an EXCLUSIVE lock on its storage directory, one client per path, so the old embedded default failed as soon as a second session or the dashboard wanted the store. Shipping that fix as the opt-in `--multi-session` left the default broken, which is what the lesson `degrade-per-store-not-per-server` had already said: an escape hatch nobody turns on does not stop the lock killing access. `mgcp-init --embedded` opts out, and a failed setup falls back to embedded with the reason printed rather than failing the install. MGCP still needs no container and nothing is fetched by hand. Actively dogfooding. Phase 8's plan of moving lessons out of `query_lessons` into compiled skill prompts was dropped, because it made retrieval less reliable. Skill compilation itself ships (v2.3): it emits a SKILL.md file and never writes to the knowledge store.

## Documentation Preferences

When creating diagrams, charts, tables, or other visuals, use HTML documents with visualization libraries:
- **Diagrams/Flowcharts**: mermaid.js
- **Charts/Graphs**: chart.js
- **Tables**: HTML tables with CSS styling

Avoid ASCII art diagrams in documentation. HTML visuals are easier to digest for a wider audience.

## Technology Stack

- Python 3.11, 3.12 or 3.13, with a virtual environment (`.venv/`). The ceiling is a property of the hardware, not of MGCP: sentence-transformers needs PyTorch, and PyTorch stopped shipping macOS x86_64 wheels after 2.2.2, whose newest interpreter tag is `cp312`. So an Intel Mac caps at 3.12 permanently while every other platform reaches 3.13. `requires-python` cannot vary by architecture, so the cap sits at the highest tested version and `mgcp/__init__.py` applies the Intel Mac ceiling separately. `mgcp-init --doctor` prints which interpreter is in use and this machine's ceiling.
- FastMCP for MCP server framework
- NetworkX for graph operations
- Qdrant for vector storage (lessons + catalogue + workflows)
- sentence-transformers for local embeddings (`BAAI/bge-base-en-v1.5`, 768 dimensions)
- Pydantic for data validation
- SQLite + JSON for persistence
- FastAPI for web dashboard

## Development Commands

```bash
# Run the MCP server
python -m mgcp.server

# Run the web UI server
python -m mgcp.web_server

# Run the shared embedding daemon (optional; the first client starts one if absent)
mgcp-embed
mgcp-embed --status   # is this machine sharing a model, or loading one per process?

# Multi-session: install and run a local Qdrant server (no container, nothing to fetch)
mgcp-qdrant setup     # download + verify + start + write qdrant_url to config.json
mgcp-qdrant status    # installed version, pid, answering, and which mode is live
mgcp-qdrant teardown  # stop it and return to embedded single-session

# Run tests
pytest

# Run a single test
pytest tests/test_basic.py::test_name

# Run linter
ruff check src/
```

## Data Management Commands

```bash
# Backup MGCP data
mgcp-backup                          # Create backup in current directory
mgcp-backup -o backup.tar.gz         # Specify output file
mgcp-backup --list                   # Preview what would be backed up
mgcp-backup --restore backup.tar.gz  # Restore from backup

# Export/Import lessons
mgcp-export lessons -o lessons.json  # Export lessons to JSON
mgcp-export projects -o proj.json    # Export project contexts
mgcp-import lessons.json             # Import lessons (skips duplicates)
mgcp-import data.json --merge overwrite  # Overwrite duplicates
mgcp-import data.json --dry-run      # Preview import without changes

# Find lessons that compete for the same retrieval
mgcp-duplicates                      # Ranked by trigger overlap (0.4 floor)
mgcp-duplicates -t 0.6 -n 10         # Stricter floor, fewer pairs

# Bootstrap lessons and workflows
mgcp-bootstrap                       # Seed all (core + dev)
mgcp-bootstrap --update-triggers     # Update trigger fields on existing lessons

# Rebuild the Qdrant index from SQLite (lessons.db is the source of truth)
mgcp-migrate                         # Migrate data to Qdrant
mgcp-migrate --dry-run               # Preview what would be migrated
mgcp-migrate --force                 # Overwrite existing Qdrant data
```

## Architecture

The system flows from Claude/LLM through MCP Protocol to the MGCP Server, which contains Query Handler, Lesson Manager, and Graph Walker components. These connect to dual storage backends: Graph Store (NetworkX) and Vector Store (Qdrant).

### Core Components

All source files are in `src/mgcp/`:

- `server.py` - MCP server with 55 tools
- `models.py` - Pydantic models (Lesson, ProjectContext, ProjectCatalogue, SecurityNote, Convention, etc.)
- `graph.py` - NetworkX graph operations with typed relationships and Louvain community detection
- `embedding.py` - Centralized BGE embedding model (`BAAI/bge-base-en-v1.5`); daemon-first with an in-process fallback
- `embedding_daemon.py` - Shared embedding daemon (`mgcp-embed`): BGE loaded once per machine, served over a unix socket
- `qdrant_server.py` - Installs and supervises a local Qdrant server (`mgcp-qdrant`): platform-matched official binary, sha256-verified, loopback only, telemetry off
- `config.py` - Machine-local settings in `~/.mgcp/config.json`; holds `qdrant_url`, which is how multi-session reaches an MCP server whose environment the LLM client controls
- `qdrant_vector_store.py` - Qdrant integration for lesson, workflow, and community summary search
- `qdrant_catalogue_store.py` - Qdrant integration for project catalogue search
- `persistence.py` - SQLite/JSON storage for lessons, project contexts, and community summaries
- `telemetry.py` - Usage tracking and analytics
- `web_server.py` - FastAPI API + the instrument panel (10 analytics endpoints, one served app)
- `launcher.py` - Unified CLI launcher
- `bootstrap.py` - Initial lesson seeding
- `migration.py` - Rebuilds the Qdrant index from SQLite
- `init_project.py` - Multi-client MCP configuration (8 LLM clients supported). `--doctor` also reports leftover `mgcp.server` processes: reconnecting a client starts a new server without stopping the old one, so they accumulate one per reconnect, and a leftover holds a writable handle on `lessons.db` plus around 330 MB. On embedded Qdrant it holds the directory lock too, which is the 2026-10-01 failure where every tool broke. The process filter requires the command's executable to be a python interpreter, because matching the module name alone counted shell wrappers whose command line merely mentions it and reported 4 servers for 2.
- `data_ops.py` - Export, import, and duplicate detection
- `rem_cycle.py` - REM (Recalibrate Everything in Memory) cycle engine
- `rem_config.py` - REM scheduling strategies (linear, fibonacci, logarithmic)
- `backup.py` - Backup and restore functionality
- `bootstrap_loader.py` - Load bootstrap lessons, workflows, and relationships from YAML files
- `logging_config.py` - Centralized logging with rotation (10MB max, 5 backups)
- `reminder_state.py` - Self-directed reminder system for LLM workflow continuity
- `enforcement.py` - Enforcement rule schema, evaluator, and default rules (v2.4)
- `intent_config.py` - Intent routing config schema and DEFAULT_INTENTS (v2.2)
- `skill_compiler.py` - Compiles intent + workflow + lessons into SKILL.md (v2.3)

### Data Model

**Every agent-facing write is envelope-guarded.** `reject_tool_call_envelope` (`models.py`) runs on all six: `add_lesson`, `update_lesson`, `save_project_context`, `save_workflow`, `save_community_summary` and `write_soliloquy`. It refuses text that is a serialised tool-call envelope rather than prose. That corruption had already reached 7 of 24 stored project contexts before the guard existed, and which `get_project_context` still has to tolerate on read so those projects can resume.

**A file, not an environment variable, selects the shared store.**
`get_qdrant_url()` reads `MGCP_QDRANT_URL` first, then `qdrant_url` from
`~/.mgcp/config.json`. The file is what makes the feature usable. The LLM client starts the MCP
server, so `export` in a shell never reaches it, and sharing a store means several such
programs. `mgcp-qdrant setup` writes that key after it installs and starts the server. A session
that finds its configured server stopped will start it, and `MGCP_QDRANT_AUTOSTART=0` prevents
that. A failed start falls through to the per-store error described below instead of raising. A
config file that exists but does not parse raises an error. Quietly using the built-in index
while the operator believes they are on the server means two sessions writing to two stores with
nothing to show it. The server keeps its data in `~/.mgcp/qdrant-server`, which is not the
built-in directory.

**A locked search index does not stop unrelated tools.** `_ensure_initialized` opens SQLite,
the graph, and telemetry. `_ensure_vector_stores` opens Qdrant the first time one of the eleven
tools that need it asks, and raises `VectorStoreUnavailableError` naming the process holding the
lock and the `mgcp-qdrant setup` remedy. The two used to share one `try` block, so a lock held by
another process failed every tool. That included `read_soliloquy` and `get_project_context`,
which need no search at all, so a session that started while a previous session's server was
still running could neither load its memory nor save it. Writes now continue instead of failing,
because `add_lesson` or `refine_lesson` is the only exit from the apology gate, and
`_ensure_vector_stores` adds
whatever was written while the index was locked. `delete_lesson` and `remove_catalogue_item`
still refuse, because a search entry that outlives its deleted record returns a result for
something that no longer exists.

**Injected text carries a relative age, not a date.** `relative_age` and `age_phrase` in
`models.py` turn a timestamp into "now", "5h", "3d", "7mo" or "2y". Four surfaces use them:
each result from `query_lessons` shows the age of its current wording from `last_refined`, the
project header shows how long since the project was last touched, each active todo shows how
long it has been pending, and the journal header shows the interval beside its absolute stamp.
The reader is poor at date arithmetic, so the arithmetic happens before the text reaches it. The
cost is about 29 tokens on a 2,200-token `query_lessons` response. A separate measurement
([locomo-retrieval-eval.md](docs/locomo-retrieval-eval.md)) found that putting a date in the
*embedded* text does not help retrieval, so this is injected text only and the index is
unchanged.

**Lessons** have hierarchical relationships (parent/child) and typed cross-links. Key fields:
- `trigger`: When the lesson applies (keywords/patterns)
- `action`: What to do (imperative)
- `tags`: Categorization for retrieval

**Project Contexts** persist across sessions with:
- Todos with status tracking
- Active files being worked on
- Recent decisions
- Notes about current state

**Project Catalogues** store project-specific knowledge:
- Architecture notes and gotchas
- Security notes with severity/status
- Conventions (naming, style, structure)
- File couplings (files that change together)
- Decisions with rationale
- Error patterns with solutions

### MCP Tools (55 total)

**Lesson Discovery & Retrieval (5):**
- `query_lessons` - Semantic search for relevant lessons
- `get_lesson` - Get full lesson details by ID
- `spider_lessons` - Traverse related lessons from a starting point
- `list_categories` - Browse top-level lesson categories
- `get_lessons_by_category` - Get lessons under a category

**Lesson Management (4):**
- `add_lesson` - Create a new lesson
- `refine_lesson` - Improve an existing lesson. `new_trigger` replaces the trigger, which is the field retrieval matches on, so a lesson nobody can find can be corrected rather than only added to. `new_tags` replaces the tag list, where omitting it keeps the tags and an empty list removes them all. Both old values are kept in the version history. The call rewrites SQLite, the search index, and the in-memory graph node, which until now kept the pre-refinement copy for the rest of the session.
- `link_lessons` - Create typed relationships between lessons. The edge itself is written by `data_ops.link_pair`, which the dashboard's Apply button calls too. Both surfaces act on the same `link_suggestions` finding, and an edge written only to SQLite is invisible to the community bridge, so a second copy is a copy that forgets the graph
- `delete_lesson` - Remove a lesson from all stores (SQLite, Qdrant, NetworkX)

**Project Context (5):**
- `get_project_context` - Load saved context for a project
- `save_project_context` - Persist context for next session
- `add_project_todo` - Add a todo item
- `update_project_todo` - Update todo status
- `list_projects` - List all tracked projects

**Project Catalogue (4):**
- `search_catalogue` - Semantic search across catalogue items
- `add_catalogue_item` - Add any catalogue item (arch, security, library, convention, coupling, decision, error, or custom type)
- `remove_catalogue_item` - Remove a catalogue item
- `get_catalogue_item` - Get full item details

**Workflows (12):**
- `list_workflows` - List all available workflows
- `query_workflows` - Semantic match task to workflows
- `get_workflow` - Get workflow with all steps and linked lessons
- `get_workflow_step` - Get step details with expanded lessons
- `create_workflow` - Create a new workflow
- `update_workflow` - Update workflow metadata/triggers
- `add_workflow_step` - Add a step at a position. A step already there, and every later step, moves down by one. Two steps used to share one order number. `checklist` and `outputs` accept a list, because the comma-separated string split an item that contains a comma
- `update_workflow_step` - Edit a step's name, description, guidance, checklist or outputs, or move it with `order`. A move renumbers every step from 1, because `get_next_step` looks for the order one higher and a gap ends the workflow early
- `remove_workflow_step` - Remove a step and close the gap. Refused while the step is the active workflow's current step, because the hook replays that step every turn
- `delete_workflow` - Delete a workflow from SQLite and the search index. Refused while the workflow is active, and while the index is unavailable, for the reason `delete_lesson` gives
- `link_lesson_to_workflow_step` - Link lesson to workflow step
- `unlink_lesson_from_workflow_step` - Remove that link. The lesson stays in the store, and a link to a lesson deleted since can be removed the same way

**Community Detection (3):**
- `detect_communities` - Auto-detect topic clusters using Louvain algorithm
- `save_community_summary` - Persist LLM-generated summary for a community
- `search_communities` - Semantic search across community summaries

**REM opens the vector store only when it needs one.** Six of the seven operations need no vectors. `rem_run` hands the engine a factory rather than an open store, and only `_link_suggestions` awaits it. Opening one up front took the Qdrant lock on every cycle, including the cycles `rem-required-before-commit` forces when nothing is due, so a session that never searched anything held the lock for the rest of its life and blocked the dashboard and any second session. A failed open leaves the other six operations running. `_duplicate_detection` needed one until 2026-10-09 for a similarity gate that could not find a real duplicate anyway.

**Duplicate detection ranks trigger overlap, not semantic similarity.** `find_duplicates` reports the pairs whose TRIGGERS share the most words, because two lessons that fire on the same words are always returned together and one is redundant by construction. That question has an exact answer and "do these mean the same thing" does not. Two copies of the attribution rule sat in the store for nine months: they scored 0.739 against the old 0.85 similarity gate, and lowering the gate would not have helped, because the pair ranked 110th of 581 candidates by similarity behind 109 mostly complementary pairs. By trigger overlap it ranked 6th of 1,537. `DEFAULT_TRIGGER_OVERLAP` is 0.4, where 26 of those 1,537 pairs survive, and a pair must share at least two words because two one-word triggers sharing their word reach an overlap of 1.0 for no reason. `similarity` is still reported when a vector store is passed, as context for the reader, and it is never the decision. `_link_suggestions` skips a candidate whose trigger collides, because linking a duplicate pair papers over it, which is what that operation did on its first run.

**A cycle keeps what it found, not only how many things it found.** `rem_findings` is keyed by project and operation, and a run REPLACES its own rows, because the same unused lesson found in four cycles is one problem and not four. Only `{"finding_count": N}` used to survive a run: a cycle found 105 unused lessons, printed the recommended fix for each, and discarded every one. The next run found the same 105 and discarded them again, and nothing between runs could show the list. `/api/rem/findings` and the REM view read the table, and `rem_report` names the worst three per operation.

**The report is capped per operation, worst first.** Every finding used to print in full, so one run was over 600 lines in a single tool response and got skimmed. `FINDINGS_SHOWN_PER_OPERATION` is 5 and the rest say how many are held. The cap is per operation and not overall, so one noisy operation cannot crowd the others out. The total is always stated in full, because capping what is PRINTED must not understate what was found.

**`staleness_scan` counts missed retrieval opportunities, not days.** A lesson search has never matched is a defect on the day it is written, so the test is how many queries ran since it was created and chose something else. `MIN_QUERY_OPPORTUNITIES` is 20, measured against 1,192 queries over 212 sessions, a mean of 5.6 and a median of 3 per session, so 20 is about four to six sessions of use. The old test was "created more than 30 days ago", which hid 30 of 44 never-matched lessons behind a calendar that says nothing about whether anything tried to find them. The count comes from `telemetry.db`, read the way `_gate_audit_review` reads `gate_audit.jsonl`, and an unreadable one falls back to `FALLBACK_AGE_DAYS` rather than treating "cannot measure" as "zero opportunities". It reads `usage_count` and not telemetry, because that counter means "search MATCHED this" and excludes a lesson the community bridge appended, which is the thing a rewritten trigger would fix. Unreachable lessons rank before merely stale ones, and within each group the worst comes first.

The scan's second half, "heavily used but stale", is governed by `STALE_MIN_USAGE` 100, `STALE_MIN_DAYS` 180 and `MAX_STALE_FINDINGS` 10. At 10 uses it fired on 93 of 322 lessons, which is every lesson the bootstrap seeded and not a list anybody reads. Days separated almost none of them, because the whole corpus was younger than 275 days and 83 of the 93 were over 240 days old as well. Uses is the number that separates them: 7 lessons are over 400, then there is a cliff to 110. The cap bounds the list whatever the corpus grows into, the same way `MAX_LINK_FINDINGS` does, because a threshold calibrated today is a threshold that rots. A test pins all three numbers, because a test written against the constants proves the mechanism and never the calibration.

**`link_suggestions` exists because an unlinked lesson is unreachable by both paths.** Search can miss it on wording, and the community bridge cannot reach it at all, since Louvain puts an isolated node in no community. On a live corpus 38 of the 44 never-matched lessons carried no edges, which is why they sat at exactly zero rather than merely low. It proposes the nearest lessons by embedding above `LINK_MIN_SCORE`, which is the bridge's own floor so one number governs both, and the finding carries `proposed_links` ready for `link_lessons`. A lesson with a parent, a child or any typed relationship is not an orphan.

**The operation dispatch is a table, not an if/elif chain.** Python reads each `elif` as an `If` nested in the previous one's `else`, so a flat seven-way dispatch measured as nesting depth 7 and the eighth operation would have been refused by this project's own complexity gate. A test asserts every name in `DEFAULT_SCHEDULES` dispatches, because a scheduled name with no handler used to write a `rem_state` row and report health.

**REM Cycle (3):** Three tools over seven operations. All three take an optional `project_path` (empty = `CLAUDE_PROJECT_DIR`, else cwd) and report an error rather than a guess when that project has no saved context.
- `rem_run` - Run consolidation operations (staleness, duplicates, communities, links)
- `rem_report` - Per-operation last run, next due and the worst three stored findings for this project. A run that predates stored findings shows only its count, labelled as such
- `rem_status` - Show schedule state and what's due for this project

**The REM cadence is per project; the corpus is global.** A cycle triggered from
any project maintains the whole shared knowledge store, but *when* it is due
follows that project's own session count. Both halves of that have to be per
project, and for a long time only one was: `server.py` fed the scheduler
`max(session_count)` across every project (fixed in v2.5), while `rem_state`
stayed keyed `operation TEXT PRIMARY KEY`, which is one row for the entire machine. Since
`is_due()` opens by refusing anything `<= last_run_session`, this repo's own
session 98 was written into the single shared row and every younger project
inherited it; a second project at session 36 could not become due until it reached 100.
`rem_state` is now keyed `PRIMARY KEY (project_id, operation)`, and
`get_rem_state`/`update_rem_state` take a required `project_id` with no default.
A caller that forgets it is the bug the key exists to prevent.

Opening a store written before this change rebuilds the table automatically and
idempotently (`LessonStore._run_migrations`). The pre-existing global rows are
attributed to the project with the highest `session_count`, which is
whose clock the old `max()` scheduler was reading, and logged at WARNING. Every
other project starts with no row, which is the truth: REM has never been
scheduled on its own clock there, so everything is immediately due.

**The published due date is derived from `is_due`, not computed alongside it.**
`next_due_session(schedule, last_run_session)` returns the first session at which
`is_due` fires, by asking it. It used to do its own arithmetic, the next multiple
of the interval, which is a different rule from "sessions elapsed since the last
run": `staleness_scan` (linear, 5) last run at 98 was published as due at 100 and
did not actually fire until 103. That number is not cosmetic; the SessionStart
detector reads `rem_state.next_due_session` out of the table and warns "REM
Operations Overdue" when `session_count` reaches it, so early dates produced
warnings for operations that were not due. Rows written by the old arithmetic,
and rows left behind by operations that no longer exist, which the detector would
otherwise report overdue by name, are repaired on every store open
(`persistence.repair_rem_state`).

**Workflow State (1):**
- `update_workflow_state` - Update active workflow, current step, and completion status. Workflow and step IDs are checked against the stored workflow first, because the hook replays `current_step` every turn as "EXECUTE step '<id>' now": an ID no workflow contains repeats an instruction `get_workflow_step` can only answer "not found" to, for as long as the state says so. The write is the only place that can be caught. A call whose every argument is empty or false now reports that it changed nothing, rather than answering "updated" after writing nothing.

**Reminder Control (2):**
- `schedule_reminder` - Schedule self-directed reminders for workflow continuity
- `reset_reminder_state` - Reset reminder state to defaults

**Soliloquy (2):**
- `write_soliloquy` - Write a reflective message to your future self (at session close/compression)
- `read_soliloquy` - Read your most recent message(s) to yourself (at session start)

The journal is **stored globally** as one continuous inner voice rather than one
per codebase, and **read project-aware**. `read_soliloquy` returns this
project's most recent entry, and only when this project has none does it fall
back to the newest entry from anywhere, labelled with where it came from. Both
tools resolve the project from `project_path`, else `CLAUDE_PROJECT_DIR`, else
cwd. Entries written before tagging existed carry no project tag and read as
"from an untagged earlier session".

**Intent Config (6):**
- `list_intents` - List all configured intents (name, description, action, tag/keyword counts)
- `get_intent` - Get full definition of one intent by name
- `add_intent` - Add a new intent to the routing config (closes the REM growth loop)
- `update_intent` - Update an existing intent's description/action/tags/linked_workflow/keyword_patterns
- `remove_intent` - Delete an intent from the routing config
- `compile_intent_to_skill` - Compile an intent (+ linked workflow + lessons) into a SKILL.md file at `~/.claude/skills/` or `<project>/.claude/skills/`. Walks intent → workflow → ordered steps → lessons-per-step. Skill is a downstream artifact; the intent stays the source of truth.

**Gate Adjudication (1):** The second exit from both knowledge gates (v2.11).
- `adjudicate_apology_gate` - Contest or confirm a gate fire on the record: flagged sentence + verdict + reasoning (>=20 chars) appended to `~/.mgcp/gate_audit.jsonl`; verdict `not_apology` opens the gate for the current turn, `apology` keeps it shut until `add_lesson` or `refine_lesson`. One call also opens the correction gate, because a false arming must cost one call and not a turn. The row names which gate the verdict answers, read from the armed correction, because one hardcoded `apology` made the correction gate's own drop criterion uncomputable. The tool keeps its name: the deployed hook matches on it, so a rename removes the exit from every install running an older payload

**Enforcement Rules (7):** Data-driven PreToolUse gates stored in `~/.mgcp/enforcement_rules.json`. Edits take effect on the next tool call.
- `list_enforcement_rules` - List all rules with enabled/disabled status and trigger
- `get_enforcement_rule` - Full JSON definition of one rule
- `add_enforcement_rule` - Add a rule: `trigger` dict, `preconditions` list, `bypass_scope`, `deny_reason`
- `update_enforcement_rule` - Change fields on an existing rule
- `remove_enforcement_rule` - Delete a rule by name
- `toggle_enforcement_rule` - Enable/disable without deleting
- `sync_enforcement_rules` - Add shipped rules this install does not have, by name. Add only: a rule already present keeps every field and its position, because a populated rules file is a customised one. Nothing else delivered a rule added after your install, since the defaults seed on first install only. Rules that arrive this way are disabled and in audit mode.

## Web UI

`python -m mgcp.web_server` serves an instrument panel at `/`. One document, eight views, routed
client-side on the hash. It replaced eight separate pages in v2.13; those pages answered "what is
stored" and covered none of enforcement, REM, the gate audit or the journal.

| View | Question it answers |
|------|---------------------|
| Signal | Is the memory working? Match quality over time, and the matched-vs-bridged split |
| Retrieval | Which queries failed to surface anything good. The miss log, with an adjustable threshold |
| Effectiveness | Which lessons earn their place: matched count against mean score when matched |
| Enforcement | What the gates did: denials, capture rate, per-rule fires, every contested fire, and every correction the user typed |
| Graph | Lessons, categories, workflows and steps, and which lessons carry no edges |
| REM | What maintenance is due, what the last cycle found, and net source lines per month |
| Journal | The soliloquy record. No other view shows it |
| Curate | Edit and delete lessons, edit their links, compile intents to skills |

Backed by ten read-only analytics endpoints in `web_server.py` (`/api/signal`,
`/api/retrieval/*`, `/api/effectiveness`, `/api/gate-audit`, `/api/enforcement/rules`,
`/api/rem/state`, `/api/rem/findings`, `/api/soliloquies`, `/api/code-size`). The views follow three rules, and all three change what you
see: a slot logged with score `0.0` was **appended by the community bridge, not matched**,
and averaging the two together is what made a good lesson read as 2% relevant; status is shown
as a glyph plus a word, never hue alone, because `good` and `critical` measure a CVD ΔE of 4.1;
and **match quality is reported twice**, once per query and once per distinct question, because
the hooks issue some of the queries they are being measured by. Only match quality has that twin:
the query, slot and miss counts are raw event counts with no deduplicated partner, so read them
next to `concentration.distinct_queries` rather than alone.

`/api/signal` returns a `concentration` block beside `retrieval`, and the Signal view leads with
the deduplicated figure while keeping the raw one as its sub-label. The git gate mandates
`query_lessons('git commit')` before any commit, so on 2026-10-02 that one string was 521 of
1,161 recorded queries in the operator's own store and one lesson won 517 of them at a nearly
constant score. Those two figures grow with use; the share was about 45%. Read as a raw count it
looks like nine months of varied recall, and it is one reflex. **The published median match was
0.691 and the honest figure is 0.608**, so the reflex was inflating it by about 8 points. Neither
number is suppressed, because the repeated query is asked that often and matters each time. The gap between them is the share of the
evidence the system generated for itself, and no single number shows it.

Buildless: Tailwind-free CSS, d3 from a CDN, no npm and no build step. Assets live in
`src/mgcp/static/app/`.

**The panel says when its server is older than the page it serves.** `_asset_digest()`
hashes every file under `static/app` and `_STARTUP_ASSET_DIGEST` holds that value from import,
which is process start. `/api/health` returns `assets_stale` by comparing the two, and `app.js`
turns a true into a banner naming the restart command. `StaticFiles` reads the assets from disk
on every request while the Python is read once, so a dashboard left running for days serves
today's JavaScript against its own week-old API. On 2026-10-09 a process started eight days
earlier served a `views.js` that reads `concentration.most_repeated`, which `/api/signal` began
returning the day after that process started, and the panel reported it as "Signal could not
load". The symptom names a field and reads as a defect in the view. The digest compares CONTENT
and not mtime, so a `git checkout` that restores a file does not ask for a restart that changes
nothing, and the banner lives outside `#view` because the failure it explains arrives as a view
error that replaces `#view`.

**A finding row performs its own recommendation, or admits it cannot.** Each lesson a
finding names links to `#/curate?lesson=<id>`, and the route carries parameters
(`currentRoute` splits the hash on `?`). Links are edited as `target:type` pairs on
`PUT /api/lessons/{id}`, so saving one cannot silently downgrade another from `prerequisite`
to `related`, and omitting the field leaves a lesson's links alone.

Three kinds of finding need three different answers, which is why one Apply button would be
wrong. A `link_suggestions` finding is one edge and nothing else, so Apply does it in place
through `POST /api/lessons/{id}/links`. That route exists beside the PUT because the PUT
replaces the whole link list, which is right for an editor and wrong for one proposal: a stale
list in the browser would drop the rest. Relationships are not part of the embedded text, so
the route needs no vector store and works while Qdrant is locked. A `duplicate_detection`
finding DELETES a lesson, and two lessons can share every trigger word while stating two
different rules, so Apply opens `#/curate?lesson=<keep>&absorb=<drop>`: the trigger arrives
carrying both sets of words, the other lesson's action is on screen to fold in, and the delete
is a separate click. The lesson kept is the more used one, named in the button. A
`staleness_scan` finding needs words a person writes, so it offers Edit and nothing else.

**Dismiss is the other way a finding leaves.** `DELETE /api/rem/findings/{id}` removes one
row. Three of the options a finding offers are decisions to leave things alone, "Keep both",
"Leave it isolated" and "Acknowledged", and until now recording one was impossible: the only
thing that ever removed a row was the next cycle finding the same thing again, so a board of
184 findings could not go down. `LessonStore.delete_lesson` also clears every finding that
names the deleted lesson, so a merge done with the MCP tools clears the board too, not only a
merge done in the dashboard.

**There is no push channel. Views fetch on load.** A `/ws/events` WebSocket route, a
`ConnectionManager`, and a task that polled telemetry every 500 ms existed until this
cleanup, and no client ever connected to any of them: the panel does not open a socket, and
neither did the eight pages it replaced. The README listed the endpoint and
`architecture.html` advertised live updates, both of which claim test C06 accepted because
it checks that a documented endpoint resolves to a route rather than that anything uses it.
`TelemetryLogger.subscribe`/`unsubscribe` went with it. Do not re-add a socket without a
consumer in the same change.

## Claude Code Integration

Add to Claude Code MCP config (`~/.claude.json`):

```json
{
  "mcpServers": {
    "mgcp": {
      "command": "python",
      "args": ["-m", "mgcp.server"]
    }
  }
}
```

Data is stored in `~/.mgcp/` by default.

## Claude Code Hooks

MGCP v2.2 makes the routing prompt **data, not code**. The intent classification system has 8 intent categories (`git_operation`, `catalogue_dependency`, `catalogue_security`, `catalogue_decision`, `catalogue_arch_note`, `catalogue_convention`, `task_start`, `session_end`) defined in `~/.mgcp/intent_config.json`. Both Claude Code hooks and the REM intent_calibration operation read from this file. Adding or modifying an intent no longer requires editing hook code or shipping a release. You edit the JSON (or call `add_intent` / `update_intent` MCP tools, or let REM propose the change) and the next session picks it up automatically.

| Hook | Event | Type | Purpose |
|------|-------|------|---------|
| `session-init.py` | SessionStart | advisory | Injects the bootstrap checklist (`read_soliloquy` / `get_project_context` / `query_lessons`) and workflow execution discipline. Detects three things and reports them: stale `.py` hook references in settings.json, knowledge maintenance, and a high apology-gate contest rate counted from `gate_audit.jsonl`. `_read_rem_state` makes ONE read for the maintenance block, because overdue operations and stored findings answer the same question. It names the open findings with the worst one per operation, and the calls that act on each kind, because nothing applies a finding and the block fires whether or not a cycle is due. It used to fire only on an overdue schedule, so a corpus with 105 open findings and a current schedule said nothing. |
| `user-prompt-dispatcher.py` | UserPromptSubmit | advisory | Puts a clock on the first line of every turn (`<time>⌚ 21:09 Fri 2 Oct · 6m since your last message · 48m into this session</time>`), built before anything else and unable to fail the rest of the block. Then applies hard keyword gates loaded from `intent_config.json` (git and session_end fire from one loop), re-injects the terse routing block, and delivers scheduled reminders. Resets per-turn state: clears `turn_tools_called` and any prior adjudication, records `turn_session_id`, and parses `MGCP_BYPASS[:scope]` into `turn_bypass_scopes`. **It also arms the correction gate** (payload 26): 22 markers run over the user's prompt, and a hit writes `turn_correction` plus one `arm` row to the audit log. The marker list is unchanged in payload 27, including the one that produced the first live false positive. |
| `pre-tool-dispatcher.py` | PreToolUse | **enforcing** | The only hook that can refuse a tool call. Three mechanisms: a generic evaluator over `~/.mgcp/enforcement_rules.json`, a built-in apology gate whose trigger is assistant text rather than a tool argument, and a built-in correction gate whose trigger is state armed from the user's prompt. While the gate is armed only `add_lesson`, `adjudicate_apology_gate` and the three discovery tools are permitted. Gating discovery would gate the exits themselves. Fails open on any parse error. Bash commands are tokenised per line with `shlex(punctuation_chars=True)`, git's global flags are skipped so `git -C /path commit` is still a commit. An untokenisable line falls back to a raw boundary scan that **fails closed for git only**. Scoped bypass: `MGCP_BYPASS:<scope>` disables one scope, bare `MGCP_BYPASS` disables all. Every apology-gate refusal and compliance records the matched pattern and the flagged sentence (v2.15); until then only a contested fire carried the sentence, so the agent chose the evidence for every record that had any. **Whether an apology was already paid for is read from the transcript, not from `turn_tools_called` (v2.16).** An `add_lesson` call later in the transcript than the apology answers it, and nothing else does. The two earlier designs both failed, in opposite directions. Reading `turn_tools_called` produced a false deny: a message sent mid-turn fires UserPromptSubmit, which clears that list, while the transcript still showed the apology, so one already answered re-armed the gate. Bounding the walk by `turn_started_at` fixed that and opened a silent bypass: both values live in the shared, agent-writable `workflow_state.json`, so another concurrent session's turn, a forged number or a clock correction stopped the walk at once, the gate saw no text, and the call was allowed with no row in `gate_audit.jsonl`. It also left the mirror case, where an *unanswered* apology before the mid-turn message escaped. The transcript is not shared between sessions and the gated agent cannot write it, so one pass over it settles both questions. See `docs/mgcp-interception-flow.html` for the decision diagram. |
| `post-tool-dispatcher.py` | PostToolUse | advisory | Appends every tool name to `turn_tools_called`, which PreToolUse preconditions read. Edit/Write triggers a knowledge-capture checkpoint; Bash output is scanned for error patterns with a cooldown, over the whole serialised `tool_response` so stderr is included. |
| `mgcp-precompact.py` | PreCompact | advisory | Critical reminder to save context (and write_soliloquy) before context compression |

The dispatcher falls back to a minimal hard-coded intent set if the JSON file is missing or corrupt, so a fresh install never crashes. The PreToolUse hook allows the tool call on any parse error, because enforcement is a net rather than a tripwire. The MCP tools deliberately do **not** match that: a *missing* `enforcement_rules.json` yields the built-in defaults (a fresh install has no other truth), but a file that exists and does not parse now raises, and the calling tool reports the parse error. Falling back to defaults there was worse than useless. The tool would load defaults, apply the caller's edit and save, silently overwriting whatever the user had written in the file the hook is still enforcing from. Three single-purpose regex hooks (`git-reminder.py`, `catalogue-reminder.py`, `task-start-reminder.py`) preceded these five and are superseded by them. They live in git history; the archive directory was deleted, along with the test that asserted its existence and nothing else.

**The correction gate arms from the user's prompt, because authorship is what makes a gate unbypassable (payload 26).** The apology gate reads the assistant's own prose, so the assistant can concede an error in wording the pattern list does not match, and no knowledge write happens. The operator caught that twice. A non-fire writes no audit row, so the log could not show the bypass even once. [docs/apology-gate-what-worked.md](docs/apology-gate-what-worked.md) records five attempts to widen detection over assistant prose and four of them failed, including a semantic tier, an NLI tier, and a quote stripper that silently disabled the canonical trigger. The surviving diagnosis is that no matcher over text the gated agent writes can hold, however good the matcher is. So the trigger moved to text the agent cannot author. `UserPromptSubmit` runs 22 correction markers over the user's prompt and writes `turn_correction`, and `PreToolUse` refuses tool calls until the turn pays for it. `refine_lesson` now pays beside `add_lesson` in both gates, because a correction about a rule that exists is an edit and not new knowledge; `gate-comply-exit-forces-add-over-refine` records the near-duplicate the old exit forced. Satisfaction is read from the transcript and never from `turn_tools_called`, which is the v2.16 lesson: that list is shared and agent-writable. **Two things bound this.** `"correction_gate": false` in `~/.mgcp/config.json` switches the arming source off, and the switch is read in the arming hook and nowhere else, because no armed state means no denial, so a second copy could only disagree with itself. A corrupt config leaves the gate on. **The gate was cut back to its one insight (payload 28).** An escalation ladder, a missed-variant log and a dashboard contest rate were removed, about 130 source lines and 350 test lines. The ladder read lesson triggers out of SQLite from inside the hook, missed about two in five real repeats by its own measurement, and scored the correction that motivated it as a first offence. The missed-variant log had written nothing in its whole life, because its file was never created. Deciding that a repeat needs an enforcement rule is a judgement the agent can make after writing the lesson. What remains is the arming, the denial and the two exits, which is the only part that held: the operator named surface as the problem across three sessions, and `reduction-over-addition` v2 carries the measurement. [docs/scope-correction-armed-gate.md](docs/scope-correction-armed-gate.md) holds the pre-registered bar, the measured arming rate of 3.6% over 1,362 real prompts, and the conditions for dropping the whole feature.

**The first live fire was a false positive, and it cost a session its memory (payload 27).** `\bi (?:told|asked) you\b` matched "If i asked you to rewrite all of MGCP". The marker reads a complaint in the indicative mood and has no guard for a conditional. The gate then refused `read_soliloquy`, `get_project_context` and `query_lessons`, which is the checklist `session-init.py` had just ordered, so the session could not load its own memory. Those three reads and `get_lesson` are now in `CORRECTION_PERMITTED`, because reading the store is never an evasion of a knowledge write, and because a repeat demands `refine_lesson` that must not be written blind. The apology gate keeps the narrower set: it arms on assistant prose, which cannot precede the bootstrap. The marker itself is NOT changed, since one observation is not a calibration. **The adjudication row named the wrong gate, which made the drop criterion uncomputable.** `server.py` wrote `"gate": "apology"` on every adjudication, and one call opens both gates, so every contested correction fire was filed as an apology contest while the bar is the contest rate over `arm` rows. The row now names the gate from the armed correction and carries `correction_marker`, and `/api/gate-audit` returns a `contest` block holding the rate, the 0.30 bar and whether 20 armings have accumulated. Neither fix touches detection, so arm rows stay comparable across the change.

**Advisory vs. enforcing.** The first four hooks inject text into `<system-reminder>` tags that the LLM may skim or ignore. `pre-tool-dispatcher.py` is different: it returns `permissionDecision: "deny"` with a `reason` string and the Claude Code harness refuses to run the tool. This addresses the repeated failure mode where `query-before-git-operations` was violated (v1→v4) despite correct hook fires. See `docs/mgcp-interception-flow.html` for the full interception map and remaining enforcement gaps.

**Growth loop:** REM intent_calibration runs community detection on the lesson graph and surfaces findings when (a) a community has unmapped tags or (b) a community spans multiple intents with no clear dominant share below 60%. That second check catches misfit clusters that the v2.1 hand-coded `tag_to_intent` map silenced via defensive over-mapping. Findings include structured `proposed_patch` metadata so the LLM (or a future automated writeback path) can call `add_intent`/`update_intent` directly. Lesson community → REM finding → intent_config update → next session's hook injection picks up the new intent. No code commit required.

**Compiling an intent into a skill (v2.3):** An intent + its linked workflow + the workflow's per-step lessons can be compiled into an Anthropic-format SKILL.md file at `~/.claude/skills/{intent_name}/SKILL.md` (user scope) or `<project>/.claude/skills/{intent_name}/SKILL.md` (project scope). The compiler walks intent → workflow → ordered steps → lessons-per-step and inlines all four layers into a single self-contained document. Compiled skills give intents two new firing channels, slash commands such as `/git_operation` and Claude's own discovery by description, on top of MGCP's hook-level keyword gates and LLM intent classification.

**Critical anti-Phase-8 invariant:** compiling a skill is only additive. It does NOT remove the source intent from `intent_config.json`, it does NOT remove backing lessons from the active query pool, and it does NOT change any MGCP behavior. The intent stays the source of truth, and the skill is a copy you can rebuild at any time. Phase 8 did the opposite. It hid compiled lessons from `query_lessons`, and that made retrieval less reliable. Compilation is reachable from the instrument panel's Curate view, which posts to `/api/intent-config/intents/{name}/compile`, which calls the same function as the MCP tool.

**Enforcement-as-data (v2.4):** The PreToolUse hook is a generic evaluator. Rules live in `~/.mgcp/enforcement_rules.json` with this shape:

```jsonc
{
  "version": 1,
  "rules": [
    {
      "name": "git-requires-query-lessons",
      "enabled": true,
      "trigger": {"tool_name": "Bash",
                  "command_match": {"type": "git_subcommand",
                                    "subcommands": ["commit", "push"]}},
      "preconditions": [
        {"type": "tool_called_this_turn",
         "tool_name": "mcp__mgcp__query_lessons"}
      ],
      "bypass_scope": "git",
      "deny_reason": "git commit/push requires query_lessons first"
    }
  ]
}
```

**A banned pattern is ratcheted, not forbidden outright.** `_new_banned_patterns` compares the count of each pattern against the base ref, so only an increase is a violation. Every hit in the whole file used to be reported, which meant an `except: pass` predating the gate refused any commit touching its file: two of them in an atexit handler blocked a change to a table definition 800 lines away. The comparison counts per pattern instead of matching line numbers, because any edit above a hit moves its line. A gate that refuses work the author did not do is a gate that gets bypassed, and the first bypass is permanent.

Trigger `command_match.type` ∈ {`git_subcommand`, `regex`, `contains`}. `Trigger.tool_names` lets one rule cover several tools, and a hook that predates the field sees `tool_name` `""`, which matches nothing, so such a rule is inert rather than universal on an older install. Precondition `type` ∈ {`tool_called_this_turn`, `tool_not_called_this_turn`, `staged_files_coupling`, `tool_input_glob`, `staged_files_forbid`, `staged_content_forbid`, `diff_budget`, `staged_python_complexity`, `commit_message_requires`, `transcript_tool_called`}.

**The last four are the structured coding gates (payload 18, reshaped in 22).** See [docs/structured-coding-gates.md](docs/structured-coding-gates.md) for the design, the six things a pre-build review changed about it, and the history replay that calibrated the limits. Three points carry the most weight. `EnforcementRule.mode` is `audit` or `enforce`, and an audit rule writes a `would_deny` row and allows the call; a NEW rule ships in audit mode AND disabled, because `mode` is a key an older deployed hook ignores rather than rejecting, which is the state after a pull and before `mgcp-init`.

**`commit-complexity-ratchet` is promoted and ships enabled and enforcing.** Its audit rows held three findings and no false ones: `_rebuild_index_if_empty` at cyclomatic 12, and two broad excepts that discarded the error. All three are fixed, so the gate holds a line the code already meets. It then refused the commit that promoted it, because `_ensure_vector_stores` went from 100 lines to 103 while already over the 80 line limit, and the fix was to split that function rather than raise the limit.

**The size gate measures NET lines at the COMMIT, and the shape it replaced is the lesson.** `commit-diff-budget` reads `git diff --cached --numstat` and refuses more than 300 net added-minus-removed source lines, or more than 12 files. The retired `edit-diff-budget` fired on Edit, Write and MultiEdit, summed the session's own calls, and counted additions only. Both halves were wrong. Counting additions refuses the refactor that removes 800 lines and adds 320, which is the work the budget exists to encourage. Summing a session latches: once past the budget every later edit is over it for the rest of the session, deletions included, so the only exit is `MGCP_BYPASS:size` and the gate dies the first time it is used. The audit log holds that state 14 times with one frozen number, 2,228 against a budget of 300, across two days. A commit is one decision with real exits and cannot strand a session. `enforcement.RETIRED_RULES` and the hook's own copy of that tuple drop the old rule by name, and `DROPPED_FIELDS` strips `max_added_lines` on load, because `save_config` writes every schema field so every saved precondition carries the key and `extra="forbid"` would stop the file parsing. `/api/code-size` reports the same measurement per commit for the dashboard, with the exclude list read from the rule rather than written twice. `enforcement.merge_missing_defaults` is the only thing that delivers a shipped rule to an install that already has a rules file, it adds by name and only by name, and it enables an audit rule only once the deployed hook payload matches the package, because a disabled rule writes no rows and would never be promoted. **A deliberately large function is declared rather than split.** `# mgcp: allow-size <reason>` on the def line, a decorator, or the line directly above exempts that function from all four function limits. Some work is honestly one long sequence: a build script, an installer, an argparse dispatcher. Three functions in `init_project.py` carry it, all depth 4 and flat. Without it, adding a ninth supported client to that dispatch takes cyclomatic complexity from 59 to 60 and the ratchet refuses the commit, which is a refusal with nothing wrong behind it. A marker with no reason exempts nothing, and `--report` names every exempt function with its reason, so the list is a decision rather than a drift. The deeply nested functions in `server.py` are not exempt: depth 10 in 94 lines is not one ordered sequence. Note also that **over limit is not refused**. The ratchet holds an existing function at its current size, so the 100 or so over-limit functions block nothing and are not a backlog.

The metric code in `hook_templates/quality_metrics.py` is imported inside its handler and never at module level: at module level an ImportError is raised before `main`'s handler exists, the hook exits 1 with empty output, and the harness reads that as allow, so one missing file would take all ten rules dark. The staged-file coupling type takes `couplings: [{"when_staged": [glob,...], "require_one_of": [glob,...]}]`. If any staged file matches `when_staged`, at least one must match `require_one_of` or the tool call is denied. Use it to enforce doc-coupling, test-coupling, or changelog discipline on commits. **The last two keep things out of a public history (v2.17).** `staged_files_forbid` takes `deny_globs` and denies when a staged path matches one, asking for nothing in return, unlike `staged_files_coupling`. `staged_content_forbid` takes `patterns`, a list of regular expressions, and is the only type that reads content rather than paths. That is what a private name or an absolute home directory needs, because both arrive inside a sentence rather than as a filename. Both read only what the commit ADDS: `git diff --cached --name-only` lists deletions and the added-lines filter exists for the same reason, so neither rule can refuse the commit that cleans the offending thing up. That bug was found while committing the removal of 1.7 MB of research output, where 11 deleted paths still read as staged. An unreadable diff or an invalid pattern is skipped. Put the patterns in `~/.mgcp/enforcement_rules.json` and not in the repository, so a list of private names is never itself published; `no-private-identifiers` and `no-research-row-output` are the two rules that use them, and claim test C35 checks the home-path half without needing the list. The `tool_input_glob` type takes `field` (which `tool_input` key to read) and `deny_globs`, and denies when any glob matches that field. Use it to gate Edit/Write against sensitive paths (settings.json, secrets) or to gate URL targets on web fetches. It fails open on a missing field or a non-string value.

**Committed prose has a style, and a rule that checks one part of it.** Everything written
into this repository follows ASD-STE100 and the Google developer documentation style guide: one
idea per sentence, 20 words or fewer, active voice, present tense, and every technical term
defined where it first appears. This covers commit messages, README, CHANGELOG, documents under
`docs/`, code comments, and docstrings. The lesson `human-prose-no-ai-tells` carries the full
rule and surfaces on `query_lessons("git commit")`, which the git gate already forces. The
seeded rule `commit-message-prose-style` refuses any commit whose message contains an em dash.
That check is one character on purpose, because a wider pattern would refuse legitimate commits.
Bypass with `MGCP_BYPASS:prose` when a message quotes an em dash to describe the rule itself.

Per-turn state flows through `workflow_state.json`: UserPromptSubmit resets `turn_tools_called=[]`, re-arms `turn_correction`, and parses `MGCP_BYPASS[:scope]` tokens into `turn_bypass_scopes`. PostToolUse appends every tool name to `turn_tools_called`. PreToolUse reads all three. Schema + defaults live in `src/mgcp/enforcement.py`; **the evaluator lives in the hook and only in the hook**. The hook must be stdlib-only with no `mgcp` import, and a second copy in the package had no production caller. `server.py` imports the models and `load_config`/`save_config`, never the evaluator. That copy, and the ~300 lines of tests that were its only consumer, were deleted; the evaluator's contract is tested where the code runs, in `tests/test_pre_tool_dispatcher.py`. `tests/test_enforcement.py` covers the schema and its round-trip.

## Implementation Roadmap

1. ~~Phase 1: Basic lesson storage and retrieval via MCP~~ Complete
2. ~~Phase 2: Semantic search with embeddings~~ Complete
3. ~~Phase 3: Graph traversal and hierarchical structure~~ Complete
4. ~~Phase 4: Refinement, versioning, and learning loops~~ Complete
5. ~~Phase 5: Quality of Life~~ Complete - Multi-client support, export/import, backup/restore, proactive hooks
6. ~~Phase 6: Proactive Intelligence~~ Complete - Intent-based LLM self-routing, REM intent calibration, workflow state management
7. ~~Phase 7: Feedback Loops~~ Complete - REM cycle engine (staleness scan, duplicate detection, community detection, knowledge extraction), versioned context history, lesson version snapshots, scheduled reminders
8. Phase 8, skill compilation. **The plan was dropped and the feature shipped.** The abandoned strategy was replacing stored knowledge with compiled skill prompts: graduated lessons were hidden from `query_lessons`, which degraded reliability. Hook-based injection outperforms skill files, so lessons stay in the active query pool. The compiler itself is live as v2.3 `compile_intent_to_skill`. It emits a SKILL.md file and never touches the knowledge store. REM owns knowledge maintenance; skill compilation owns file emission.
