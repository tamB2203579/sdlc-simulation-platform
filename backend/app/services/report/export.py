"""Export a compiled SRS to Markdown, DOCX, PDF, Draw.io and a packaged ZIP.

Markdown is the source of truth; DOCX is built with python-docx from the rendered Markdown, PDF is
rendered from Markdown→HTML by headless Chromium (Playwright), and the ZIP bundles everything plus a
manifest. PDF degrades gracefully: if the Chromium binary is not installed, callers get a clear
``ExportUnavailable`` instead of a crash, and the ZIP is still produced without the PDF.
"""

from __future__ import annotations

from dataclasses import dataclass
import base64
import html
import io
import json
import os
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple

import nh3

from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.services.report.review import get_review_state
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

_SLUG = re.compile(r"[^A-Za-z0-9]+")


def _signoff_banner(report_id: str, version: int) -> str:
    """A draft label, or an approval sign-off line when the exported version is the one signed off.

    Export must never fail on review state, so any problem reading it yields no banner.
    """
    try:
        review = get_review_state(report_id)
    except Exception:  # noqa: BLE001 - review state is advisory for an export
        return ""
    if review.get("review_status") == "approved" and review.get("approved_version") == version:
        return (
            f"> **APPROVED SRS** — signed off by {review.get('approved_by') or 'reviewer'} "
            f"on {(review.get('approved_at') or '')[:10]} (version {version})."
        )
    return "> **DRAFT** — this SRS has not been approved."


def _with_banner(banner: str, markdown: str) -> str:
    return f"{banner}\n\n{markdown}" if banner else markdown


class ExportError(ValueError):
    """A report, version or diagram to export does not exist."""


class ExportNotReady(ExportError):
    """The report is still compiling."""


class ExportFormatError(ExportError):
    """The requested export format is not supported."""


class ExportUnavailable(RuntimeError):
    """An export format needs a dependency that is not installed (e.g. the Chromium PDF renderer)."""


@dataclass
class ExportResult:
    """One produced file: its bytes, download name and media type."""

    data: bytes
    filename: str
    mimetype: str


def _load(report_id: str, version: Optional[int]) -> Tuple[Any, Dict[str, Any], List[Dict[str, Any]], str]:
    """Return (state, content, diagrams, base_filename) or raise ExportError (404/409 intent)."""
    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None:
            raise ExportError("Report not found")
        if state.status == ReportStatus.GENERATING:
            raise ExportNotReady("The SRS is still being compiled")

        if version is not None and version != state.version:
            content = ReportManager.get_version_snapshot(report_id, version)
            if content is None:
                raise ExportError(f"Version {version} not found")
            diagrams = content.get("diagrams") or []
            if "diagrams" not in content:
                note = "Diagram history is unavailable for this saved version."
                content = {**content, "markdown_content": f"> {note}\n\n{content.get('markdown_content', '')}",
                           "diagram_history_unavailable": True}
        else:
            content = ReportManager.get_content(report_id) or {}
            diagrams = ReportManager.get_diagrams(report_id)
    project = ProjectManager.get_project(state.project_id) if state.project_id else None
    name = (project.name if project else None) or content.get("domain") or "SRS"
    base = f"{_SLUG.sub('-', name).strip('-') or 'SRS'}_SRS_v{version or state.version}"
    return state, content, diagrams, base


def _diagrams_markdown(diagrams: List[Dict[str, Any]]) -> str:
    """A 'Design Diagrams' Markdown section embedding each diagram's Mermaid source."""
    if not diagrams:
        return ""
    blocks = ["## Design Diagrams"]
    for d in diagrams:
        covered = ", ".join(d.get("linked_req_ids") or []) or "—"
        lang = "plantuml" if d.get("format") == "plantuml" else "mermaid"
        blocks.append(f"### {d.get('title', d.get('type', 'Diagram'))}  (covers {covered})")
        blocks.append(f"```{lang}\n{d.get('mermaid', '').strip()}\n```")
    return "\n\n".join(blocks)


def _full_markdown(content: Dict[str, Any], diagrams: List[Dict[str, Any]]) -> str:
    """The SRS Markdown with the diagram appendix."""
    md = content.get("markdown_content", "")
    diag = _diagrams_markdown(diagrams)
    return f"{md}\n\n{diag}" if diag else md


