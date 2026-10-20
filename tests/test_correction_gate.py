"""Tests for the correction-armed knowledge gate.

The gate arms from the USER's prompt in user-prompt-dispatcher.py and is
enforced in pre-tool-dispatcher.py. Both hooks are stdlib-only, so they are
loaded from their files and driven directly.

The calibration test pins the pre-registered bar from
docs/scope-correction-armed-gate.md. It asserts the BAR and not the measured
numbers, because a test written against today's figures proves nothing about
the mechanism and breaks on every honest corpus edit.
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
import typing
from pathlib import Path

import pytest
import yaml

HOOKS = Path(__file__).parent.parent / "src" / "mgcp" / "hook_templates"
PROMPT_HOOK = HOOKS / "user-prompt-dispatcher.py"
PRE_TOOL_HOOK = HOOKS / "pre-tool-dispatcher.py"
CORPUS = Path(__file__).parent / "benchmark_data" / "correction_prompts.yaml"

RECALL_BAR = 0.80
PRECISION_BAR = 0.70


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def prompt_hook():
    return _load(PROMPT_HOOK, "user_prompt_dispatcher")


@pytest.fixture(scope="module")
def pre_tool_hook():
    return _load(PRE_TOOL_HOOK, "pre_tool_dispatcher")


@pytest.fixture(scope="module")
def corpus():
    return yaml.safe_load(CORPUS.read_text())


class TestMarkerCalibration:
    """The pre-registered bar. Falsification condition, not a snapshot."""

    def test_recall_clears_the_bar(self, prompt_hook, corpus):
        positives = corpus["positives"]
        hit = [p for p in positives if prompt_hook.correction_match(p)[0]]
        recall = len(hit) / len(positives)
        missed = [p for p in positives if not prompt_hook.correction_match(p)[0]]
        assert recall >= RECALL_BAR, f"recall {recall:.3f}, missed {missed}"

    def test_precision_clears_the_bar(self, prompt_hook, corpus):
        hit_pos = [p for p in corpus["positives"]
                   if prompt_hook.correction_match(p)[0]]
        hit_neg = [n for n in corpus["negatives"]
                   if prompt_hook.correction_match(n)[0]]
        precision = len(hit_pos) / max(len(hit_pos) + len(hit_neg), 1)
        assert precision >= PRECISION_BAR, (
            f"precision {precision:.3f}, false armings {hit_neg}")

    @pytest.mark.parametrize("prompt", [
        "run the test suite",
        "add a dashboard view for the gate audit log",
        "find out what's wrong with the index rebuild",
        "fix the failing test in test_rem_cycle",
        "why did you choose trigger overlap over similarity",
        "no, use sqlite instead",
    ])
    def test_a_plain_task_never_arms(self, prompt_hook, prompt):
        """Zero tolerance, from the pre-registration.

        A detector that fires on a fresh instruction is unusable whatever its
        recall, because the cost lands on every turn rather than on mistakes.
        """
        assert prompt_hook.correction_match(prompt) == ("", "")

    def test_the_arming_sentence_is_recorded(self, prompt_hook):
        """Every fire carries its evidence.

        The old gate logged 39 denials with no sentence, so its own precision
        could not be computed from its own log.
        """
        marker, sentence = prompt_hook.correction_match(
            "That looks fine. you forgot the version bump though.")
        assert marker
        assert sentence == "you forgot the version bump though."


class TestTriggerOverlapAgreement:
    def test_the_tokenizer_matches_data_ops(self, prompt_hook):
        """A second copy is a copy that drifts, so pin it.

        The hook cannot import mgcp, so the tokenizer is duplicated. This is
        the only thing keeping the two honest.
        """
        from mgcp.data_ops import trigger_words as canonical

        for text in [
            "git commit before pushing to the remote",
            "A, an, the: all noise. Keep 'qdrant' and 'lock'.",
            "x y z ab abc 123 4567",
            "",
        ]:
            assert prompt_hook.trigger_words(text) == canonical(text), text

    def test_coverage_is_asymmetric_on_the_trigger(self, prompt_hook):
        """The denominator is the TRIGGER, not the union.

        find_duplicates scores intersection over union, which is right for two
        triggers of similar length. A correction is a sentence, so a union
        denominator would put every real repeat near zero.
        """
        trigger = "apology gate circumvention"
        correction = (
            "I caught you circumventing the apology gate again, and this is "
            "the second time, with a lot of extra words to dilute any union.")
        share, shared = prompt_hook.trigger_coverage(correction, trigger)
        assert shared == 2
        assert share == pytest.approx(2 / 3)

        from mgcp.data_ops import trigger_overlap

        union_share, _ = trigger_overlap(correction, trigger)
        assert union_share < share

    def test_an_empty_trigger_covers_nothing(self, prompt_hook):
        assert prompt_hook.trigger_coverage("anything at all", "") == (0.0, 0)


class TestRepeatLookup:
    @staticmethod
    def _store(tmp_path: Path, rows: list) -> Path:
        db = tmp_path / "lessons.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE lessons (id TEXT, trigger TEXT)")
        conn.executemany("INSERT INTO lessons VALUES (?, ?)", rows)
        conn.commit()
        conn.close()
        return db

    def test_a_repeat_names_the_lesson_that_already_existed(
            self, prompt_hook, tmp_path, monkeypatch):
        self._store(tmp_path, [
            ("no-reflexive-apology", "apology reflexive filler regret"),
            ("unrelated", "qdrant embedded directory lock"),
        ])
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        lesson_id, share = prompt_hook.repeat_of(
            "you keep writing reflexive filler regret instead of an apology "
            "that pays for itself")
        assert lesson_id == "no-reflexive-apology"
        assert share >= prompt_hook.REPEAT_COVERAGE_FLOOR

    def test_one_shared_word_is_not_a_repeat(
            self, prompt_hook, tmp_path, monkeypatch):
        """Two shared words minimum, for the reason find_duplicates has it."""
        self._store(tmp_path, [("solo", "apology")])
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        assert prompt_hook.repeat_of("that apology again") == ("", 0.0)

    def test_a_missing_store_is_not_an_error(
            self, prompt_hook, tmp_path, monkeypatch):
        """This runs on the user's prompt. It must never raise or block."""
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path / "nothing-here"))
        assert prompt_hook.repeat_of("you forgot the version bump") == ("", 0.0)


