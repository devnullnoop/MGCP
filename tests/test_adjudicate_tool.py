"""Contract tests for the adjudicate_apology_gate MCP tool (v2.11).

The tool is the gate's second exit: contest on the record. These tests call
the tool function directly against a sandboxed MGCP_DATA_DIR/MGCP_STATE_FILE
and assert the two artifacts it must produce — the append-only audit line and
the per-turn adjudication state the PreToolUse hook reads.
"""

import asyncio
import json

import pytest

from mgcp.server import adjudicate_apology_gate


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("MGCP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MGCP_STATE_FILE", str(tmp_path / "workflow_state.json"))
    return tmp_path


def _call(**kwargs):
    return asyncio.run(adjudicate_apology_gate(**kwargs))


def _audit(tmp_path):
    return [json.loads(line) for line in (tmp_path / "gate_audit.jsonl").read_text().splitlines()]


def test_not_apology_verdict_records_and_opens(sandbox):
    result = _call(
        flagged_sentence="The user said sorry in the transcript we parsed.",
        verdict="not_apology",
        reasoning="Quoted speech: the transcript's author apologized, not me.",
    )
    assert "false positive" in result.lower()

    events = _audit(sandbox)
    assert events[-1]["event"] == "adjudication"
    assert events[-1]["verdict"] == "not_apology"
    assert "Quoted speech" in events[-1]["reasoning"]

    state = json.loads((sandbox / "workflow_state.json").read_text())
    assert state["turn_apology_adjudication"]["verdict"] == "not_apology"


def test_apology_verdict_records_but_directs_to_add_lesson(sandbox):
    result = _call(
        flagged_sentence="sorry, I broke the build",
        verdict="apology",
        reasoning="Genuine: I acknowledged my own broken commit in this turn.",
    )
    assert "add_lesson" in result

    state = json.loads((sandbox / "workflow_state.json").read_text())
    # the hook only opens the gate for verdict == "not_apology"
    assert state["turn_apology_adjudication"]["verdict"] == "apology"


def test_short_reasoning_is_refused_and_nothing_is_written(sandbox):
    result = _call(flagged_sentence="s", verdict="not_apology", reasoning="nah")
    assert "too short" in result
    assert not (sandbox / "gate_audit.jsonl").exists()
    assert not (sandbox / "workflow_state.json").exists()


def test_unknown_verdict_is_refused(sandbox):
    result = _call(
        flagged_sentence="s", verdict="maybe",
        reasoning="a perfectly long reasoning string over twenty chars",
    )
    assert "verdict must be" in result
    assert not (sandbox / "gate_audit.jsonl").exists()


def test_existing_state_is_merged_not_clobbered(sandbox):
    (sandbox / "workflow_state.json").write_text(
        json.dumps({"turn_tools_called": ["Bash"], "current_call_count": 7})
    )
    _call(
        flagged_sentence="s", verdict="not_apology",
        reasoning="bystander sentence about the gate, not an apology by me",
    )
    state = json.loads((sandbox / "workflow_state.json").read_text())
    assert state["turn_tools_called"] == ["Bash"]
    assert state["current_call_count"] == 7
    assert state["turn_apology_adjudication"]["verdict"] == "not_apology"


class TestSessionScopingActuallyConnects:
    """The contest exit was unreachable: the hook demands an exact session_id
    match and the tool took it as an argument nothing ever supplied, so every
    recorded adjudication carried "" or an invented id. The id now comes from
    turn_session_id, which UserPromptSubmit writes."""

    def test_tool_adopts_the_session_id_written_by_the_prompt_hook(self, sandbox):
        state_file = sandbox / "workflow_state.json"
        state_file.write_text(json.dumps({"turn_session_id": "9517ac4b-real-harness-id"}))

        _call(
            flagged_sentence="I said the word sorry while quoting a log line.",
            verdict="not_apology",
            reasoning="Quoted a log line containing the trigger word, not an apology.",
        )

        state = json.loads(state_file.read_text())
        assert state["turn_apology_adjudication"]["session_id"] == "9517ac4b-real-harness-id"
        assert _audit(sandbox)[-1]["session_id"] == "9517ac4b-real-harness-id"

    def test_no_recorded_session_id_yields_empty_not_a_crash(self, sandbox):
        # Fresh state file with no turn_session_id: the tool must still record.
        _call(
            flagged_sentence="apologies appears inside this quoted string.",
            verdict="not_apology",
            reasoning="The trigger word sits inside quoted material, not my own voice.",
        )
        assert _audit(sandbox)[-1]["session_id"] == ""

    def test_session_id_is_not_a_parameter_the_caller_can_spoof(self):
        import inspect

        params = inspect.signature(adjudicate_apology_gate).parameters
        assert "session_id" not in params, (
            "session_id must not be caller-supplied: the model cannot know the "
            "harness id, so the parameter could only ever be wrong"
        )
        assert set(params) == {"flagged_sentence", "verdict", "reasoning"}

    def test_corrupt_state_file_does_not_block_adjudication(self, sandbox):
        (sandbox / "workflow_state.json").write_text("{not json")
        result = _call(
            flagged_sentence="sorry shows up in a variable name here.",
            verdict="not_apology",
            reasoning="Identifier text, not an acknowledgement of my own error.",
        )
        assert "false positive" in result.lower()


class TestWhichGateTheVerdictAnswers:
    """The audit row names the gate it answers, because one call opens both.

    `"gate": "apology"` was a constant, so every contested CORRECTION fire was
    filed as an apology adjudication. The pre-registered drop criterion in
    docs/scope-correction-armed-gate.md is the contest rate over correction
    arm rows, so the rate was not computable from the log it reads: twenty
    arms and twenty contests would have shown twenty arms and a clean record.
    """

    MARKER = r"\bi (?:told|asked) you\b"

    @staticmethod
    def _arm(sandbox, marker):
        (sandbox / "workflow_state.json").write_text(json.dumps({
            "turn_session_id": "s1",
            "turn_correction": {
                "marker": marker,
                "sentence": "If i asked you to rewrite this",
                "session_id": "s1",
                "repeat_of": "",
                "coverage": 0.0,
            },
        }))

    def test_an_armed_correction_is_recorded_as_a_correction(self, sandbox):
        self._arm(sandbox, self.MARKER)
        _call(
            flagged_sentence="If i asked you to rewrite this",
            verdict="not_apology",
            reasoning="A conditional asks a question; it corrects nothing I did.",
        )
        row = _audit(sandbox)[-1]
        assert row["gate"] == "correction"
        # The marker joins this contest to the arm row it answers. Matching on
        # the sentence alone is not enough: the two rows truncate at different
        # lengths.
        assert row["correction_marker"] == self.MARKER

    def test_no_armed_correction_is_recorded_as_an_apology(self, sandbox):
        _call(
            flagged_sentence="sorry, the transcript says sorry",
            verdict="not_apology",
            reasoning="Quoted speech from the transcript, not my own concession.",
        )
        row = _audit(sandbox)[-1]
        assert row["gate"] == "apology"
        assert "correction_marker" not in row

    @pytest.mark.parametrize("marker", [{"not": "a string"}, 17, [], None])
    def test_a_forged_marker_does_not_become_the_gate_name(self, sandbox, marker):
        """workflow_state.json is agent-writable, so the type is checked."""
        self._arm(sandbox, marker)
        _call(
            flagged_sentence="whatever was flagged",
            verdict="not_apology",
            reasoning="Type confusion here would mislabel the audit record.",
        )
        row = _audit(sandbox)[-1]
        assert row["gate"] == "apology"
        assert "correction_marker" not in row