def export_md(report_id: str, version: Optional[int] = None) -> ExportResult:
    state, content, diagrams, base = _load(report_id, version)
    banner = _signoff_banner(report_id, version or state.version)
    data = _with_banner(banner, _full_markdown(content, diagrams)).encode("utf-8")
    return ExportResult(data, f"{base}.md", "text/markdown; charset=utf-8")


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _add_runs(paragraph, text: str) -> None:
    """Add text to a paragraph, honouring **bold** spans."""
    pos = 0
    for m in _BOLD.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos:m.start()])
        paragraph.add_run(m.group(1)).bold = True
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def _render_table(document, rows: List[str]) -> None:
    """Render a Markdown pipe-table (header, separator, body) into a Word table."""
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    header, body = cells[0], cells[2:]
    table = document.add_table(rows=1, cols=len(header))
    table.style = "Light Grid Accent 1"
    for i, h in enumerate(header):
        _add_runs(table.rows[0].cells[i].paragraphs[0], h)
    for row in body:
        wc = table.add_row().cells
        for i, val in enumerate(row[: len(header)]):
            _add_runs(wc[i].paragraphs[0], val)


def _markdown_to_docx(document, md: str) -> None:
    """A focused Markdown→DOCX renderer for the subset our templates emit."""
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and set(lines[i + 1].strip()) <= set("|-: "):
            block = [line]
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("|"):
                block.append(lines[j])
                j += 1
            _render_table(document, block)
            i = j
            continue
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            document.add_heading(stripped.lstrip("# ").strip(), level=min(level, 4))
        elif stripped.startswith(("- ", "* ")):
            indent = (len(line) - len(line.lstrip())) // 2
            p = document.add_paragraph(style="List Bullet 2" if indent else "List Bullet")
            _add_runs(p, stripped[2:])
        elif stripped.startswith(">"):
            document.add_paragraph(stripped.lstrip("> ").strip(), style="Intense Quote")
        else:
            _add_runs(document.add_paragraph(), stripped)
        i += 1


def export_docx(report_id: str, version: Optional[int] = None) -> ExportResult:
    from docx import Document
    from docx.shared import Pt

    state, content, diagrams, base = _load(report_id, version)
    document = Document()

    document.add_paragraph()
    title = document.add_heading(content.get("title", "Software Requirements Specification"), level=0)
    title.alignment = 1
    meta = document.add_paragraph()
    meta.alignment = 1
    run = meta.add_run(
        f"Standard: {state.standard.upper()}  ·  Version {version or state.version}  ·  {utc_now_iso()[:10]}"
    )
    run.font.size = Pt(11)
    banner = _signoff_banner(report_id, version or state.version)
    if banner:
        status_p = document.add_paragraph()
        status_p.alignment = 1
        status_p.add_run(re.sub(r"[>*]", "", banner).strip()).font.size = Pt(11)
    document.add_page_break()

    _markdown_to_docx(document, content.get("markdown_content", ""))

    # Diagrams: embed a PNG when one was saved, else note where to view it (DOCX has no SVG).
    if diagrams:
        document.add_heading("Design Diagrams", level=1)
        for d in diagrams:
            document.add_heading(d.get("title", d.get("type", "Diagram")), level=2)
            png = d.get("png") or ""
            added = False
            if png.startswith("data:image") and "," in png:
                try:
                    raw = base64.b64decode(png.split(",", 1)[1])
                    document.add_picture(io.BytesIO(raw))
                    added = True
                except Exception:  # noqa: BLE001
                    added = False
            if not added:
                document.add_paragraph(
                    "(Diagram preview available in the PDF export or the Draw.io editor.)",
                    style="Intense Quote",
                )

    buf = io.BytesIO()
    document.save(buf)
    return ExportResult(
        buf.getvalue(), f"{base}.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


_PRINT_CSS = """
@page { size: A4; margin: 22mm 18mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 11pt; line-height: 1.5; color: #0f172a; }
h1 { font-size: 20pt; border-bottom: 2px solid #1F5CA9; padding-bottom: 6px; }
h2 { font-size: 15pt; color: #1F5CA9; margin-top: 20px; }
h3 { font-size: 12.5pt; } h4 { font-size: 11pt; color: #334155; }
table { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 9.5pt; }
th, td { border: 1px solid #cbd5e1; padding: 4px 6px; text-align: left; }
th { background: #eff5fb; }
code, pre { background: #f1f5f9; border-radius: 4px; }
pre { padding: 8px; overflow-x: auto; font-size: 8.5pt; }
blockquote { color: #475569; border-left: 3px solid #cbd5e1; margin: 8px 0; padding-left: 10px; }
"""


# Markdown and saved diagrams may hold text from an LLM or an API caller, so only these reach the PDF renderer.
_SVG_TAGS = {
    "svg", "g", "defs", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan",
    "marker", "clipPath", "linearGradient", "radialGradient", "stop", "foreignObject", "switch", "div", "span",
    "font", "p", "b", "i", "u", "br",
}
_SVG_ATTRIBUTES = {
    "viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "d", "points",
    "transform", "fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-opacity", "opacity",
    "font-family", "font-size", "font-weight", "text-anchor", "dominant-baseline", "style", "class", "id",
    "marker-start", "marker-end", "markerWidth", "markerHeight", "refX", "refY", "orient", "clip-path",
    "offset", "stop-color", "stop-opacity", "gradientUnits", "pointer-events", "color", "face", "size", "xmlns",
}


def _clean_markup(body: str) -> str:
    """Rendered Markdown without scripts, event handlers or other active content."""
    attributes = {tag: set(allowed) for tag, allowed in nh3.ALLOWED_ATTRIBUTES.items()}
    attributes["*"] = {"id", "class"}
    return nh3.clean(body, attributes=attributes, link_rel=None)


def _clean_svg(svg: str) -> str:
    """A saved diagram SVG reduced to drawing elements."""
    return nh3.clean(svg, tags=_SVG_TAGS, attributes={"*": _SVG_ATTRIBUTES}, link_rel=None)


def _markdown_to_html(md: str, title: str, diagrams: List[Dict[str, Any]]) -> str:
    """Render SRS Markdown to a self-contained print HTML, embedding diagram SVGs where available."""
    import markdown as md_lib

    body = _clean_markup(md_lib.markdown(md, extensions=["tables", "fenced_code", "toc", "sane_lists"]))
    diagram_html = ""
    if diagrams:
        parts = ["<h2>Design Diagrams</h2>"]
        for d in diagrams:
            parts.append(f"<h3>{html.escape(str(d.get('title', d.get('type', 'Diagram'))))}</h3>")
            svg = d.get("svg") or ""
            if svg.strip().startswith("<svg"):
                parts.append(f"<div class='diagram'>{_clean_svg(svg)}</div>")
            else:
                mermaid = html.escape(d.get("mermaid") or "")
                parts.append(f"<pre>{mermaid}</pre><p><em>(Rendered diagram not yet saved.)</em></p>")
        diagram_html = "\n".join(parts)
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
        f"<style>{_PRINT_CSS}</style></head><body>{body}{diagram_html}</body></html>"
    )