class TestArming:
    def test_arming_records_marker_sentence_and_session(
            self, prompt_hook, tmp_path, monkeypatch):
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        state = {}
        pending = prompt_hook.arm_correction(state, "you broke the build", "s1")
        assert pending["session_id"] == "s1"
        assert pending["marker"]
        assert "broke the build" in pending["sentence"]
        assert state["turn_correction"] == pending

    def test_a_clean_turn_clears_a_stale_correction(
            self, prompt_hook, tmp_path, monkeypatch):
        """Cleared and re-armed per turn, like the adjudication record.

        A debt that survived the turn would have to measure its payment from
        the arming prompt rather than the latest one, and a sticky gate is the
        trap this gate's history warns about twice.
        """
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        state = {"turn_correction": {"marker": "x", "session_id": "s1"}}
        assert prompt_hook.arm_correction(state, "run the tests", "s1") == {}
        assert "turn_correction" not in state

    def test_the_env_switch_disables_arming(
            self, prompt_hook, tmp_path, monkeypatch):
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        monkeypatch.setenv("MGCP_CORRECTION_GATE", "0")
        state = {}
        assert prompt_hook.arm_correction(state, "you broke the build", "s") == {}
        assert "turn_correction" not in state

    def test_the_config_switch_disables_arming(
            self, prompt_hook, tmp_path, monkeypatch):
        """The file is the switch that matters.

        The LLM client starts this hook, so an export in a shell never reaches
        it. Same reason qdrant_url lives in a file.
        """
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        monkeypatch.delenv("MGCP_CORRECTION_GATE", raising=False)
        (tmp_path / "config.json").write_text(json.dumps(
            {"correction_gate": False}))
        assert prompt_hook.arm_correction({}, "you broke the build", "s") == {}

    def test_a_corrupt_config_leaves_the_gate_on(
            self, prompt_hook, tmp_path, monkeypatch):
        """A corrupt file must not silently disable capture."""
        monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
        monkeypatch.delenv("MGCP_CORRECTION_GATE", raising=False)
        (tmp_path / "config.json").write_text("{not json")
        assert prompt_hook.correction_gate_enabled() is True


