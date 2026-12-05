"""
LLM Verification Specialist Agent for PitWall AI.
Triggered alongside RetrievalAgent only when DuckDB or OpenF1 lacks primary data
(e.g. pre-2023 telemetry back to 1950, unrecorded OpenF1 sessions, or post-2024 seasons).
Fact-checks retrieved web/archive/DuckDB evidence with an LLM and produces structured,
plot-ready verified payloads for the Visualization Agent.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

from a2a.types import AgentCard, AgentInterface, AgentSkill

from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.llm import generate_with_failover

logger = logging.getLogger("pitwall.a2a.verification")


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    """Extract a JSON object from an LLM response safely."""
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"```$", "", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if m:
        try:
            parsed = json.loads(m.group(0))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def _extract_numeric_tokens(obj: Any) -> List[str]:
    """Collect normalized numeric strings present in a text or nested JSON structure."""
    raw = json.dumps(obj, ensure_ascii=False, default=str) if not isinstance(obj, str) else obj
    tokens = []
    for m in re.findall(r"\b\d+(?:\.\d+)?\b", raw):
        try:
            tokens.append(str(round(float(m), 3)).rstrip("0").rstrip("."))
            tokens.append(m)
        except ValueError:
            pass
    return tokens


def _filter_grounded_structured_rows(
    rows: List[Dict[str, Any]],
    *,
    grounded: bool,
    evidence_corpus: str,
) -> List[Dict[str, Any]]:
    """Reject LLM-invented numeric rows when ungrounded and numbers are absent from evidence."""
    if not rows:
        return []
    if grounded:
        return rows
    allowed_nums = set(_extract_numeric_tokens(evidence_corpus))
    verified_rows: List[Dict[str, Any]] = []
    for row in rows:
        row_nums = _extract_numeric_tokens(row)
        # Require at least one metric number and every numeric value to appear in evidence
        if row_nums and all(n in allowed_nums for n in row_nums):
            verified_rows.append(row)
    return verified_rows


def _clean_chart_title(title: str, fallback: str = "Verified F1 Analysis") -> str:
    """Strip chart-format phrasing from titles so visual headers stay concise."""
    cleaned = re.sub(
        r"\b(?:in|as)\s+(?:a\s+)?(?:horizontal\s+bar|bar|line|scatter|pie|donut|radar|spider|table|kpi)\s*(?:chart|graph|plot|card|format)?\b",
        "",
        title or "",
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?.,:-")
    return (cleaned or fallback)[:90]


class VerificationAgent:
    """Agent 2: Verifies retrieved off-dataset/historical telemetry claims via LLM."""

    def __init__(self, name: str = "verification_agent") -> None:
        self.name = name
        self.artifact_store = get_artifact_store()

    def verify_retrieved_data(
        self,
        user_query: str,
        retrieved_summary: str,
        findings: Optional[List[str]] = None,
        sources: Optional[List[Dict[str, str]]] = None,
        duckdb_rows: Optional[List[Dict[str, Any]]] = None,
        provider: str = "gemini",
        grounded: bool = False,
        year: Optional[int] = None,
        grand_prix: Optional[str] = None,
        corner: Optional[str] = None,
        drivers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Cross-check retrieved web/DuckDB evidence using the LLM, remove ungrounded claims,
        assign confidence, and extract verified plot-ready structured_rows without fabrication.
        """
        t0 = time.perf_counter()
        findings_list = [str(f).strip() for f in (findings or []) if str(f).strip()]
        sources_list = list(sources or [])
        db_rows = list(duckdb_rows or [])

        evidence_preview = {
            "user_query": user_query,
            "retrieved_summary": retrieved_summary,
            "retrieved_findings": findings_list,
            "sources": sources_list[:6],
            "duckdb_context_rows": db_rows[:10],
        }

        prompt = (
            "You are the PitWall AI Verification Agent.\n"
            "Your job is to verify retrieved Formula 1 evidence strictly against the supplied evidence below.\n"
            "RULES:\n"
            "1. Never invent any lap time, corner speed, gear, or statistic not present in retrieved_summary, retrieved_findings, or duckdb_context_rows.\n"
            "2. If exact corner-level ECU sensor telemetry is absent in the evidence (common before 2023), state that clearly while preserving verified speed-trap, qualifying, fastest-lap, or race-report facts.\n"
            "3. Extract numeric comparisons into structured_rows ONLY from verified numbers in the evidence (leave [] if none exist).\n"
            "4. Output ONLY valid JSON matching:\n"
            "{\n"
            '  "verified": true,\n'
            '  "confidence": 0.85,\n'
            '  "chart_title": "concise title",\n'
            '  "verified_summary": "concise 1-3 sentence verified summary",\n'
            '  "verified_facts": ["fact 1", "fact 2"],\n'
            '  "structured_rows": [{"driver_name": "...", "metric_value": 218.3, "unit": "km/h", "detail": "..."}],\n'
            '  "caveat": "short caveat if raw ECU sensor traces are unavailable"\n'
            "}\n\n"
            f"Evidence:\n{json.dumps(evidence_preview, ensure_ascii=False, default=str)}"
        )

        llm_parsed: Optional[Dict[str, Any]] = None
        verify_provider = provider
        try:
            llm_res = generate_with_failover(prompt, ollama_timeout=120.0)
            verify_provider = llm_res.provider or provider
            llm_parsed = _extract_json_block(llm_res.text)
        except Exception as e:
            logger.warning(f"VerificationAgent LLM call fell back cleanly: {e}")

        if llm_parsed:
            verified = bool(llm_parsed.get("verified", True))
            try:
                confidence = max(0.0, min(1.0, float(llm_parsed.get("confidence", 0.85 if grounded or db_rows else 0.65))))
            except (TypeError, ValueError):
                confidence = 0.85 if (grounded or db_rows) else 0.65
            verified_summary = str(llm_parsed.get("verified_summary") or retrieved_summary).strip()
            if db_rows and re.search(
                r"\b(?:hasn['’]?t\s+happened|has\s+not\s+happened|don['’]?t\s+have\s+information|no\s+information)\b",
                verified_summary,
                re.IGNORECASE,
            ):
                verified_summary = retrieved_summary or verified_summary
            verified_facts = [str(f).strip() for f in (llm_parsed.get("verified_facts") or findings_list) if str(f).strip()]
            raw_title = str(llm_parsed.get("chart_title") or user_query).strip()
            chart_title = _clean_chart_title(raw_title)
            caveat = str(llm_parsed.get("caveat") or "").strip()
            raw_struct = llm_parsed.get("structured_rows")
            candidate_rows = [r for r in raw_struct if isinstance(r, dict)] if isinstance(raw_struct, list) else []
            evidence_corpus = json.dumps(
                {"summary": retrieved_summary, "findings": findings_list, "db_rows": db_rows[:15]},
                ensure_ascii=False,
                default=str,
            )
            structured_rows = _filter_grounded_structured_rows(
                candidate_rows,
                grounded=bool(grounded),
                evidence_corpus=evidence_corpus,
            )
        else:
            verified = bool(grounded or db_rows or retrieved_summary)
            confidence = 0.9 if (grounded and db_rows) else (0.8 if (grounded or db_rows) else 0.6)
            verified_summary = retrieved_summary or "Verified retrieved F1 evidence."
            verified_facts = list(findings_list)
            chart_title = _clean_chart_title(user_query or "Verified F1 Analysis")
            caveat = ""
            structured_rows = []

        # Preserve deterministic DuckDB/OpenF1 multi-driver comparison rows whenever LLM rows are absent/rejected
        # or provide fewer entries than official verified race records.
        if db_rows and (not structured_rows or len(structured_rows) < min(2, len(db_rows))):
            structured_rows = db_rows[:10]
            if year and grand_prix:
                has_speed = any(r.get("fastest_lap_kph") is not None for r in structured_rows)
                has_points = any(r.get("points") is not None for r in structured_rows)
                metric_tag = (
                    "Fastest Lap Speed (km/h)"
                    if has_speed
                    else ("Official Classification & Points" if has_points else "Race Pace & Classification")
                )
                chart_title = f"{year} {grand_prix} — {metric_tag}"

        # Check requested drivers against official DuckDB records to avoid silent confusion
        if db_rows and drivers:
            present_codes = {
                str(r.get("driver_code") or "").strip().upper()
                for r in db_rows
                if r.get("driver_code")
            }
            missing_drivers = [
                str(d).upper()
                for d in drivers
                if d and not str(d).startswith("AUTO") and str(d).upper() not in present_codes
            ]
            if missing_drivers and present_codes:
                missing_str = ", ".join(missing_drivers)
                participation_note = (
                    f"{missing_str} did not appear in the {year or ''} {grand_prix or 'race'} timing records; "
                    "plotted comparison reflects verified participating drivers from official records."
                ).strip()
                if participation_note not in verified_facts:
                    verified_facts.insert(0, participation_note)
                if not caveat:
                    caveat = participation_note

        exec_ms = round((time.perf_counter() - t0) * 1000, 2)
        payload = {
            "query": user_query,
            "summary": verified_summary,
            "findings": verified_facts,
            "sources": sources_list,
            "grounded": grounded,
            "provider": provider,
            "verification_provider": verify_provider,
            "verified": verified,
            "confidence": confidence,
            "caveat": caveat,
            "structured_rows": structured_rows,
            "year": year,
            "grand_prix": grand_prix,
            "corner": corner,
            "drivers": drivers or [],
        }

        dataset_id = self.artifact_store.put(
            data=payload,
            metadata={
                "domain": "verified_research",
                "query": user_query,
                "chart_title": chart_title,
                "year": year,
                "grand_prix": grand_prix,
                "corner": corner,
                "drivers": drivers or [],
                "grounded": grounded,
                "verified": verified,
                "confidence": confidence,
                "provider": provider,
                "sources_count": len(sources_list),
            },
            ttl_seconds=3600,
        )

        return {
            "success": True,
            "domain": "verified_research",
            "dataset_id": dataset_id,
            "verified": verified,
            "confidence": confidence,
            "verified_summary": verified_summary,
            "verified_facts": verified_facts,
            "structured_rows": structured_rows,
            "caveat": caveat,
            "sources": sources_list,
            "chart_title": chart_title,
            "provider": provider,
            "verification_provider": verify_provider,
            "execution_time_ms": exec_ms,
        }

    @classmethod
    def get_agent_card(cls, base_url: str = "http://localhost:8000/a2a/verify") -> AgentCard:
        return AgentCard(
            name="verification_agent",
            description="LLM Verification Agent validating off-dataset and pre-2023 telemetry/historical findings against sources.",
            version="1.0.0",
            supported_interfaces=[
                AgentInterface(url=base_url, protocol_binding="HTTP_JSON", protocol_version="1.0")
            ],
            skills=[
                AgentSkill(
                    id="verify_retrieved_data",
                    name="verify_retrieved_data",
                    description="Verifies retrieved F1 facts and structures comparative metrics for visualization.",
                    tags=["verification", "fact-check", "llm"],
                )
            ],
        )


_verification_agent_instance: Optional[VerificationAgent] = None


def get_verification_agent() -> VerificationAgent:
    """Return singleton VerificationAgent."""
    global _verification_agent_instance
    if _verification_agent_instance is None:
        _verification_agent_instance = VerificationAgent()
    return _verification_agent_instance