def pdf_renderer_available() -> bool:
    """True when Playwright and its Chromium binary are installed, so PDF export works."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            return os.path.exists(p.chromium.executable_path)
    except Exception:  # noqa: BLE001 - any failure means PDF export will not work either
        return False


def _render_pdf(document: str) -> bytes:
    """Print HTML to PDF in a browser with JavaScript off and no network, so the document cannot reach any service."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - dependency missing
        raise ExportUnavailable("Playwright is not installed. Run `uv add playwright`.") from exc

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                context = browser.new_context(java_script_enabled=False)
                context.route(
                    "**/*",
                    lambda route: route.continue_() if route.request.url.startswith(("data:", "about:")) else route.abort(),
                )
                page = context.new_page()
                page.set_content(document, wait_until="load")
                return page.pdf(
                    format="A4",
                    print_background=True,
                    display_header_footer=True,
                    header_template="<span></span>",
                    footer_template=(
                        "<div style='font-size:8px;width:100%;text-align:center;color:#94a3b8;'>"
                        "<span class='pageNumber'></span> / <span class='totalPages'></span></div>"
                    ),
                    margin={"top": "22mm", "bottom": "18mm", "left": "18mm", "right": "18mm"},
                )
            finally:
                browser.close()
    except ExportUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - most often the Chromium binary is not installed
        raise ExportUnavailable(
            "The Chromium PDF renderer is not available. Run `playwright install chromium`."
        ) from exc


def export_pdf(report_id: str, version: Optional[int] = None) -> ExportResult:
    state, content, diagrams, base = _load(report_id, version)
    banner = _signoff_banner(report_id, version or state.version)
    document = _markdown_to_html(
        _with_banner(banner, content.get("markdown_content", "")), content.get("title", "SRS"), diagrams
    )
    return ExportResult(_render_pdf(document), f"{base}.pdf", "application/pdf")


def _diagram_file_stems(diagrams: List[Dict[str, Any]]) -> List[str]:
    """A distinct file name per diagram, since a report can hold several of one type."""
    seen: Dict[str, int] = {}
    stems: List[str] = []
    for diagram in diagrams:
        kind = str(diagram.get("type", "diagram"))
        seen[kind] = seen.get(kind, 0) + 1
        stems.append(kind if seen[kind] == 1 else f"{kind}_{seen[kind]}")
    return stems


def _missing_note(extensions: List[str]) -> str:
    """Why a diagram lacks some files: they are made in the browser, by the Draw.io embed."""
    return f"Not converted: {', '.join(extensions)}. Export from the report page, which converts diagrams with Draw.io."