class TestEnforcement:
    """Drive the PreToolUse hook as a subprocess, as the harness does."""

    @staticmethod
    def _transcript(tmp_path: Path, tools: list) -> Path:
        entries = [
            {"type": "user", "message": {"role": "user",
                                         "content": "you broke the build"}},
            {"type": "assistant", "message": {"role": "assistant",
             "content": [{"type": "text", "text": "Looking into it."}]}},
        ]
        for name in tools:
            entries.append({"type": "assistant", "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "name": name}]}})
        path = tmp_path / "transcript.jsonl"
        path.write_text("\n".join(json.dumps(e) for e in entries))
        return path

    def _run(self, tmp_path, tool_name="Bash", pending=None, tools=(),
             bypass=(), session="s1"):
        state_file = tmp_path / "state.json"
        state = {"turn_tools_called": [], "turn_bypass_scopes": list(bypass)}
        if pending is not None:
            state["turn_correction"] = pending
        state_file.write_text(json.dumps(state))
        rules_file = tmp_path / "enforcement_rules.json"
        rules_file.write_text(json.dumps({"version": 1, "rules": []}))
        return subprocess.run(
            [sys.executable, str(PRE_TOOL_HOOK)],
            input=json.dumps({
                "tool_name": tool_name,
                "tool_input": {"command": "echo ok"},
                "session_id": session,
                "transcript_path": str(self._transcript(tmp_path, list(tools))),
            }),
            capture_output=True, text=True,
            env={"MGCP_STATE_FILE": str(state_file),
                 "MGCP_ENFORCEMENT_CONFIG": str(rules_file),
                 "MGCP_DATA_DIR": str(tmp_path),
                 "PATH": "/usr/bin:/bin"},
        )

    FIRST = {"marker": r"\byou (?:just )?(?:broke)\b",
             "sentence": "you broke the build",
             "session_id": "s1", "repeat_of": "", "coverage": 0.0}
    REPEAT = dict(FIRST, repeat_of="run-tests-before-push", coverage=0.6)

    def test_an_unanswered_correction_denies_an_unrelated_call(self, tmp_path):
        r = self._run(tmp_path, pending=self.FIRST)
        assert "correction-requires-knowledge-write" in r.stdout

    def test_no_correction_allows_the_call(self, tmp_path):
        assert self._run(tmp_path).stdout.strip() == ""

    @pytest.mark.parametrize("tool", [
        "mcp__mgcp__add_lesson",
        "mcp__mgcp__refine_lesson",
        "mcp__mgcp__add_enforcement_rule",
        "mcp__mgcp__adjudicate_apology_gate",
        "ToolSearch",
    ])
    def test_every_exit_is_reachable_from_inside(self, tmp_path, tool):
        """A gate whose exit is behind the gate is a trap.

        This gate's own history cost 183,000 tokens and zero output to one
        workflow that could not reach the tool reporting its results.
        """
        r = self._run(tmp_path, tool_name=tool, pending=self.REPEAT)
        assert r.stdout.strip() == "", f"{tool} was denied: {r.stdout}"

    @pytest.mark.parametrize("tool", [
        "mcp__mgcp__read_soliloquy",
        "mcp__mgcp__get_project_context",
        "mcp__mgcp__query_lessons",
        "mcp__mgcp__get_lesson",
    ])
    def test_the_memory_reads_survive_a_false_arm(self, tmp_path, tool):
        """The gate's first live fire refused the whole session bootstrap.

        A correction arms on the first user prompt of a session, and
        session-init.py orders read_soliloquy, get_project_context and
        query_lessons immediately after it. On 2026-10-20 a conditional,
        "If i asked you to rewrite all of MGCP", matched a marker and all
        three were refused, so the session could not load its own memory.
        Reading the store is never an evasion of a knowledge write.
        get_lesson is here because a repeat demands refine_lesson, and a
        refinement written without reading the lesson is worse than none.
        """
        r = self._run(tmp_path, tool_name=tool, pending=self.REPEAT)
        assert r.stdout.strip() == "", f"{tool} was denied: {r.stdout}"

    def test_the_memory_reads_did_not_open_the_gate_generally(self, tmp_path):
        """Widening the read set must not widen anything else."""
        r = self._run(tmp_path, tool_name="Edit", pending=self.FIRST)
        assert "correction-requires-knowledge-write" in r.stdout

    def test_only_the_correction_gate_carries_the_memory_reads(self, pre_tool_hook):
        """The asymmetry is intended, and this pins it.

        The apology gate arms on assistant prose, which cannot precede the
        bootstrap, so a false fire there cannot cost a session its memory. It
        keeps the narrower exit set until there is a reason to widen it.
        """
        assert pre_tool_hook.MEMORY_READ_TOOLS <= pre_tool_hook.CORRECTION_PERMITTED
        apology_permitted = (pre_tool_hook.CORRECTION_WRITE_TOOLS
                             | pre_tool_hook.DISCOVERY_TOOLS
                             | {pre_tool_hook.ADJUDICATE_TOOL})
        assert not (pre_tool_hook.MEMORY_READ_TOOLS & apology_permitted)

    def test_a_lesson_in_the_transcript_pays_a_first_offence(self, tmp_path):
        r = self._run(tmp_path, pending=self.FIRST,
                      tools=["mcp__mgcp__add_lesson"])
        assert r.stdout.strip() == ""

    def test_a_refinement_pays_a_first_offence(self, tmp_path):
        r = self._run(tmp_path, pending=self.FIRST,
                      tools=["mcp__mgcp__refine_lesson"])
        assert r.stdout.strip() == ""

    def test_a_repeat_is_not_paid_by_a_refinement_alone(self, tmp_path):
        """The ladder. A lesson existed and the behaviour happened anyway."""
        r = self._run(tmp_path, pending=self.REPEAT,
                      tools=["mcp__mgcp__refine_lesson"])
        assert "correction-requires-knowledge-write" in r.stdout
        assert "run-tests-before-push" in r.stdout

    def test_a_repeat_is_paid_by_a_refinement_and_a_rule(self, tmp_path):
        r = self._run(tmp_path, pending=self.REPEAT, tools=[
            "mcp__mgcp__refine_lesson", "mcp__mgcp__add_enforcement_rule"])
        assert r.stdout.strip() == ""

    def test_a_lesson_alone_does_not_pay_a_repeat(self, tmp_path):
        r = self._run(tmp_path, pending=self.REPEAT,
                      tools=["mcp__mgcp__add_lesson"])
        assert "correction-requires-knowledge-write" in r.stdout

    def test_the_bypass_scope_opens_it(self, tmp_path):
        r = self._run(tmp_path, pending=self.FIRST, bypass=["correction"])
        assert r.stdout.strip() == ""

    def test_another_session_s_correction_does_not_gate_this_one(self, tmp_path):
        """workflow_state.json is shared across concurrent sessions."""
        other = dict(self.FIRST, session_id="someone-else")
        assert self._run(tmp_path, pending=other).stdout.strip() == ""

    @pytest.mark.parametrize("pending", ["a string", ["a", "list"], 7, None])
    def test_a_malformed_record_does_not_crash_the_hook(self, tmp_path, pending):
        """Agent-writable state is hostile input.

        A crash exits non-zero with empty stdout, which the harness reads as
        ALLOW while writing no audit row. That is a silent bypass of the only
        hook that can refuse a tool call.
        """
        r = self._run(tmp_path, pending=pending)
        assert r.returncode == 0
        assert "Traceback" not in r.stderr

    def test_a_forged_session_id_type_does_not_open_every_session(self, tmp_path):
        """"" once matched every caller through type confusion."""
        forged = dict(self.FIRST, session_id=None)
        r = self._run(tmp_path, pending=forged, session="s1")
        assert r.stdout.strip() == ""

    def test_the_denial_is_recorded_with_its_evidence(self, tmp_path):
        self._run(tmp_path, pending=self.REPEAT)
        rows = [json.loads(line) for line
                in (tmp_path / "gate_audit.jsonl").read_text().splitlines()
                if line.strip()]
        armed = [r for r in rows if r.get("gate") == "correction"]
        assert armed, rows
        assert armed[-1]["flagged_sentence"] == "you broke the build"
        assert armed[-1]["repeat_of"] == "run-tests-before-push"


class TestPreconditionTypeParity:
    def test_every_schema_type_has_a_hook_handler(self, pre_tool_hook):
        """What bounds a rule the ladder demands.

        The escalation ladder asks for an enforcement rule, and a rule using a
        precondition type the deployed hook does not handle would be inert
        while reading as enforcing. The Literal is the bound, so it has to
        match the handler table exactly in both directions.
        """
        from mgcp.enforcement import Precondition

        schema_types = set(typing.get_args(
            Precondition.model_fields["type"].annotation))
        assert schema_types == set(pre_tool_hook._HANDLERS)
