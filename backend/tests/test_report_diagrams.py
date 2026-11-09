"""Tests for diagram generation and for validating edits to a saved diagram."""

import pytest

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager
from app.services.report import diagrams
from app.services.report.diagrams import DiagramGenerationError, _left_to_right, diagram_patch_error, generate_diagram


class _LLM:
    model = "fake"

    def __init__(self, source="@startuml\nactor A\n@enduml", linked=None, error=None):
        self.source, self.linked, self.error = source, linked or [], error

    def chat_json(self, **kwargs):
        if self.error:
            raise self.error
        return {"title": "Diagram", "mermaid": self.source, "linked_req_ids": self.linked}


@pytest.fixture(autouse=True)
def data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(diagrams, "_validate_plantuml", lambda *_: None)
    monkeypatch.setattr(diagrams, "_validate_mermaid", lambda *_: None)
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))


@pytest.fixture
def report_id():
    sim = SimulationManager.create_simulation("proj_abcdef123456", "agora_graph")
    state = ReportManager.create_report(sim.simulation_id, "proj_abcdef123456", "agora_graph", "nasa")
    state.status = ReportStatus.COMPLETED
    ReportManager.save_state(state)
    ReportManager.save_content(state.report_id, {
        "title": "Demo",
        "requirements": [
            {"req_id": "SRS-X-001", "kind": "functional", "statement": "Book a court"},
            {"req_id": "SRS-X-002", "kind": "non_functional", "statement": "Respond quickly"},
        ],
    })
    return state.report_id


# ---- Validating edits ----

def test_a_valid_edit_has_no_error():
    patch = {"title": "A", "mermaid": "x", "drawio_xml": "<mxfile/>", "svg": "<svg/>", "png": "", "linked_req_ids": ["SRS-X-001"]}

    assert diagram_patch_error(patch) is None


def test_fields_that_are_not_edited_are_not_checked():
    assert diagram_patch_error({}) is None
    assert diagram_patch_error({"unknown": 1}) is None


@pytest.mark.parametrize("field", ["mermaid", "drawio_xml", "svg", "png", "title"])
@pytest.mark.parametrize("value", [1, None, ["text"]])
def test_a_text_field_must_be_a_string(field, value):
    assert field in diagram_patch_error({field: value})


@pytest.mark.parametrize("value", ["SRS-X-001", 1, [1], None])
def test_linked_ids_must_be_a_list_of_strings(value):
    assert "linked_req_ids" in diagram_patch_error({"linked_req_ids": value})


def test_an_oversized_field_is_refused(monkeypatch):
    monkeypatch.setattr(diagrams, "MAX_DIAGRAM_FIELD_CHARS", 3)

    assert diagram_patch_error({"svg": "<svg/>"}) == "svg is too large"
    assert diagram_patch_error({"svg": "abc"}) is None


# ---- Diagram direction ----

@pytest.mark.parametrize(
    "source",
    [
        "@startuml left to right direction\nactor A\n@enduml",
        "@startuml\nleft to right direction\nactor A\n@enduml",
        "@startuml\n\n  top to bottom direction  \nactor A\n@enduml",
        "@startuml name\nactor A\n@enduml",
    ],
)
def test_the_direction_always_sits_on_its_own_line(source):
    lines = [line for line in _left_to_right(source).split("\n") if line]

    assert lines == ["@startuml", "left to right direction", "actor A", "@enduml"]


def test_source_that_is_not_plantuml_stays_as_it_is():
    assert _left_to_right("flowchart LR\n A-->B") == "flowchart LR\n A-->B"


def test_only_use_cases_are_turned_left_to_right(report_id):
    source = "@startuml\nactor A\n@enduml"

    assert generate_diagram(report_id, "use_case", llm_client=_LLM(source))["mermaid"].startswith("@startuml\nleft to right")
    flowchart = "flowchart TB\nA --> B"
    assert generate_diagram(report_id, "architecture", llm_client=_LLM(flowchart))["mermaid"] == flowchart


# ---- Generation ----

def test_every_generated_diagram_gets_its_own_record(report_id):
    first = generate_diagram(report_id, "use_case", llm_client=_LLM())
    second = generate_diagram(report_id, "use_case", llm_client=_LLM())

    saved = {diagram["diagram_id"] for diagram in ReportManager.get_diagrams(report_id)}
    assert saved == {first["diagram_id"], second["diagram_id"]}
    assert first["diagram_id"] != second["diagram_id"]


