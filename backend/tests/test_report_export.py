"""Tests for how a report's diagrams become files in the Draw.io export and the bundle."""

import base64

import pytest

from app.services.report.export import _diagram_file_stems, _diagram_files, _missing_note, _png_bytes

PNG = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()


def _diagram(**overrides):
    return {"type": "use_case", "format": "plantuml", "mermaid": "@startuml\n@enduml", "drawio_xml": "<mxfile/>", "svg": "<svg/>", "png": PNG, **overrides}


def test_file_stems_number_repeated_types_only():
    diagrams = [{"type": "use_case"}, {"type": "sequence"}, {"type": "use_case"}, {"type": "use_case"}]

    assert _diagram_file_stems(diagrams) == ["use_case", "sequence", "use_case_2", "use_case_3"]


def test_a_diagram_without_a_type_still_gets_a_name():
    assert _diagram_file_stems([{}, {}]) == ["diagram", "diagram_2"]


def test_a_plantuml_diagram_gets_all_four_files():
    files, missing = _diagram_files("use_case", _diagram())

    assert set(files) == {f"diagrams/use_case.{ext}" for ext in ("svg", "png", "drawio", "plantuml")}
    assert missing == []
    assert files["diagrams/use_case.png"] == b"png-bytes"
    assert files["diagrams/use_case.plantuml"] == "@startuml\n@enduml"


def test_a_mermaid_diagram_keeps_its_source_as_mmd():
    files, _ = _diagram_files("sequence", _diagram(type="sequence", format="mermaid", mermaid="sequenceDiagram"))

    assert files["diagrams/sequence.mmd"] == "sequenceDiagram"
    assert "diagrams/sequence.plantuml" not in files


def test_a_diagram_without_a_format_counts_as_mermaid():
    record = _diagram()
    del record["format"]

    assert "diagrams/use_case.mmd" in _diagram_files("use_case", record)[0]


def test_an_unconverted_diagram_still_exports_its_source():
    files, missing = _diagram_files("use_case", _diagram(drawio_xml="", svg="", png=""))

    assert list(files) == ["diagrams/use_case.plantuml"]
    assert missing == [".svg", ".png", ".drawio"]


def test_content_that_is_not_svg_is_left_out():
    files, missing = _diagram_files("use_case", _diagram(svg="<div>not svg</div>"))

    assert "diagrams/use_case.svg" not in files
    assert missing == [".svg"]


@pytest.mark.parametrize("png", ["", None, "iVBORw0KGgo=", "data:image/png;base64", "data:image/png;base64,abc"])
def test_an_invalid_png_reads_as_none(png):
    assert _png_bytes({"png": png}) is None


def test_a_missing_png_field_reads_as_none():
    assert _png_bytes({}) is None


def test_the_missing_note_names_the_files_and_the_way_to_get_them():
    note = _missing_note([".svg", ".drawio"])

    assert ".svg, .drawio" in note and "report page" in note