def export_drawio(report_id: str, version: Optional[int] = None, diagram_id: Optional[str] = None) -> ExportResult:
    """One diagram's .drawio when diagram_id is given, else a .zip of every converted diagram's .drawio."""
    _, content, diagrams, base = _load(report_id, version)
    if content.get("diagram_history_unavailable"):
        raise ExportError("Diagram history is unavailable for this saved version.")
    if not diagrams:
        raise ExportError("No diagrams to export")

    if diagram_id:
        d = next((x for x in diagrams if x.get("diagram_id") == diagram_id), None)
        if d is None:
            raise ExportError("Diagram not found")
        if not d.get("drawio_xml"):
            raise ExportUnavailable(_missing_note([".drawio"]))
        return ExportResult(d["drawio_xml"].encode("utf-8"), f"{base}_{d.get('type', 'diagram')}.drawio", "application/xml")

    if not any(d.get("drawio_xml") for d in diagrams):
        raise ExportUnavailable(_missing_note([".drawio"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for stem, d in zip(_diagram_file_stems(diagrams), diagrams):
            if d.get("drawio_xml"):
                zf.writestr(f"{stem}.drawio", d["drawio_xml"])
            else:
                zf.writestr(f"{stem}.MISSING.txt", _missing_note([".drawio"]))
    return ExportResult(buf.getvalue(), f"{base}_diagrams.zip", "application/zip")


def _png_bytes(diagram: Dict[str, Any]) -> Optional[bytes]:
    """The diagram's saved PNG, or None when there is no valid one."""
    png = diagram.get("png") or ""
    if not png.startswith("data:image") or "," not in png:
        return None
    try:
        return base64.b64decode(png.split(",", 1)[1])
    except ValueError:
        return None


def _diagram_files(stem: str, diagram: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """The bundle files of one diagram by name, and the extensions it has no content for."""
    source_ext = ".plantuml" if diagram.get("format") == "plantuml" else ".mmd"
    svg = diagram.get("svg") or ""
    contents = {
        ".svg": svg if svg.strip().startswith("<svg") else None,
        ".png": _png_bytes(diagram),
        ".drawio": diagram.get("drawio_xml") or None,
        source_ext: diagram.get("mermaid", ""),
    }
    files = {f"diagrams/{stem}{ext}": data for ext, data in contents.items() if data is not None}
    return files, [ext for ext, data in contents.items() if data is None]


def export_zip(report_id: str, version: Optional[int] = None) -> ExportResult:
    """Package srs.md, srs.docx, srs.pdf (if renderable), each diagram's SVG, PNG, Draw.io and source files, and a manifest."""
    state, content, diagrams, base = _load(report_id, version)
    files: List[str] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("srs.md", _with_banner(_signoff_banner(report_id, version or state.version),
                                           _full_markdown(content, diagrams)))
        files.append("srs.md")
        zf.writestr("srs.docx", export_docx(report_id, version).data)
        files.append("srs.docx")
        try:
            zf.writestr("srs.pdf", export_pdf(report_id, version).data)
            files.append("srs.pdf")
        except ExportUnavailable as exc:
            logger.warning("ZIP export without PDF: %s", exc)
            zf.writestr("srs.pdf.MISSING.txt", f"PDF not generated: {exc}")

        for stem, d in zip(_diagram_file_stems(diagrams), diagrams):
            diagram_files, missing = _diagram_files(stem, d)
            for name, data in diagram_files.items():
                zf.writestr(name, data)
                files.append(name)
            if missing:
                zf.writestr(f"diagrams/{stem}.MISSING.txt", _missing_note(missing))

        manifest = {
            "report_id": report_id,
            "version": version or state.version,
            "standard": state.standard,
            "generated_at": content.get("generated_at"),
            "exported_at": utc_now_iso(),
            "files": files,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return ExportResult(buf.getvalue(), f"{base}.zip", "application/zip")


_EXPORTERS = {"md": export_md, "pdf": export_pdf, "docx": export_docx, "zip": export_zip}


def export_report(
    report_id: str,
    fmt: str,
    version: Optional[int] = None,
    diagram_id: Optional[str] = None,
) -> ExportResult:
    """Dispatch to the format exporter; raises ExportError / ExportUnavailable for the route to map."""
    fmt = (fmt or "").lower()
    if fmt == "drawio":
        return export_drawio(report_id, version, diagram_id)
    if fmt not in _EXPORTERS:
        raise ExportFormatError(f"Unsupported format: {fmt}")
    return _EXPORTERS[fmt](report_id, version)
