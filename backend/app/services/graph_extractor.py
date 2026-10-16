"""Local LLM entity and relationship extraction engine."""

import re
from typing import Any, Callable, Dict, List, Optional

from app.utils.llm_client import LLMClient
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Character budget per LLM batch and maximum batch count limit
_BATCH_CHAR_BUDGET = 4000
_MAX_BATCHES = 15

ProgressFn = Callable[[str, float], None]


EXTRACTION_SYSTEM_PROMPT = """You are a knowledge-graph extraction engine. Read the source text and extract concrete ENTITY INSTANCES and RELATIONSHIP INSTANCES that fit the provided ontology.

**Output valid JSON only**, with this exact shape:
{
  "entities": [
    {"name": "Concrete entity name", "type": "OneOfTheEntityTypeNames", "attributes": {"key": "value"}}
  ],
  "relationships": [
    {"source": "Entity name", "target": "Entity name", "type": "ONE_OF_THE_RELATION_TYPE_NAMES", "fact": "Short sentence stating the relationship"}
  ]
}

Rules:
- `type` for an entity MUST be exactly one of the provided entity type names.
- `type` for a relationship MUST be exactly one of the provided relation type names.
- `source` and `target` MUST be names of entities you also list in `entities`.
- Extract only concrete, named instances actually grounded in the text — do not invent.
- Prefer a few high-confidence items over many speculative ones.
- Populate `attributes` for each entity using the attribute keys defined for its entity type in the ontology whenever values can be inferred from the text.
"""


def _norm(name: str) -> str:
    """Normalize entity name for lookup and deduplication."""
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


