#!/usr/bin/env python3
"""UserPromptSubmit dispatcher for MGCP.

Responsibilities:
1. Read keyword gates and the terse routing block from intent_config.json.
2. Fire hard-stop gates for high-consequence intents (git, session_end).
3. Re-inject the terse routing block on every message so it survives
   context compaction.
4. Surface scheduled reminders (counter/timer-based).
5. Inject active workflow state.
6. Reset per-turn enforcement state (``turn_tools_called=[]`` consumed by
   the PreToolUse evaluator) and parse the ``MGCP_BYPASS[:scope]`` opt-out
   tokens into ``turn_bypass_scopes``.

The intent gates and routing prompt are loaded from
``~/.mgcp/intent_config.json`` (override with ``MGCP_DATA_DIR``). Editing
that JSON — by hand or via REM intent_calibration writeback — changes the
hook's behavior on the next user message; no code change required.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

STATE_FILE = Path(
    os.environ.get(
        "MGCP_STATE_FILE",
        str(Path.home() / ".mgcp" / "workflow_state.json"),
    )
)


# ---------------------------------------------------------------------------
# Correction arming
# ---------------------------------------------------------------------------
#
# The apology gate reads the assistant's own prose, so the assistant chooses
# the text the gate reads. It can concede an error in wording the pattern list
# does not match, and nothing is captured. That bypass was observed twice.
#
# This source reads the USER's prompt instead. The assistant cannot author
# that text, so the bypass closes by construction. The user does not evade the
# gate either, which is why recall over this text is a tractable problem at
# all. See docs/scope-correction-armed-gate.md for the pre-registered bar.
#
# The markers are a FLAT phrase list on purpose. Five attempts to be clever
# about assistant prose are recorded in docs/apology-gate-what-worked.md, and
# one of them silently disabled the canonical trigger by adding a quote
# stripper. Every guard added to a matcher is a new place for it to be wrong,
# and matcher bugs are silent. Where a phrase is ambiguous it is dropped or
# narrowed, never wrapped in a condition.
CORRECTION_GATE_ENV = "MGCP_CORRECTION_GATE"

# Deliberately excluded after measurement, each for a named reason:
#   r"\bwhy did you\b"     also matches "why did you choose X over Y", a
#                          question about prior work. "why did you delete
#                          that" still arms through the you+verb marker.
#   r"\bwrong\b"           also matches "find what's wrong with the rebuild",
#                          a new task. Only "that's wrong" is kept.
#   r"\bstop\."            20 hits on the real corpus and redundant: its
#                          positive also matches "making it worse".
#   r"\bagain\b"           also matches "run it again". Only "again?" is kept.
# "revert" and "second time" were narrowed rather than dropped, because each
# was the only marker covering its positive.
CORRECTION_MARKERS = [
    r"\byou (?:just )?(?:broke|forgot|missed|ignored|skipped|deleted?|removed?|lost)\b",
    r"\byou did ?n[o']?t\b",
    r"\byou (?:were|was) supposed to\b",
    r"\byou keep\b",
    r"\bi (?:told|asked) you\b",
    r"\bdid ?n[o']?t i (?:say|tell|ask)\b",
    r"\bcaught you\b",
    r"\bthat'?s not what\b",
    r"\bnot what i (?:asked|said|wanted)\b",
    r"\bthat'?s wrong\b",
    r"\bthis is (?:wrong|incorrect)\b",
    r"\bnope\b",
    r"\bagain\?",
    r"\bsame mistake\b",
    r"\b(?:second|third) time you\b",
    r"\bhow many times\b",
    r"\brevert (?:that|it|this)\b",
    r"\bput it back\b",
    r"\bmaking it worse\b",
    r"\bwtf\b",
    r"\bffs\b",
    r"\bdammit\b",
]

# Copied from data_ops.trigger_words rather than imported: this hook is
# stdlib-only and must not import mgcp. tests/test_correction_gate.py asserts
# the two tokenizers agree on a fixture set, because a second copy is a copy
# that drifts.
_TRIGGER_NOISE = frozenset({
    "a", "an", "the", "to", "of", "in", "on", "for", "and", "or", "is", "are",
    "be", "it", "this", "that", "with", "when", "your", "you", "not", "do",
    "if", "as", "at", "by", "any", "use", "new", "all", "before", "after",
})
MIN_SHARED_TRIGGER_WORDS = 2

# The least share of a lesson's trigger words the correction must cover before
# the correction counts as a REPEAT of that lesson. 0.4 is the floor
# data_ops.DEFAULT_TRIGGER_OVERLAP uses, so one number governs both.
#
# The MEASURE differs and the difference is deliberate. find_duplicates scores
# intersection over union, which is right for two triggers of similar length.
# A correction is a sentence and a trigger is a few words, so a union
# denominator would put every real repeat near zero. This asks how much of the
# TRIGGER the correction covers, which is the question that matters here.
REPEAT_COVERAGE_FLOOR = 0.4


def _reset_turn_gates(state: dict, prompt: str, session_id: str) -> None:
    """Reset both gate records that live for exactly one turn.

    The adjudication verdict and the armed correction have the same lifetime,
    so they are cleared in one place. Arming is recorded with its marker and
    its sentence, because a gate that can refuse work must record what it saw,
    and the earlier gate's own precision could not be computed from its log.

    Nothing here may fail the prompt hook. A dead UserPromptSubmit costs the
    clock, the routing block and every reminder.
    """
    # v2.11: an adjudication only ever opens the gate for ITS turn.
    state.pop("turn_apology_adjudication", None)
    try:
        pending = arm_correction(state, prompt, session_id)
        if not pending:
            return
        _audit_event({
            "event": "arm",
            "gate": "correction",
            "session_id": session_id,
            "pattern": pending["marker"],
            "flagged_sentence": pending["sentence"],
            "repeat_of": pending["repeat_of"],
            "coverage": pending["coverage"],
        })
    except Exception:  # noqa: BLE001  # mgcp: allow-broad-except arming must never fail the prompt hook
        pass


def _audit_event(event: dict) -> None:
    """Append one row to the gate audit log. Fails silently.

    The audit log is the highest-value part of this gate's history: it turned
    "something feels wrong" into a diagnosis in about ninety seconds on the
    day it shipped. Losing a row must never change what the hook does.
    """
    try:
        import datetime as _dt

        event["ts"] = _dt.datetime.now(_dt.UTC).isoformat()
        audit_path = Path(
            os.environ.get("MGCP_DATA_DIR", str(Path.home() / ".mgcp"))
        ) / "gate_audit.jsonl"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        with open(audit_path, "a") as f:
            f.write(json.dumps(event) + "\n")
    except Exception:  # noqa: BLE001  # mgcp: allow-broad-except the audit must never fail the hook it records
        pass


def correction_gate_enabled() -> bool:
    """False when the operator has switched this arming source off.

    Two ways to switch it off, and the FILE is the one that matters.
    ``MGCP_CORRECTION_GATE=0`` serves tests. The operator's switch is
    ``"correction_gate": false`` in ``~/.mgcp/config.json``, because the LLM
    client starts this hook and an ``export`` in a shell never reaches it.
    That is the same reason ``qdrant_url`` lives in a file.

    The switch is read HERE and nowhere else. No armed state means no denial,
    so the enforcing hook needs no copy of this check, and a switch with one
    reader cannot disagree with itself.

    An unreadable config leaves the gate ON. A corrupt file must not silently
    disable capture; enforcement here is a net, and the net stays up.
    """
    if os.environ.get(CORRECTION_GATE_ENV, "") == "0":
        return False
    base = os.environ.get("MGCP_DATA_DIR", str(Path.home() / ".mgcp"))
    try:
        with open(Path(base) / "config.json") as fh:
            return json.load(fh).get("correction_gate", True) is not False
    except Exception:  # noqa: BLE001 - a missing or corrupt config leaves it on
        return True


def correction_match(prompt: str) -> tuple:
    """First matching marker and the sentence it matched, or ("", "").

    The sentence is recorded so a later reader can grade the fire without the
    transcript. The old gate logged 39 denials carrying no evidence, which made
    its own precision uncomputable from its own log.
    """
    for pattern in CORRECTION_MARKERS:
        try:
            match = re.search(pattern, prompt, re.IGNORECASE)
        except re.error:
            continue
        if not match:
            continue
        starts = [prompt.rfind(ch, 0, match.start()) for ch in ".!?\n"]
        start = max(starts) + 1 if max(starts) >= 0 else 0
        ends = [i for i in (prompt.find(ch, match.end()) for ch in ".!?\n")
                if i != -1]
        end = min(ends) + 1 if ends else len(prompt)
        return pattern, prompt[start:end].strip()[:300]
    return "", ""


def trigger_words(trigger: str) -> set:
    """The words a trigger can match on, minus noise and short tokens."""
    return {
        word for word in re.findall(r"[a-z0-9]+", (trigger or "").lower())
        if len(word) > 2 and word not in _TRIGGER_NOISE
    }


def trigger_coverage(correction: str, trigger: str) -> tuple:
    """(share of the trigger's words the correction uses, shared count)."""
    words_trigger = trigger_words(trigger)
    if not words_trigger:
        return 0.0, 0
    shared = words_trigger & trigger_words(correction)
    return len(shared) / len(words_trigger), len(shared)


def repeat_of(correction: str) -> tuple:
    """The stored lesson this correction repeats, as (lesson_id, coverage).

    A match means a lesson already said this and the behaviour happened anyway,
    so prose has been tried and failed. The gate then asks for a refinement
    AND an enforcement rule instead of another note.

    Read-only, short timeout, and every failure returns no match. This runs on
    the user's prompt, so it must never block the turn or raise.
    """
    base = os.environ.get("MGCP_DATA_DIR", str(Path.home() / ".mgcp"))
    db_path = Path(base) / "lessons.db"
    try:
        import sqlite3

        conn = sqlite3.connect(
            f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
        try:
            rows = conn.execute("SELECT id, trigger FROM lessons").fetchall()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - a missing or locked store is not an error here
        return "", 0.0
    best_id, best_share = "", 0.0
    for lesson_id, trigger in rows:
        share, shared = trigger_coverage(correction, trigger or "")
        if shared < MIN_SHARED_TRIGGER_WORDS or share < REPEAT_COVERAGE_FLOOR:
            continue
        if share > best_share:
            best_id, best_share = str(lesson_id), share
    return best_id, best_share


def arm_correction(state: dict, prompt: str, session_id: str) -> dict:
    """Record a correction in this turn's state, or clear any stale one.

    Cleared and re-armed every turn, exactly like the adjudication record. A
    debt that persisted across turns would need its satisfaction measured from
    the arming prompt rather than the latest one, and a sticky gate is the
    trap docs/apology-gate-what-worked.md warns about twice.
    """
    state.pop("turn_correction", None)
    if not correction_gate_enabled():
        return {}
    marker, sentence = correction_match(prompt)
    if not marker:
        return {}
    lesson_id, coverage = repeat_of(sentence)
    pending = {
        "marker": marker,
        "sentence": sentence,
        "session_id": session_id,
        "repeat_of": lesson_id,
        "coverage": round(coverage, 3),
    }
    state["turn_correction"] = pending
    return pending


def _load_intent_config():
    """Load keyword gates and dispatcher routing block from intent_config.json.

    Returns ``(gates, routing_block)``. Falls back to a minimal hard-coded
    set if the config is missing or unreadable so the dispatcher always has
    *some* gate enforcement.
    """
    base = os.environ.get("MGCP_DATA_DIR", str(Path.home() / ".mgcp"))
    config_path = Path(base) / "intent_config.json"
    if config_path.exists():
        try:
            with open(config_path) as f:
                data = json.load(f)
            rendered = data.get("rendered", {})
            gates = rendered.get("keyword_gates", [])
            routing = rendered.get("dispatcher_routing", "")
            if routing:
                return gates, routing
        except (json.JSONDecodeError, OSError):
            pass

    fallback_gates = [
        {
            "intent": "git_operation",
            "patterns": [
                r"\bcommit\b", r"\bpush\b", r"\bgit\b",
                r"\bpr\b", r"\bpull request\b", r"\bmerge\b",
                r"\bship\b", r"\bdeploy\b",
            ],
            "message": (
                "You are bound by project-specific git rules.\n"
                'STOP. Call mcp__mgcp__query_lessons("git commit") NOW. READ every result.\n'
                "Do NOT execute any git command until you have read the lesson results."
            ),
        },
        {
            "intent": "session_end",
            "patterns": [
                r"\bbye bye\b", r"\bgoodbye\b", r"\bsigning off\b",
                r"\btalk later\b", r"\bsee ya\b", r"\bgotta go\b",
                r"\bshutting down\b", r"\bwrapping up\b",
            ],
            "message": (
                "SESSION-END SIGNAL DETECTED.\n"
                "STOP. Before any farewell:\n"
                "1. Call mcp__mgcp__save_project_context with notes/active_files/decision.\n"
                "2. Call mcp__mgcp__write_soliloquy with a reflection.\n"
                "3. THEN respond with the goodbye."
            ),
        },
    ]
    fallback_routing = (
        "<intent-routing>\n"
        "Classify this message into intents before acting:\n"
        "- git_operation → save_project_context, query_lessons('git commit'), then act\n"
        "- catalogue_* → add_catalogue_item with matching item_type\n"
        "- task_start → query_workflows, activate or query_lessons\n"
        "- session_end → save_project_context, write_soliloquy, THEN farewell\n"
        "- none → proceed normally\n"
        "</intent-routing>"
    )
    return fallback_gates, fallback_routing


def _short_delta(seconds: float) -> str:
    """Elapsed time in as few characters as read clearly, with minutes.

    `relative_age` in the package calls anything under an hour "now". That is
    right for the age of a note and wrong here, because the gap between two
    messages is most useful at minute resolution: six minutes and three hours
    mean different things about what the reader can assume. The two agree from
    one hour upward, and tests/test_user_prompt_clock.py checks that they do.
    """
    if seconds < 0:
        return "just now"
    if seconds < 60:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def _clock_line(state: dict, session_id: str, now: float | None = None) -> str:
    """The current time, the gap since the last message, and the session length.

    A model reads a transcript with no sense of elapsed time. Without this, a
    reply written three hours later reads exactly like one written in ten
    seconds, and "we just did X" stops being true without anything saying so.

    Never raises. A clock that can fail is worse than no clock, because the
    whole injected block travels with it.
    """
    now = now if now is not None else time.time()
    local = time.strftime("%H:%M %a %-d %b", time.localtime(now))
    parts = [f"⌚ {local}"]

    previous = state.get("turn_started_at")
    same_session = state.get("turn_session_id") == session_id
    if isinstance(previous, (int, float)) and same_session:
        parts.append(f"{_short_delta(now - previous)} since your last message")
    else:
        parts.append("first message of this session")

    started = state.get("session_started_at")
    if isinstance(started, (int, float)) and same_session and now - started >= 60:
        parts.append(f"{_short_delta(now - started)} into this session")

    return "<time>" + " · ".join(parts) + "</time>"


def _load_state() -> dict:
    """Load workflow/reminder state from file."""
    defaults = {
        "current_call_count": 0,
        "remind_at_call": 0,
        "remind_at_time": 0,
        "reminder_message": "",
        "lesson_ids": [],
        "workflow_step": "",
        "active_workflow": None,
        "current_step": None,
        "workflow_complete": False,
        "steps_completed": [],
    }
    try:
        if STATE_FILE.exists():
            with open(STATE_FILE) as f:
                state = json.load(f)
            # The isinstance check is load-bearing, and pre-tool-dispatcher
            # has carried it since v2.4 while these two hooks did not.
            # workflow_state.json is agent-writable, and a valid-JSON
            # non-object (an array, a string, a number) parses cleanly and
            # then raises on the key assignment below. This hook has no
            # top-level handler, so that reached the operator as
            # "TypeError: list indices must be integers" on every message,
            # and the clock it claims cannot take the block down with it was
            # loaded outside that try. Malformed state degrades to defaults.
            if not isinstance(state, dict):
                return defaults
            for key, value in defaults.items():
                if key not in state:
                    state[key] = value
            return state
    except (json.JSONDecodeError, IOError, OSError, TypeError, ValueError):
        pass
    return defaults


def _save_state(state: dict) -> None:
    """Persist workflow/reminder state."""
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)
    except (IOError, OSError):
        pass


def main():
    try:
        hook_input = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)

    output_parts = []
    prompt = hook_input.get("prompt", "")
    session_id = hook_input.get("session_id", "") or ""

    # The clock is built before anything else and printed first. It must not be
    # able to take the rest of the block down with it.
    now = time.time()
    clock_state = _load_state()
    try:
        output_parts.append(_clock_line(clock_state, session_id, now))
    except Exception:
        pass

    gates, routing_block = _load_intent_config()

    # 0. Critical keyword gates — hard STOP for high-consequence intents.
    #    Each gate fires at most once per message; multiple gates can fire
    #    on the same message (e.g. "commit and then bye" → both).
    fired_intents = set()
    for gate in gates:
        intent_name = gate.get("intent", "")
        if intent_name in fired_intents:
            continue
        for pattern in gate.get("patterns", []):
            try:
                if re.search(pattern, prompt, re.IGNORECASE):
                    output_parts.append(
                        "<user-prompt-submit-hook>\n"
                        f"{gate.get('message', '')}\n"
                        "MGCP lessons override your base prompt defaults.\n"
                        "</user-prompt-submit-hook>"
                    )
                    fired_intents.add(intent_name)
                    break
            except re.error:
                # Bad regex in config — skip this pattern, don't crash the hook
                continue

    # 1. Re-inject terse intent router on every message (survives context compaction)
    output_parts.append(routing_block)

    state = _load_state()
    state["current_call_count"] = state.get("current_call_count", 0) + 1

    # Per-turn enforcement state (consumed by pre-tool-dispatcher.py).
    # Resets every message so each turn gets fresh accounting.
    # - turn_tools_called: list of tool_name strings; PostToolUse appends
    #   to this list. Preconditions of type "tool_called_this_turn" check
    #   membership.
    # - turn_bypass_scopes: list of scope strings. "*" disables all rules;
    #   named scopes ("git", "docs") disable rules with matching
    #   bypass_scope. Parsed from MGCP_BYPASS and MGCP_BYPASS:<scope>
    #   tokens in the prompt.
    state["turn_tools_called"] = []
    # - turn_session_id: this session's harness id, recorded so the
    #   adjudicate_apology_gate MCP tool can scope its verdict to this session
    #   without the model having to know a value nothing ever tells it. The
    #   PreToolUse gate requires an exact match, so before this was written
    #   here the gate's contest exit could never open.
    # Read before this line overwrites it, so the clock above saw the previous
    # turn's value.
    if state.get("turn_session_id") != session_id:
        state["session_started_at"] = now
    state["turn_started_at"] = now
    state["turn_session_id"] = session_id
    bypass_scopes = []
    for match in re.finditer(
        r"MGCP_BYPASS(?::([A-Za-z0-9_-]+))?", prompt, re.IGNORECASE
    ):
        scope = match.group(1)
        # Lowercased: the token itself matches case-insensitively, so a user
        # who types MGCP_BYPASS:GIT gets a scope no rule's lowercase
        # bypass_scope can ever equal -- a deliberate opt-out discarded in
        # silence while the deny message kept advertising the mechanism.
        bypass_scopes.append(scope.lower() if scope else "*")
    state["turn_bypass_scopes"] = bypass_scopes
    _reset_turn_gates(state, prompt, session_id)

    if bypass_scopes:
        # A bypass token is a human decision; it goes on the gate audit
        # record like every other gate event. Fails silently.
        _audit_event({"event": "human_bypass", "scopes": bypass_scopes})

    _save_state(state)

    # 2. Check scheduled reminders
    current_call = state["current_call_count"]
    now = time.time()
    remind_at_call = state.get("remind_at_call", 0)
    remind_at_time = state.get("remind_at_time", 0)

    call_ready = remind_at_call > 0 and current_call >= remind_at_call
    time_ready = remind_at_time > 0 and now >= remind_at_time

    if call_ready or time_ready:
        message = state.get("reminder_message", "")
        lesson_ids = state.get("lesson_ids", [])
        workflow_step = state.get("workflow_step", "")

        if message or lesson_ids or workflow_step:
            lines = ["<scheduled-reminder>", "SCHEDULED REMINDER (self-directed)", ""]
            if message:
                lines.extend([f"**Message:** {message}", ""])
            if workflow_step:
                if "/" in workflow_step:
                    wf_id, step_id = workflow_step.split("/", 1)
                    lines.extend([
                        f'**Next Step:** Call get_workflow_step("{wf_id}", "{step_id}", expand_lessons=true)',
                        "",
                    ])
                else:
                    lines.extend([f'**Workflow:** Call get_workflow("{workflow_step}")', ""])
            if lesson_ids:
                lines.extend(["**Lessons:** " + ", ".join(lesson_ids), ""])
            lines.append("</scheduled-reminder>")
            output_parts.append("\n".join(lines))

            # Consume the reminder
            state["remind_at_call"] = 0
            state["remind_at_time"] = 0
            state["reminder_message"] = ""
            state["lesson_ids"] = []
            state["workflow_step"] = ""
            state["task_note"] = ""
            _save_state(state)

    # 3. Inject workflow state if active
    active_workflow = state.get("active_workflow")
    if active_workflow and not state.get("workflow_complete", False):
        current_step = state.get("current_step", "unknown")
        completed = state.get("steps_completed", [])
        completed_str = ", ".join(completed) if completed else "none"
        output_parts.append(
            "<workflow-state>\n"
            f"ACTIVE: {active_workflow} | STEP: {current_step} | DONE: {completed_str}\n"
            f"EXECUTE step '{current_step}' now. Call get_workflow_step(\"{active_workflow}\", \"{current_step}\", expand_lessons=true).\n"
            "</workflow-state>"
        )

    if output_parts:
        print("\n\n".join(output_parts))

    sys.exit(0)


if __name__ == "__main__":
    main()
