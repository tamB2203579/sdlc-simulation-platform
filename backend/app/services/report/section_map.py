"""Route normalized requirements into the numbered subsections of each SRS standard.

A requirement's structural fields decide where it belongs: ``kind``
(functional/interface/data/quality/constraint), the quality/constraint ``categories`` tags, and
``states_modes``. Templates iterate a standard's schema so every mandated subsection appears in order,
with a "not applicable" placeholder when the meeting produced no requirement for it.

The schemas here are standard-neutral data; rendering (headings, numbering, placeholders, localization)
lives in the templates. A category this module does not recognise falls through to the standard's
catch-all subsection, so a category added later to the requirements model (e.g. training, logistics,
packaging — coordinated with the shared ``requirements`` module) is placed, never dropped.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

# A subsection schema entry: (key, English title, Vietnamese title). The key is what a classifier
# returns; the index in the list gives the subsection number.
Subsection = Tuple[str, str, str]

# NASA / MIL-STD-498-style CSCI requirements, §3.1–3.18 (SWEHB 5.09, NPR 7150.2D SWE-109).
# "states_modes" (§3.1) and "precedence" (§3.18) are derived, not requirement buckets; the template
# renders their bodies from the requirement set instead of placing requirements in them.
NASA_CSCI: List[Subsection] = [
    ("states_modes", "Required States and Modes", "Trạng thái và chế độ yêu cầu"),
    ("functional", "CSCI Capability Requirements", "Yêu cầu năng lực CSCI"),
    ("external_interface", "External Interface Requirements", "Yêu cầu giao diện ngoài"),
    ("internal_interface", "Internal Interface Requirements", "Yêu cầu giao diện trong"),
    ("data", "Internal Data Requirements", "Yêu cầu dữ liệu nội bộ"),
    ("adaptation", "Adaptation Requirements", "Yêu cầu thích ứng"),
    ("safety", "Safety Requirements", "Yêu cầu an toàn"),
    ("security", "Security and Privacy Requirements", "Yêu cầu bảo mật và quyền riêng tư"),
    ("environment", "CSCI Environment Requirements", "Yêu cầu môi trường CSCI"),
    ("resources", "Computer Resource Requirements", "Yêu cầu tài nguyên máy tính"),
    ("quality", "Software Quality Factors", "Yếu tố chất lượng phần mềm"),
    ("constraint", "Design and Implementation Constraints", "Ràng buộc thiết kế và cài đặt"),
    ("personnel", "Personnel-Related Requirements", "Yêu cầu liên quan nhân sự"),
    ("training", "Training-Related Requirements", "Yêu cầu liên quan đào tạo"),
    ("logistics", "Logistics-Related Requirements", "Yêu cầu liên quan hậu cần"),
    ("other", "Other Requirements", "Yêu cầu khác"),
    ("packaging", "Packaging Requirements", "Yêu cầu đóng gói"),
    ("precedence", "Precedence and Criticality of Requirements", "Thứ tự ưu tiên và mức quan trọng"),
]

# IEEE 830 / ISO-IEC-IEEE 29148 §3 Specific Requirements.
IEEE_SPECIFIC: List[Subsection] = [
    ("external_interface", "External Interface Requirements", "Yêu cầu giao diện ngoài"),
    ("functional", "Functional Requirements", "Yêu cầu chức năng"),
    ("performance", "Performance Requirements", "Yêu cầu hiệu năng"),
    ("constraint", "Design Constraints", "Ràng buộc thiết kế"),
    ("attributes", "Software System Attributes", "Thuộc tính hệ thống phần mềm"),
    ("data", "Data Requirements", "Yêu cầu dữ liệu"),
]

# Quality/constraint category -> NASA subsection key. operational_state feeds the derived §3.1.
_CATEGORY_TO_NASA: Dict[str, str] = {
    "safety": "safety",
    "security": "security",
    "privacy": "security",
    "performance": "quality",
    "reliability": "quality",
    "availability": "quality",
    "usability": "quality",
    "maintainability": "quality",
    "portability": "quality",
    "scalability": "quality",
    "compatibility": "quality",
    "compliance": "constraint",
    "environment": "environment",
    "resources": "resources",
    "adaptation": "adaptation",
    "personnel": "personnel",
    # Forward-compatible with categories the requirements model may gain (S4-01 coordination).
    "training": "training",
    "logistics": "logistics",
    "packaging": "packaging",
}

# Categories that make an IEEE quality requirement a Performance requirement rather than a
# Software System Attribute.
_IEEE_PERFORMANCE = {"performance", "scalability"}


def _categories(req: Dict[str, Any]) -> List[str]:
    return [str(c) for c in (req.get("categories") or [])]


def nasa_subsection(req: Dict[str, Any]) -> str:
    """The NASA CSCI subsection key a requirement belongs to.

    Functional/interface/data requirements are placed by ``kind``; quality and constraint requirements
    are placed by their first recognised category (so a security requirement lands in §3.8, a personnel
    constraint in §3.13), falling back to the generic quality/constraints subsection.
    """
    kind = req.get("kind") or "functional"
    if kind == "functional":
        return "functional"
    if kind == "interface":
        return "external_interface"
    if kind == "data":
        return "data"
    if kind in ("quality", "constraint"):
        for c in _categories(req):
            mapped = _CATEGORY_TO_NASA.get(c)
            if mapped:
                return mapped
        return "quality" if kind == "quality" else "constraint"
    return "other"


def ieee_subsection(req: Dict[str, Any]) -> str:
    """The IEEE §3 Specific Requirements subsection key a requirement belongs to."""
    kind = req.get("kind") or "functional"
    if kind == "functional":
        return "functional"
    if kind == "interface":
        return "external_interface"
    if kind == "data":
        return "data"
    if kind == "constraint":
        return "constraint"
    if kind == "quality":
        return "performance" if _IEEE_PERFORMANCE.intersection(_categories(req)) else "attributes"
    return "attributes"


def group_by(
    requirements: List[Dict[str, Any]],
    classifier: Callable[[Dict[str, Any]], str],
    schema: List[Subsection],
) -> Dict[str, List[Dict[str, Any]]]:
    """Bucket requirements into a schema's subsection keys, preserving id order within each bucket."""
    buckets: Dict[str, List[Dict[str, Any]]] = {key: [] for key, _, _ in schema}
    for r in requirements:
        buckets.setdefault(classifier(r), []).append(r)
    return buckets


def distinct_states(requirements: List[Dict[str, Any]]) -> List[str]:
    """The distinct states/modes referenced across all requirements, in first-seen order."""
    seen: List[str] = []
    for r in requirements:
        for s in r.get("states_modes") or []:
            if s and s not in seen:
                seen.append(s)
    return seen