class GraphExtractor:
    """Extract typed entity-relation graphs from text using an LLM."""

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self._llm = llm_client

    @property
    def llm(self) -> LLMClient:
        # Lazily construct LLM client on first access
        if self._llm is None:
            self._llm = LLMClient()
        return self._llm

    def extract(
        self,
        chunks: List[str],
        ontology: Dict[str, Any],
        simulation_requirement: Optional[str] = None,
        progress: Optional[ProgressFn] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Extract nodes and edges from text chunks matching the ontology."""
        entity_types = [
            e["name"]
            for e in ontology.get("entity_types", [])
            if isinstance(e, dict) and e.get("name")
        ]
        edge_types = [
            e["name"]
            for e in ontology.get("edge_types", [])
            if isinstance(e, dict) and e.get("name")
        ]
        if not entity_types:
            raise ValueError("Ontology has no entity types to extract against")

        entity_type_lookup = {_norm(t): t for t in entity_types}
        edge_type_lookup = {_norm(t): t for t in edge_types}
        fallback_entity_type = entity_types[-1]

        user_prefix = self._build_prefix(ontology, simulation_requirement)
        batches = self._batch_chunks(chunks)

        # Map normalized name to node dict
        nodes_by_key: Dict[str, Dict[str, Any]] = {}
        edge_seen: set[tuple] = set()
        edges: List[Dict[str, Any]] = []

        def ensure_node(name: str, raw_type: Optional[str]) -> Optional[str]:
            key = _norm(name)
            if not key:
                return None
            if key in nodes_by_key:
                return nodes_by_key[key]["id"]
            resolved = self._resolve_type(raw_type, entity_type_lookup, fallback_entity_type)
            node = {
                "id": f"n{len(nodes_by_key)}",
                "label": name.strip(),
                "type": resolved,
                "attributes": {},
            }
            nodes_by_key[key] = node
            return node["id"]

        for i, batch in enumerate(batches):
            if progress:
                progress(f"Extracting entities & relations ({i + 1}/{len(batches)})", i / len(batches))
            try:
                result = self._extract_batch(user_prefix, batch)
            except Exception as error:
                # Continue on batch error to avoid failing the full build
                logger.warning("Extraction batch %d failed: %s", i + 1, error)
                continue

            for ent in result.get("entities", []):
                if not isinstance(ent, dict):
                    continue
                name = ent.get("name")
                if not isinstance(name, str) or not name.strip():
                    continue
                node_id = ensure_node(name, ent.get("type"))
                if node_id and isinstance(ent.get("attributes"), dict):
                    nodes_by_key[_norm(name)]["attributes"].update(ent["attributes"])

            for rel in result.get("relationships", []):
                if not isinstance(rel, dict):
                    continue
                src, tgt = rel.get("source"), rel.get("target")
                rel_type = self._resolve_type(rel.get("type"), edge_type_lookup, None)
                if not rel_type or not isinstance(src, str) or not isinstance(tgt, str):
                    continue  # Skip relationships outside the ontology
                src_id = ensure_node(src, None)
                tgt_id = ensure_node(tgt, None)
                if not src_id or not tgt_id or src_id == tgt_id:
                    continue
                dedupe_key = (src_id, tgt_id, rel_type)
                if dedupe_key in edge_seen:
                    continue
                edge_seen.add(dedupe_key)
                edges.append({
                    "id": f"e{len(edges)}",
                    "source": src_id,
                    "target": tgt_id,
                    "type": rel_type,
                    "fact": (rel.get("fact") or "").strip(),
                })

        nodes = list(nodes_by_key.values())
        logger.info("Extracted %d node(s), %d edge(s)", len(nodes), len(edges))
        return {"nodes": nodes, "edges": edges}

    @staticmethod
    def _resolve_type(
        raw: Optional[str],
        lookup: Dict[str, str],
        fallback: Optional[str],
    ) -> Optional[str]:
        """Resolve model-supplied type against ontology types."""
        if isinstance(raw, str):
            hit = lookup.get(_norm(raw))
            if hit:
                return hit
        return fallback

    @staticmethod
    def _batch_chunks(chunks: List[str]) -> List[str]:
        """Group text chunks into character-budgeted batches."""
        batches: List[str] = []
        current: List[str] = []
        size = 0
        for chunk in chunks:
            if current and size + len(chunk) > _BATCH_CHAR_BUDGET:
                batches.append("\n\n".join(current))
                current, size = [], 0
            current.append(chunk)
            size += len(chunk)
        if current:
            batches.append("\n\n".join(current))
        return batches[:_MAX_BATCHES] if batches else [""]

    def _build_prefix(
        self,
        ontology: Dict[str, Any],
        simulation_requirement: Optional[str],
    ) -> str:
        """Build ontology and requirement prompt preamble."""
        lines: List[str] = []
        if simulation_requirement:
            lines.append(f"## Objective\n{simulation_requirement.strip()}")

        lines.append("## Allowed entity types")
        for e in ontology.get("entity_types", []):
            if isinstance(e, dict) and e.get("name"):
                desc = (e.get("description") or "").strip()
                attrs = e.get("attributes") or []
                attr_strs = [
                    f"{a.get('name')} ({(a.get('description') or a.get('type') or 'text').strip()})"
                    for a in attrs
                    if isinstance(a, dict) and a.get("name")
                ]
                attr_suffix = f" | attributes: {', '.join(attr_strs)}" if attr_strs else ""
                lines.append(f"- {e['name']}: {desc}{attr_suffix}")

        lines.append("## Allowed relation types (source -> target)")
        for e in ontology.get("edge_types", []):
            if isinstance(e, dict) and e.get("name"):
                pairs = ", ".join(
                    f"{st.get('source', 'Entity')}->{st.get('target', 'Entity')}"
                    for st in e.get("source_targets", [])
                    if isinstance(st, dict)
                )
                desc = (e.get("description") or "").strip()
                lines.append(f"- {e['name']} [{pairs}]: {desc}")

        return "\n".join(lines)

    def _extract_batch(self, prefix: str, text: str) -> Dict[str, Any]:
        """Run single LLM extraction call over a text batch."""
        messages = [
            {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": f"{prefix}\n\n## Source text\n{text}"},
        ]
        return self.llm.chat_json(messages=messages, temperature=0.2, max_tokens=None)
