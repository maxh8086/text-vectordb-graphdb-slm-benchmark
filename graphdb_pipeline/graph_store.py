"""Embedded Kuzu graph: schema, ingestion, queries and lexical evidence retrieval."""

from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any
import functools
import json
import time

import kuzu

from graph_schema_improvements import create_regulatory_block_node
from graph_schema_improvements import link_rows_to_block
from graphdb_pipeline import config
from graphdb_pipeline.pdf_parsing_v4 import parse_pdf
from table_optimization import create_enhanced_row_text
from table_optimization import detect_field_type
from table_optimization import extract_duration
from table_optimization import extract_numeric_value


def apply_table_enhancements(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Apply table enhancements to nodes: add field types and enhanced vector text to TableRow nodes.
    """
    enhanced_nodes = []
    for node in nodes:
        if node.get("label") == "TableRow" and "cells" in node:
            cells = node["cells"]
            # Detect field types
            node["field_types"] = {header: detect_field_type(header) for header in cells}
            # Create enhanced text for vector storage
            node["vector_text"] = create_enhanced_row_text(cells, node["field_types"])
        enhanced_nodes.append(node)
    return enhanced_nodes


def _in_session(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.session():
            return method(self, *args, **kwargs)
    return wrapper


class KuzuCorpus:
    """Own the embedded KÃ¹zu database and the operations for ingesting and querying filing evidence."""

    def __init__(self, path: Path | None = None) -> None:
        """Remember the embedded KÃ¹zu database folder; the database opens only while a query runs."""
        self.path = Path(path or config.KUZU_DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = None
        self.conn = None
        self._session_depth = 0
        self.last_parse_seconds = 0.0

    @contextmanager
    def session(self):
        """Open the database for the block and release its file lock when the outermost block ends."""
        if self._session_depth:
            yield self
            return
        self.db = kuzu.Database(str(self.path), buffer_pool_size=256 * 1024**2)
        try:
            self.conn = kuzu.Connection(self.db)
            self._session_depth = 1
            try:
                yield self
            finally:
                self._session_depth = 0
                try:
                    self.conn.close()
                finally:
                    self.conn = None
        finally:
            try:
                self.db.close()
            finally:
                self.db = None

    def run_cypher(self, query: str, **parameters: Any) -> list[dict[str, Any]]:
        """Execute a parameterized Cypher query and return its rows as ordinary dictionaries."""
        with self.session():
            result = self.conn.execute(query, parameters)
            try:
                columns = result.get_column_names()
                rows: list[dict[str, Any]] = []
                while result.has_next():
                    rows.append(dict(zip(columns, result.get_next())))
                return rows
            finally:
                result.close()

    @_in_session
    def create_schema(self) -> None:
        """Create the node and relationship tables; safe to run on an existing database."""
        self.run_cypher(
            "CREATE NODE TABLE IF NOT EXISTS Filing(id STRING, seq_id STRING, symbol STRING, "
            "source_file STRING, sha256 STRING, page_count INT64, char_len INT64, parser_version STRING, "
            "PRIMARY KEY(id))"
        )
        for label in ("Section", "Paragraph", "TableRow"):
            self.run_cypher(
                f"CREATE NODE TABLE IF NOT EXISTS {label}(id STRING, filing_id STRING, verbatim_text STRING, "
                "page INT64, char_start INT64, char_end INT64, cells_json STRING, PRIMARY KEY(id))"
            )
        self.run_cypher("CREATE REL TABLE IF NOT EXISTS HAS_SECTION(FROM Filing TO Section)")
        self.run_cypher("CREATE REL TABLE IF NOT EXISTS HAS_PARAGRAPH(FROM Section TO Paragraph)")
        self.run_cypher("CREATE NODE TABLE IF NOT EXISTS PageImage(id STRING, filing_id STRING, page INT64, image_path STRING, PRIMARY KEY(id))")
        self.run_cypher("CREATE REL TABLE IF NOT EXISTS HAS_TABLE_ROW(FROM Section TO TableRow)")
        self.run_cypher("CREATE REL TABLE IF NOT EXISTS HAS_PAGE_IMAGE(FROM Filing TO PageImage)")

    @_in_session
    def ingest(self, document: dict[str, str]) -> dict[str, int]:
        """Parse and replace one filing's graph, preserving page text and parent-child provenance."""
        parse_started = time.perf_counter()
        nodes, full_text, page_count = parse_pdf(document)
        # Apply table enhancements for better vector retrieval and graph structure
        nodes = apply_table_enhancements(nodes)

        filing_id = document["filing_id"]
        self.last_parse_seconds = time.perf_counter() - parse_started
        block_specs = []
        rows_by_section: dict[str, list[dict[str, Any]]] = {}
        for node in nodes:
            if node.get("label") == "TableRow":
                rows_by_section.setdefault(node["parent_id"], []).append(node)
        block_index = 0
        for rows in rows_by_section.values():
            for start in range(0, len(rows), 5):
                group = rows[start:start + 5]
                headers = list(group[0].get("cells", {}).keys())
                metadata: dict[str, Any] = {"entity": None, "value": None, "duration": None}
                for row in group:
                    for header, value in row.get("cells", {}).items():
                        field_type = row["field_types"].get(header)
                        if field_type == "entity" and not metadata["entity"]:
                            metadata["entity"] = value
                        elif field_type == "value" and not metadata["value"]:
                            metadata["value"] = extract_numeric_value(value)
                        elif field_type == "duration" and not metadata["duration"]:
                            metadata["duration"] = extract_duration(value)
                block_specs.append({
                    "block_id": f"{filing_id}_BLOCK_{block_index:04d}",
                    "block_type": "RegulatoryDisclosure" if any(
                        "si" in str(h).lower() or "particulars" in str(h).lower() for h in headers
                    ) else "RegulatoryTable",
                    "rows": [row["cells"] for row in group],
                    "headers": headers,
                    "metadata": metadata,
                    "page": group[0].get("page", 1),
                    "block_index": block_index,
                    "row_ids": [row["node_id"] for row in group],
                })
                block_index += 1
        for label in ("RegulatoryBlock", "Paragraph", "TableRow", "Section", "PageImage"):
            self.run_cypher(f"MATCH (n:{label}) WHERE n.filing_id = $id DETACH DELETE n", id=filing_id)
        self.run_cypher("MATCH (f:Filing {id: $id}) DETACH DELETE f", id=filing_id)
        self.run_cypher(
            """CREATE (f:Filing {
                 id: $id, seq_id: $seq_id, symbol: $symbol, source_file: $source_file,
                 sha256: $sha256, page_count: $page_count, char_len: $char_len, parser_version: ""
               })""",
            id=filing_id,
            seq_id=document["seq_id"],
            symbol=document["symbol"],
            source_file=document["source_file"],
            sha256=document["sha256"],
            page_count=page_count,
            char_len=len(full_text),
        )

        image_nodes = [node for node in nodes if node["label"] == "PageImage"]
        image_payload = [{"id": node["node_id"], "filing_id": filing_id,
                          "page": node["page"], "image_path": node["image_path"]}
                         for node in image_nodes]
        if image_payload:
            self.run_cypher(
                "UNWIND $rows AS row CREATE (image:PageImage {id: row.id, filing_id: row.filing_id, "
                "page: row.page, image_path: row.image_path}) WITH image MATCH (filing:Filing {id: image.filing_id}) "
                "CREATE (filing)-[:HAS_PAGE_IMAGE]->(image)", rows=image_payload,
            )

        relationship_for = {
            "Section": "HAS_SECTION", "Paragraph": "HAS_PARAGRAPH",
            "TableRow": "HAS_TABLE_ROW", "PageImage": "HAS_PAGE_IMAGE",
        }
        child_counts: Counter[str] = Counter()
        for label in ("Section", "Paragraph", "TableRow"):
            batch = [node for node in nodes if node["label"] == label]
            if not batch:
                continue
            payload = [
                {
                    "id": node["node_id"],
                    "filing_id": filing_id,
                    "parent_id": node["parent_id"],
                    "verbatim_text": node["verbatim_text"],
                    "page": node["page"],
                    "char_start": node["char_start"],
                    "char_end": node["char_end"],
                    "cells_json": json.dumps(node.get("cells", {}), ensure_ascii=False),
                }
                for node in batch
            ]
            self.run_cypher(
                f"""UNWIND $rows AS row
                    CREATE (n:{label} {{
                      id: row.id, filing_id: row.filing_id, verbatim_text: row.verbatim_text,
                      page: row.page, char_start: row.char_start, char_end: row.char_end,
                      cells_json: row.cells_json
                    }})""",
                rows=payload,
            )
            parent_label = "Filing" if label == "Section" else "Section"
            self.run_cypher(
                f"""UNWIND $rows AS row
                    MATCH (parent:{parent_label} {{id: row.parent_id}})
                    MATCH (child:{label} {{id: row.id}})
                    CREATE (parent)-[:{relationship_for[label]}]->(child)""",
                rows=payload,
            )
            child_counts[label] = len(batch)

        for spec in block_specs:
            create_regulatory_block_node(
                self,
                filing_id=filing_id,
                block_id=spec["block_id"],
                block_type=spec["block_type"],
                rows=spec["rows"],
                headers=spec["headers"],
                metadata=spec["metadata"],
                page=spec["page"],
                block_index=spec["block_index"],
            )
            link_rows_to_block(self, spec["row_ids"], spec["block_id"])

        return {
            "pages": page_count,
            "sections": child_counts["Section"],
            "paragraphs": child_counts["Paragraph"],
            "table_rows": child_counts["TableRow"],
            "page_images": len(image_payload),
            "characters": len(full_text),
        }

    @_in_session
    def stored_counts(self, filing_id: str, sha256: str, version: str) -> dict[str, Any] | None:
        """Return stored counts for a completely ingested, unchanged filing, else None."""
        rows = self.run_cypher(
            "MATCH (f:Filing {id: $id}) WHERE f.sha256 = $sha256 AND f.parser_version = $version "
            "RETURN f.page_count AS pages, f.char_len AS characters",
            id=filing_id, sha256=sha256, version=version,
        )
        if not rows:
            return None
        counts: dict[str, Any] = dict(rows[0])
        for label, key in (("Section", "sections"), ("Paragraph", "paragraphs"), ("TableRow", "table_rows")):
            counts[key] = self.run_cypher(
                f"MATCH (n:{label}) WHERE n.filing_id = $id RETURN count(n) AS c", id=filing_id
            )[0]["c"]
        return counts

    @_in_session
    def node_counts(self) -> list[dict[str, Any]]:
        """Count nodes per table, shaped like the Cypher label counts the verification cell expects."""
        return [
            {"label": label, "count": self.run_cypher(f"MATCH (n:{label}) RETURN count(n) AS c")[0]["c"]}
            for label in ("Filing", "Section", "Paragraph", "TableRow")
        ]

    @_in_session
    def relationship_counts(self) -> list[dict[str, Any]]:
        """Count relationships per table."""
        return [
            {"type": rel, "count": self.run_cypher(f"MATCH ()-[r:{rel}]->() RETURN count(r) AS c")[0]["c"]}
            for rel in ("HAS_SECTION", "HAS_PARAGRAPH", "HAS_TABLE_ROW")
        ]

    @_in_session
    def corpus_inventory(self) -> list[dict[str, Any]]:
        """Summarize stored filings and their section/content-node counts."""
        filings = self.run_cypher(
            "MATCH (f:Filing) RETURN f.id AS filing_id, f.seq_id AS seq_id, f.symbol AS symbol, "
            "f.source_file AS source_file, f.page_count AS pages"
        )
        sections = {row["filing_id"]: row["sections"] for row in self.run_cypher(
            "MATCH (f:Filing)-[:HAS_SECTION]->(s:Section) RETURN f.id AS filing_id, count(s) AS sections")}
        content: Counter[str] = Counter()
        for rel, label in (("HAS_PARAGRAPH", "Paragraph"), ("HAS_TABLE_ROW", "TableRow")):
            for row in self.run_cypher(
                f"MATCH (f:Filing)-[:HAS_SECTION]->(:Section)-[:{rel}]->(n:{label}) "
                "RETURN f.id AS filing_id, count(n) AS c"
            ):
                content[row["filing_id"]] += row["c"]
        for row in filings:
            row["sections"] = sections.get(row["filing_id"], 0)
            row["content_nodes"] = content.get(row["filing_id"], 0)
        return sorted(filings, key=lambda row: (row["symbol"], row["seq_id"]))

    @_in_session
    def content_nodes(self, filing_ids: list[str] | None = None, symbol: str | None = None) -> list[dict[str, Any]]:
        """Paragraph and table-row nodes for the given filings, or for one symbol, sorted by filing and page."""
        if filing_ids is not None and symbol is not None:
            raise ValueError("Pass filing_ids or symbol, not both")
        if filing_ids is not None:
            where, params = "WHERE f.id IN $filing_ids", {"filing_ids": list(filing_ids)}
        elif symbol is not None:
            where, params = "WHERE f.symbol = $symbol", {"symbol": symbol}
        else:
            where, params = "", {}
        rows: list[dict[str, Any]] = []
        for rel, label in (("HAS_PARAGRAPH", "Paragraph"), ("HAS_TABLE_ROW", "TableRow")):
            found = self.run_cypher(
                f"""MATCH (f:Filing)-[:HAS_SECTION]->(:Section)-[:{rel}]->(n:{label})
                    {where}
                    RETURN f.id AS filing_id, f.seq_id AS seq_id, f.symbol AS symbol,
                           f.source_file AS source_file, n.id AS node_id, n.page AS page,
                           n.verbatim_text AS text, n.cells_json AS cells_json""",
                **params,
            )
            for row in found:
                row["label"] = label
            rows.extend(found)
        rows.sort(key=lambda row: (row["filing_id"], row["page"] or 0, row["node_id"]))
        return rows

    def search(self, terms: list[str], limit: int = 80) -> list[dict[str, Any]]:
        """Find graph nodes containing any supplied lexical term, ranked by the number of matching terms."""
        normalized_terms = [term.casefold().strip() for term in terms if term.strip()]
        if not normalized_terms:
            raise ValueError("At least one non-empty search term is required")
        scored = []
        for row in self.content_nodes():
            folded = str(row["text"] or "").casefold()
            relevance = sum(term in folded for term in normalized_terms)
            if relevance:
                scored.append({**row, "relevance": relevance})
        scored.sort(key=lambda row: (-row["relevance"], row["symbol"], row["seq_id"], row["page"] or 0))
        return scored[:limit]



def stored_counts(corpus, document, parser_version):
    """Return counts for a completely ingested, unchanged filing, else None."""
    return corpus.stored_counts(document["filing_id"], document["sha256"], parser_version)



ORDER_EVIDENCE_TERMS = (
    "order", "orders", "contract", "contracts", "award", "awarded", "received",
    "work order", "purchase order", "letter of award", "letter of acceptance",
    "letter of intent", "loa", "loi", "l1", "lowest bidder", "empanelment",
    "ppa", "order value", "contract value", "order book", "execution", "completion",
    "months", "years", "days", "crore", "inr",
)



def retrieve_order_evidence(
    corpus,
    document: dict[str, str],
    max_nodes: int = 24,
    max_chars: int | None = None,
    query_terms: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and rank candidate passages from one filing without mixing issuers."""
    if max_chars is None:
        max_chars = config.MAX_EVIDENCE_CHARS_PER_CALL
    if max_nodes < 1 or max_chars < 1:
        raise ValueError("max_nodes and max_chars must both be positive")

    rows = corpus.content_nodes(filing_ids=[document["filing_id"]])
    terms = [term.casefold() for term in (*ORDER_EVIDENCE_TERMS, *(query_terms or []))]
    for row in rows:
        folded = str(row.get("text") or "").casefold()
        row["relevance"] = sum(
            min(folded.count(term), 3) * (3 if " " in term else 1)
            for term in terms
        )

    rows.sort(key=lambda row: (-row["relevance"], row["page"], row["node_id"]))
    selected = []
    used_chars = 0
    for row in rows:
        text_length = len(row["text"])
        if text_length > max_chars - used_chars:
            continue
        selected.append(row)
        used_chars += text_length
        if len(selected) == max_nodes:
            break
    return selected
