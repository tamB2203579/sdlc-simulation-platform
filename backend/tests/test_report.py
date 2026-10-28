"""Tests for S3-01: SRS identifiers, standard templates, the generation pipeline and the report API."""

from __future__ import annotations

import time

import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.report.identifiers import assign_srs_ids, build_rtm, domain_slug, srs_id
from app.services.report.templates import available_standards, get_template, RenderContext
from app.services.requirements.model import CanonicalItem, OpenItem, ProjectMeta, RequirementSet


# ---- Identifiers ----

def test_domain_slug_and_srs_id():
    assert domain_slug("Court Booking App") == "COURTB"
    assert domain_slug("") == "SYS"
    assert srs_id("COURTB", 7) == "SRS-COURTB-007"


def _req_set() -> RequirementSet:
    rs = RequirementSet(simulation_id="sim_0123456789ab", project_id="proj_abcdef123456")
    rs.project = ProjectMeta(summary="Book badminton courts", stakeholders=[{"name": "Lan", "role": "Customer"}],
                             source_documents=["brief.pdf"], glossary=[{"name": "Court", "summary": "a playable court"}])
    rs.items = [
        CanonicalItem(id="REQ-1.1", thread_id="T-1", status="confirmed", kind="functional",
                      statement="allow players to book a court by the hour", rationale="players need it",
                      actors=["Player"], priority="must", verification_method="test",
                      acceptance_criteria=[{"given": "logged in", "when": "pick a slot", "then": "it is booked", "source_rowids": [10]}],
                      graph_node_ids=["n1"], source_rowids=[10]),
        CanonicalItem(id="REQ-2.1", thread_id="T-2", status="specified", kind="quality",
                      statement="respond within 2 seconds", priority="should", verification_method="test",
                      source_rowids=[20]),
    ]
    rs.open_items = [OpenItem(id="OI-1", kind="TBD", text="payment gateway not decided")]
    return rs


def test_assign_srs_ids_numbers_in_order_and_builds_rtm():
    reqs = assign_srs_ids(_req_set(), "COURTB")
    assert [r["req_id"] for r in reqs] == ["SRS-COURTB-001", "SRS-COURTB-002"]
    assert reqs[0]["graph_node_ids"] == ["n1"] and reqs[0]["canonical_id"] == "REQ-1.1"
    rtm = build_rtm(reqs)
    assert rtm[0] == {"req_id": "SRS-COURTB-001", "thread_id": "T-1", "graph_node_ids": ["n1"],
                      "source_rowids": [10], "diagram_ids": []}


# ---- Templates ----

def _ctx() -> RenderContext:
    rs = _req_set()
    reqs = assign_srs_ids(rs, "COURTB")
    return RenderContext(project_name="Court Booking", domain="COURTB", standard="nasa",
                         project=rs.project.to_dict(), requirements=reqs, rtm=build_rtm(reqs),
                         open_items=[oi.to_dict() for oi in rs.open_items], llm=None)


@pytest.mark.parametrize("standard", available_standards())
def test_every_template_renders_each_section_with_req_ids(standard):
    """Each standard renders all sections deterministically and surfaces the bracketed SRS ids."""
    ctx = _ctx()
    template = get_template(standard)
    rendered = "\n".join(section.render(ctx) for section in template.sections())
    assert "[SRS-COURTB-001]" in rendered
    assert "SRS-COURTB-002" in rendered
    # Traceability + open items reach the document.
    assert "payment gateway not decided" in rendered


def test_nasa_marks_requirements_as_shall_and_agile_as_stories():
    nasa = "\n".join(s.render(_ctx()) for s in get_template("nasa").sections())
    assert "SHALL" in nasa
    agile = "\n".join(s.render(_ctx()) for s in get_template("agile").sections())
    assert "**As**" in agile and "**I want**" in agile


# ---- Generator (mocked normalizer, no LLM) ----

class _FakeNormalizer:
    def __init__(self, llm_client=None, zep_client=None, graph_id=None):
        pass

    def normalize(self, sim_id):
        rs = _req_set()
        rs.simulation_id = sim_id
        return rs