@pytest.mark.parametrize("llm", [_LLM(error=RuntimeError("down")), _LLM(source=""), _LLM(source="   ")])
def test_a_failed_generation_adds_nothing_and_keeps_the_existing_diagrams(report_id, llm):
    kept = generate_diagram(report_id, "use_case", llm_client=_LLM())

    with pytest.raises(DiagramGenerationError):
        generate_diagram(report_id, "use_case", llm_client=llm)

    assert [diagram["diagram_id"] for diagram in ReportManager.get_diagrams(report_id)] == [kept["diagram_id"]]


def test_the_failure_message_does_not_repeat_the_llm_error(report_id):
    with pytest.raises(DiagramGenerationError) as failure:
        generate_diagram(report_id, "use_case", llm_client=_LLM(error=RuntimeError("secret-key rejected")))

    assert "secret-key" not in str(failure.value)


def test_links_the_model_invented_are_dropped(report_id):
    record = generate_diagram(report_id, "use_case", llm_client=_LLM(linked=["SRS-X-001", "SRS-X-999"]))

    assert record["linked_req_ids"] == ["SRS-X-001"]


def test_a_diagram_without_links_leaves_coverage_empty(report_id):
    assert generate_diagram(report_id, "architecture", llm_client=_LLM("flowchart TB\nA --> B"))["linked_req_ids"] == []


def test_generation_reads_edited_requirements_and_rejects_a_concurrent_save(report_id):
    from app.services.report.versions import save_edited_version

    save_edited_version(report_id, "#### [SRS-X-001] Refund\nRefund a booking.", 1)

    class EditingLLM(_LLM):
        def chat_json(self, **kwargs):
            prompt = kwargs["messages"][1]["content"]
            assert "Refund a booking." in prompt and "Book a court" not in prompt
            save_edited_version(report_id, "#### [SRS-X-001] Cancel\nCancel a booking.", 2)
            return super().chat_json(**kwargs)

    with pytest.raises(DiagramGenerationError, match="SRS changed"):
        generate_diagram(report_id, "use_case", llm_client=EditingLLM(), expected_version=2)
    assert ReportManager.get_diagrams(report_id) == []


def test_renderer_rejection_leaves_no_saved_diagram(report_id, monkeypatch):
    def reject(_source, _type):
        raise diagrams._InvalidDiagramSource("Invalid syntax")

    monkeypatch.setattr(diagrams, "_validate_mermaid", reject)
    with pytest.raises(DiagramGenerationError, match="No valid diagram after 3 attempts. Invalid syntax"):
        generate_diagram(report_id, "architecture", llm_client=_LLM("flowchart TB\nA --> ["))
    assert ReportManager.get_diagrams(report_id) == []


@pytest.mark.parametrize("diagram_type,invalid,valid,rejection", [
    ("architecture", "not Mermaid", "flowchart TB\nA --> B", "wrong Mermaid diagram header"),
    ("class", "class A", "@startuml\nclass A\n@enduml", "between @startuml and @enduml"),
])
def test_generation_retries_with_feedback_and_saves_only_the_repair(
    report_id, monkeypatch, diagram_type, invalid, valid, rejection,
):
    def validate(source, _format, _type):
        if source == invalid:
            raise diagrams._InvalidDiagramSource(rejection)
        assert source == valid

    monkeypatch.setattr(diagrams, "_validate_source", validate)

    class RepairLLM(_LLM):
        calls = 0

        def chat_json(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {"mermaid": invalid, "linked_req_ids": ["SRS-X-002"]}
            assert kwargs["messages"][-2]["content"] == invalid
            assert rejection in kwargs["messages"][-1]["content"]
            return {"mermaid": valid, "linked_req_ids": ["SRS-X-001"]}

    llm = RepairLLM()
    record = generate_diagram(report_id, diagram_type, llm_client=llm)
    assert llm.calls == 2
    assert record["mermaid"] == valid and record["linked_req_ids"] == ["SRS-X-001"]
    assert ReportManager.get_diagrams(report_id) == [record]


def test_generation_does_not_retry_when_renderer_is_unavailable(report_id, monkeypatch):
    def unavailable(_source, _type):
        raise DiagramGenerationError("Renderer unavailable")

    class CountingLLM(_LLM):
        calls = 0

        def chat_json(self, **kwargs):
            self.calls += 1
            return super().chat_json(**kwargs)

    monkeypatch.setattr(diagrams, "_validate_mermaid", unavailable)
    llm = CountingLLM("flowchart TB\nA --> B")
    with pytest.raises(DiagramGenerationError, match="Renderer unavailable"):
        generate_diagram(report_id, "architecture", llm_client=llm)
    assert llm.calls == 1
    assert ReportManager.get_diagrams(report_id) == []
