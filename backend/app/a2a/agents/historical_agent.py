"""
Historical SQL Specialist Agent for PitWall AI (A2A).
Executes read-only DuckDB queries with alias resolution and 1x zero-row retry,
storing full result tables in the shared ArtifactStore and returning compact summaries.
"""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Dict, Optional

from google.adk.agents.llm_agent import LlmAgent
from a2a.types import AgentCard, AgentSkill, AgentInterface

from backend.app.config import settings
from backend.app.llm import get_active_provider_hint
from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.data.duckdb_manager import get_duckdb_manager
from backend.app.data.historical_service import (
    get_historical_service,
    normalize_historical_sql_aliases,
)

logger = logging.getLogger("pitwall.a2a.historical")


class HistoricalSQLAgent:
    """Thin A2A facade delegating historical DuckDB queries to DirectHistoricalService."""

    def __init__(self, name: str = "historical_agent"):
        self.name = name
        self.service = get_historical_service()
        self.db = get_duckdb_manager()
        self.artifact_store = get_artifact_store()
        self._last_provider: str = "gemini"
        self.adk_agent = self._build_adk_agent()

    def _build_adk_agent(self) -> LlmAgent:
        """Create ADK LlmAgent wrapper."""
        return LlmAgent(
            name=self.name,
            model=settings.GEMINI_MODEL,
            instruction=(
                "You are the PitWall AI Historical Race Engineer. Query DuckDB historical views "
                "(v_race_results, v_qualifying, v_pit_stops, v_driver_standings, v_constructor_standings) "
                "for Formula 1 statistics from 1950 to 2024. Never hallucinate statistics."
            ),
            tools=[self.execute_sql],
        )

    def _normalize_common_aliases(self, sql: str) -> str:
        """Delegate alias normalization to shared historical service."""
        return normalize_historical_sql_aliases(sql)

    def generate_sql_from_question(self, question: str, thinking_level: Optional[str] = None) -> str:
        """Delegate NL-to-SQL generation to shared DirectHistoricalService."""
        sql = self.service.generate_sql_from_question(question, thinking_level=thinking_level)
        self._last_provider = self.service.last_provider
        return sql

    def execute_sql(self, sql: str, chart_title: Optional[str] = None) -> Dict[str, Any]:
        """Delegate SQL execution to shared DirectHistoricalService."""
        res = self.service.execute_query(sql=sql, chart_title=chart_title or "")
        self._last_provider = self.service.last_provider
        return res

    def _build_clean_historical_summary(self, data_rows: list[dict[str, Any]], columns: list[str]) -> str:
        """Build a clean, user-safe factual summary from DuckDB rows without internal dataset_id/schema leaks."""
        if not data_rows:
            return "No matching historical Formula 1 records were found."

        first = data_rows[0]
        event_prefix = " ".join(
            str(x) for x in [first.get("year"), first.get("grand_prix")] if x is not None and str(x).strip()
        ).strip()

        if len(data_rows) == 1:
            parts: list[str] = []
            driver = first.get("driver_name") or first.get("driver_code")
            if driver:
                label = "Winner" if first.get("position") == 1 else "Driver"
                parts.append(f"{label}: {driver}")
            if first.get("constructor"):
                parts.append(f"Constructor: {first['constructor']}")
            if first.get("grid") is not None:
                parts.append(f"Grid: P{first['grid']}")
            if first.get("position") is not None and first.get("position") != 1:
                parts.append(f"Position: P{first['position']}")
            margin = (
                first.get("winning_margin_s")
                or first.get("margin_s")
                or first.get("gap_s")
                or first.get("winning_margin")
            )
            if margin is not None:
                try:
                    parts.append(f"Winning Margin: +{float(margin):.3f}s")
                except (TypeError, ValueError):
                    parts.append(f"Winning Margin: {margin}")
            if first.get("finish_time"):
                parts.append(f"Race Time: {first['finish_time']}")
            if first.get("points") is not None:
                parts.append(f"Points: {first['points']}")

            # Include remaining non-internal scalars if summary is still brief
            if not parts:
                for col in columns[:5]:
                    val = first.get(col)
                    if val is not None:
                        parts.append(f"{col.replace('_', ' ').title()}: {val}")

            body = " | ".join(parts)
            return f"{event_prefix} — {body}" if event_prefix else body

        # Multiple rows
        preview_items = []
        for row in data_rows[:3]:
            who = row.get("driver_name") or row.get("driver_code") or row.get("constructor")
            metric = None
            for k in ("win_percentage", "wins", "podiums", "points", "position", "finish_time"):
                if row.get(k) is not None:
                    metric = f"{k.replace('_', ' ')}: {row[k]}"
                    break
            if who and metric:
                preview_items.append(f"{who} ({metric})")
            elif who:
                preview_items.append(str(who))

        preview = ", ".join(preview_items)
        if event_prefix and preview:
            return f"{event_prefix}: {preview} ({len(data_rows)} records)."
        if preview:
            return f"Top verified records ({len(data_rows)} total): {preview}."
        return f"Verified {len(data_rows)} historical records from official DuckDB data."

    def query(self, sql_or_query: str, chart_title: Optional[str] = None) -> Dict[str, Any]:
        """Convenience query method for direct agent invocation (accepts SQL or natural language question)."""
        stripped = sql_or_query.strip()
        if stripped.lower().startswith(("select", "with")):
            res = self.execute_sql(stripped, chart_title=chart_title)
            prov = get_active_provider_hint()
            res["provider"] = prov
            if isinstance(res.get("trace"), dict):
                res["trace"]["provider"] = prov
            return res

        # Natural language question -> start with lowest supported thinking level
        generated_sql = self.generate_sql_from_question(stripped, thinking_level=None)
        res = self.execute_sql(generated_sql, chart_title=chart_title or stripped)

        # Fallback retry with MEDIUM thinking only on 0-row or SQL syntax failure
        if not res.get("success") or res.get("row_count", 0) == 0:
            retry_sql = self.generate_sql_from_question(stripped, thinking_level="MEDIUM")
            if retry_sql and retry_sql != generated_sql:
                retry_res = self.execute_sql(retry_sql, chart_title=chart_title or stripped)
                if retry_res.get("success") and retry_res.get("row_count", 0) > 0:
                    retry_res["provider"] = self._last_provider
                    if isinstance(retry_res.get("trace"), dict):
                        retry_res["trace"]["provider"] = self._last_provider
                    return retry_res

        res["provider"] = self._last_provider
        if isinstance(res.get("trace"), dict):
            res["trace"]["provider"] = self._last_provider
        return res

    @classmethod
    def get_agent_card(cls, base_url: str = "http://localhost:8000/a2a/historical") -> AgentCard:
        """Construct standard A2A AgentCard for HistoricalSQLAgent."""
        return AgentCard(
            name="historical_agent",
            description="Formula 1 Historical Statistics Agent (1950-2024+) powered by DuckDB SQL curated views.",
            version="1.0.0",
            supported_interfaces=[
                AgentInterface(url=base_url, protocol_binding="HTTP_JSON", protocol_version="1.0")
            ],
            skills=[
                AgentSkill(
                    id="execute_sql",
                    name="execute_sql",
                    description="Executes a read-only DuckDB SQL query against historical F1 views (v_race_results, v_qualifying, v_pit_stops, v_driver_standings).",
                    tags=["sql", "duckdb", "historical"],
                )
            ],
        )


_historical_agent_instance: Optional[HistoricalSQLAgent] = None


def get_historical_agent() -> HistoricalSQLAgent:
    """Get singleton HistoricalSQLAgent."""
    global _historical_agent_instance
    if _historical_agent_instance is None:
        _historical_agent_instance = HistoricalSQLAgent()
    return _historical_agent_instance