@pytest.fixture()
def report_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path / "uploads" / "reports"))


def _finished_simulation() -> tuple[str, str]:
    project = ProjectManager.create_project(name="Court Booking")
    ProjectManager.save_project(project)
    sim = SimulationManager.create_simulation(project.project_id)
    sim.status = SimulationStatus.COMPLETED
    SimulationManager.save_simulation(sim)
    return sim.simulation_id, project.project_id


def test_generate_and_save_report_streams_document(report_dirs, monkeypatch):
    from app.services.report import generator as gen

    monkeypatch.setattr(gen, "RequirementNormalizer", _FakeNormalizer)
    sim_id, project_id = _finished_simulation()
    state = ReportManager.create_report(sim_id, project_id, None, "nasa")

    content = gen.generate_and_save_report(state.report_id, llm_client=None)

    assert "[SRS-COURTB-001]" in content["markdown_content"]
    assert content["domain"] == "COURTB"
    assert [r["req_id"] for r in content["requirements"]] == ["SRS-COURTB-001", "SRS-COURTB-002"]
    assert len(content["rtm"]) == 2 and content["sections"][0]["level"] == 1
    assert ReportManager.get_state(state.report_id).status is ReportStatus.COMPLETED


# ---- Report API ----

def _fake_generate(report_id, progress_callback=None, llm_client=None, zep_client=None):
    content = {"report_id": report_id, "markdown_content": "# SRS\n\n[SRS-X-001]", "sections": [],
               "requirements": [{"req_id": "SRS-X-001"}], "rtm": [], "open_items": []}
    ReportManager.save_content(report_id, content)
    state = ReportManager.get_state(report_id)
    state.status = ReportStatus.COMPLETED
    state.progress = 100
    ReportManager.save_state(state)
    return content


@pytest.fixture()
def report_client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations"))
    monkeypatch.setattr(ReportManager, "REPORTS_DIR", str(tmp_path / "uploads" / "reports"))
    monkeypatch.setattr("app.api.report_routes.generate_and_save_report", _fake_generate)
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


def _finished_sim_id() -> str:
    sim_id, _ = _finished_simulation()
    return sim_id


def test_generate_validates_simulation(report_client):
    assert report_client.post("/api/report/generate", json={}).status_code == 400
    assert report_client.post("/api/report/generate", json={"simulation_id": "sim_000000000000"}).status_code == 404


def test_generate_requires_finished_meeting(report_client):
    project = ProjectManager.create_project(name="Court")
    sim = SimulationManager.create_simulation(project.project_id)  # status created
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim.simulation_id})
    assert resp.status_code == 409


def test_generate_rejects_unknown_standard(report_client):
    sim_id = _finished_sim_id()
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim_id, "standard": "cobol"})
    assert resp.status_code == 400


def _wait_report_done(report_client, report_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = report_client.get(f"/api/report/{report_id}/realtime").get_json()["data"]
        if not data["is_generating"]:
            return data
        time.sleep(0.03)
    raise AssertionError("report did not finish in time")


def test_generate_then_realtime_and_fetch(report_client):
    sim_id = _finished_sim_id()
    resp = report_client.post("/api/report/generate", json={"simulation_id": sim_id, "standard": "ieee"})
    assert resp.status_code == 202
    report_id = resp.get_json()["data"]["report_id"]

    data = _wait_report_done(report_client, report_id)
    assert data["status"] == "completed"
    assert "[SRS-X-001]" in data["markdown_content"]

    # by-simulation resolves the latest report.
    by_sim = report_client.get(f"/api/report/by-simulation/{sim_id}").get_json()["data"]
    assert by_sim["report_id"] == report_id and by_sim["standard"] == "ieee"

    full = report_client.get(f"/api/report/{report_id}").get_json()["data"]
    assert full["status"] == "completed"
    assert full["requirements"][0]["req_id"] == "SRS-X-001"


def test_by_simulation_404_without_report(report_client):
    sim_id = _finished_sim_id()
    assert report_client.get(f"/api/report/by-simulation/{sim_id}").status_code == 404
