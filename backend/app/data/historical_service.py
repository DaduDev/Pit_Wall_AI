"""
Direct Historical DuckDB Service for PitWall AI.
Executes read-only DuckDB queries (1950–2024) directly without Retrieval or
Verification agent overhead, storing full result sets in ArtifactStore for
the Visualization Agent.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional

from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.agent.tools.historical_sql import _attempt_zero_row_correction
from backend.app.config import settings
from backend.app.data.duckdb_manager import get_duckdb_manager, validate_sql
from backend.app.llm import generate_with_failover

logger = logging.getLogger("pitwall.data.historical_service")


def normalize_historical_sql_aliases(sql: str) -> str:
    """Normalize common column aliases and Brazil/São Paulo GP filter predicates."""
    normalized = re.sub(r"\bconstructor_name\b", "constructor", sql, flags=re.IGNORECASE)
    normalized = re.sub(r"\bfinishing_position\b", "position", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\brace_year\b", "year", normalized, flags=re.IGNORECASE)

    def _build_brazil_predicate(alias: str | None) -> str:
        pfx = f"{alias}." if alias else ""
        return (
            f"(lower({pfx}grand_prix) LIKE '%brazil%' OR "
            f"lower({pfx}grand_prix) LIKE '%são paulo%' OR "
            f"lower({pfx}grand_prix) LIKE '%sao paulo%' OR "
            f"lower({pfx}circuit_country) = 'brazil')"
        )

    pattern_brazil = re.compile(
        r"(?:"
        r"(?:lower\s*\(\s*(?:(?P<a1>\w+)\.)?grand_prix\s*\)|(?:(?P<a2>\w+)\.)?grand_prix)\s+(?:i?like)\s+'%brazil[^']*%'"
        r"|"
        r"(?:lower\s*\(\s*(?:(?P<a3>\w+)\.)?grand_prix\s*\)|(?:(?P<a4>\w+)\.)?grand_prix)\s*=\s*'(?:brazilian|brazil)\s+grand\s+prix'"
        r"|"
        r"(?:lower\s*\(\s*(?:(?P<a5>\w+)\.)?circuit_country\s*\)|(?:(?P<a6>\w+)\.)?circuit_country)\s*=\s*'brazil'"
        r")",
        re.IGNORECASE,
    )
    return pattern_brazil.sub(
        lambda m: _build_brazil_predicate(
            m.group("a1") or m.group("a2") or m.group("a3") or m.group("a4") or m.group("a5") or m.group("a6")
        ),
        normalized,
    )


class DirectHistoricalService:
    """Direct DuckDB query & NL-to-SQL engine for covered 1950–2024 F1 records."""

    def __init__(self) -> None:
        self.db = get_duckdb_manager()
        self.artifact_store = get_artifact_store()
        self.last_provider: str = "gemini"

    def generate_sql_from_question(self, question: str, thinking_level: Optional[str] = None) -> str:
        """Translate a free-form historical F1 question into a read-only DuckDB SELECT/WITH query."""
        prompt = (
            "You are a DuckDB SQL generator for Formula 1 historical data (1950–2024). "
            "Available curated views:\n"
            "- v_race_results (race_id, driver_id, constructor_id, driver_name, year, round, grand_prix, "
            "  circuit, circuit_country, circuit_location, circuit_ref, driver_code, forename, surname, "
            "  constructor, grid, position, points, laps, finish_time, finish_ms, fastestLap, fastestLapTime, fastestLapSpeed, status)\n"
            "- v_qualifying (race_id, driver_id, driver_name, year, round, grand_prix, circuit, circuit_country, driver_code, constructor, position, q1, q2, q3)\n"
            "- v_pit_stops (race_id, driver_id, driver_name, year, round, grand_prix, circuit, circuit_country, driver_code, surname, constructor, stop, lap, duration, duration_ms)\n"
            "- v_driver_standings (race_id, driver_id, driver_name, year, round, grand_prix, driver_code, points, position, wins)\n"
            "- v_constructor_standings (race_id, constructor_id, year, round, grand_prix, constructor, points, position, wins)\n\n"
            "Rules:\n"
            "1. For Brazilian Grand Prix (2021+ São Paulo), use (lower(grand_prix) LIKE '%brazil%' OR lower(grand_prix) LIKE '%são paulo%' OR lower(circuit_country) = 'brazil').\n"
            "2. Always select descriptive columns: driver_name, driver_code, constructor, position, year, grand_prix, plus grid and finish_time when relevant.\n"
            "3. If asked for winning margin or gap over P2, compute ROUND((p2.finish_ms - w.finish_ms) / 1000.0, 3) AS winning_margin_s (when p2.finish_ms IS NOT NULL AND w.finish_ms IS NOT NULL).\n"
            "4. For race winners, filter position = 1.\n"
            "5. Output ONLY raw SQL starting with SELECT or WITH. No markdown code blocks, no explanations.\n"
            f"Question: {question}"
        )
        try:
            llm_res = generate_with_failover(
                prompt,
                preferred_thinking_level=thinking_level,
                ollama_timeout=150.0,
            )
            self.last_provider = llm_res.provider
            if llm_res.text:
                raw_sql = llm_res.text.strip()
                raw_sql = re.sub(r"^```(?:sql)?", "", raw_sql, flags=re.IGNORECASE).strip()
                raw_sql = re.sub(r"```$", "", raw_sql).strip()
                if raw_sql.lower().startswith(("select", "with")):
                    return raw_sql
        except Exception as e:
            logger.warning(f"NL-to-SQL generation failed cleanly: {e}")

        # Deterministic pattern fallback when cloud/local LLM is unavailable
        return self._deterministic_fallback_sql(question)

    @staticmethod
    def _deterministic_fallback_sql(question: str) -> str:
        """Rule-based SQL templates for common historical F1 questions without LLM."""
        q_lower = (question or "").lower()
        year_m = re.search(r"\b(19\d\d|20\d\d)\b", q_lower)
        year_val = int(year_m.group(1)) if year_m else None

        if any(w in q_lower for w in ["win percentage", "win rate", "win pct"]) and "monza" in q_lower:
            return (
                "SELECT driver_name, COUNT(DISTINCT race_id) AS total_starts, "
                "COUNT(DISTINCT CASE WHEN position = 1 THEN race_id END) AS wins, "
                "ROUND(COUNT(DISTINCT CASE WHEN position = 1 THEN race_id END) * 100.0 / COUNT(DISTINCT race_id), 2) AS win_percentage "
                "FROM v_race_results WHERE lower(circuit) LIKE '%monza%' "
                "AND status NOT IN ('Did not qualify', 'Did not prequalify', 'Did not start', 'Withdrew') "
                "GROUP BY driver_id, driver_name HAVING COUNT(DISTINCT race_id) >= 5 "
                "ORDER BY win_percentage DESC, wins DESC LIMIT 15"
            )

        if "verstappen" in q_lower and ("win" in q_lower or "wins" in q_lower) and not year_val:
            return (
                "SELECT year, count(*) AS wins FROM v_race_results "
                "WHERE (driver_code = 'VER' OR lower(surname) = 'verstappen') AND position = 1 "
                "GROUP BY year ORDER BY year ASC"
            )

        if "hamilton" in q_lower and "podium" in q_lower and not year_val:
            return (
                "SELECT year, count(*) AS podiums FROM v_race_results "
                "WHERE (driver_code = 'HAM' OR lower(surname) = 'hamilton') AND position <= 3 "
                "GROUP BY year ORDER BY year ASC"
            )

        gp_filter = ""
        if any(k in q_lower for k in ["brazil", "brazilian", "sao paulo", "são paulo", "interlagos"]):
            gp_filter = "(lower(grand_prix) LIKE '%brazil%' OR lower(grand_prix) LIKE '%são paulo%' OR lower(circuit_country) = 'brazil')"
        elif "monza" in q_lower or "italian" in q_lower or "italy" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%italian%' OR lower(circuit) LIKE '%monza%')"
        elif "silverstone" in q_lower or "british" in q_lower or "britain" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%british%' OR lower(circuit_country) IN ('uk', 'united kingdom'))"
        elif "spa" in q_lower or "belgian" in q_lower or "belgium" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%belgian%' OR lower(circuit_country) = 'belgium')"
        elif "monaco" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%monaco%')"
        elif "suzuka" in q_lower or "japan" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%japanese%' OR lower(circuit) LIKE '%suzuka%')"
        elif "canada" in q_lower or "canadian" in q_lower or "montreal" in q_lower:
            gp_filter = "(lower(grand_prix) LIKE '%canadian%' OR lower(circuit_country) = 'canada')"

        driver_filter = ""
        for code, name in [
            ("HAM", "hamilton"), ("VER", "verstappen"), ("LEC", "leclerc"),
            ("NOR", "norris"), ("PIA", "piastri"), ("RUS", "russell"),
            ("ALO", "alonso"), ("SAI", "sainz"), ("PER", "perez"),
            ("BOT", "bottas"), ("VET", "vettel"), ("MSC", "schumacher"),
            ("SEN", "senna"), ("PRO", "prost"),
        ]:
            if name in q_lower or f" {code.lower()} " in f" {q_lower} ":
                driver_filter = f"(driver_code = '{code}' OR lower(driver_name) LIKE '%{name}%')"
                break

        if any(w in q_lower for w in ["who won", "winner", "first place", "victory"]):
            clauses = ["position = 1"]
            if year_val:
                clauses.append(f"year = {year_val}")
            if gp_filter:
                clauses.append(gp_filter)
            return f"SELECT year, grand_prix, driver_code, driver_name, constructor, finish_time FROM v_race_results WHERE {' AND '.join(clauses)} ORDER BY year DESC, round ASC LIMIT 5"

        if any(w in q_lower for w in ["podium", "top 3", "top three"]):
            clauses = ["position <= 3"]
            if year_val:
                clauses.append(f"year = {year_val}")
            if gp_filter:
                clauses.append(gp_filter)
            return f"SELECT year, grand_prix, position, driver_code, driver_name, constructor, points FROM v_race_results WHERE {' AND '.join(clauses)} ORDER BY position ASC LIMIT 3"

        if any(w in q_lower for w in ["pole", "qualifying"]):
            clauses = ["position = 1"]
            if year_val:
                clauses.append(f"year = {year_val}")
            if gp_filter:
                clauses.append(gp_filter)
            return f"SELECT year, grand_prix, driver_code, driver_name, constructor, q3 FROM v_qualifying WHERE {' AND '.join(clauses)} ORDER BY year DESC LIMIT 5"

        if any(w in q_lower for w in ["championship", "standings", "champion", "title"]):
            y = year_val or 2024
            if "constructor" in q_lower or "team" in q_lower:
                return f"SELECT year, constructor, points, wins, position FROM v_constructor_standings WHERE year = {y} AND round = (SELECT max(round) FROM v_constructor_standings WHERE year = {y}) ORDER BY position ASC LIMIT 10"
            return f"SELECT year, driver_code, driver_name, points, wins, position FROM v_driver_standings WHERE year = {y} AND round = (SELECT max(round) FROM v_driver_standings WHERE year = {y}) ORDER BY position ASC LIMIT 10"

        if driver_filter:
            clauses = [driver_filter]
            if year_val:
                clauses.append(f"year = {year_val}")
            if gp_filter:
                clauses.append(gp_filter)
            lim = 25 if (year_val and not gp_filter) else 10
            order_clause = "ORDER BY year DESC, round ASC" if (year_val and not gp_filter) else "ORDER BY year DESC, round DESC"
            return f"SELECT year, round, grand_prix, position, points, driver_code, driver_name, constructor, finish_time FROM v_race_results WHERE {' AND '.join(clauses)} {order_clause} LIMIT {lim}"

        clauses = []
        if year_val:
            clauses.append(f"year = {year_val}")
        if gp_filter:
            clauses.append(gp_filter)
        if not clauses:
            return ""
        where_str = f"WHERE {' AND '.join(clauses)}"
        return f"SELECT year, grand_prix, position, driver_code, driver_name, constructor, points FROM v_race_results {where_str} ORDER BY year DESC, position ASC LIMIT 15"

    @staticmethod
    def _build_clean_summary(data_rows: List[Dict[str, Any]], chart_title: str = "") -> str:
        """Build a concise natural summary without internal diagnostic leakage."""
        if not data_rows:
            return "No matching historical records were found for that query."

        row0 = data_rows[0]
        if len(data_rows) == 1:
            yr = row0.get("year")
            gp = row0.get("grand_prix")
            drv = row0.get("driver_name") or row0.get("driver_code")
            con = row0.get("constructor")
            pos = row0.get("position")
            margin = row0.get("winning_margin_s") or row0.get("margin_s")
            ftime = row0.get("finish_time")

            parts: List[str] = []
            if yr and gp:
                parts.append(f"{yr} {gp}")
            elif gp:
                parts.append(str(gp))
            elif chart_title:
                parts.append(chart_title)

            if drv:
                drv_desc = f"{drv} ({con})" if con else str(drv)
                if pos == 1:
                    parts.append(f"won by {drv_desc}")
                elif pos is not None:
                    parts.append(f"{drv_desc} finished P{pos}")
                else:
                    parts.append(str(drv_desc))
            elif con:
                parts.append(str(con))

            if margin is not None:
                try:
                    parts.append(f"winning margin +{float(margin):.3f}s")
                except (TypeError, ValueError):
                    parts.append(f"winning margin {margin}")
            elif ftime:
                parts.append(f"in {ftime}")

            return " — ".join(parts) + "." if parts else "Single verified record found."

        yr = row0.get("year")
        gp = row0.get("grand_prix")
        prefix = f"{yr} {gp}: " if (yr and gp) else (f"{chart_title}: " if chart_title else "")
        top_items = []
        for r in data_rows[:3]:
            name = r.get("driver_name") or r.get("constructor") or r.get("grand_prix") or r.get("year")
            metric = None
            for k in ("fastest_lap_kph", "fastestLapSpeed", "wins", "points", "win_percentage", "podiums", "position"):
                if r.get(k) is not None:
                    metric = f"{k}: {r[k]}"
                    break
            if name:
                top_items.append(f"{name} ({metric})" if metric else str(name))
        return f"{prefix}{', '.join(top_items)} ({len(data_rows)} records)." if top_items else f"{len(data_rows)} historical records found."

    def execute_query(
        self,
        question: Optional[str] = None,
        sql: Optional[str] = None,
        chart_title: str = "",
        thinking_level: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute a direct read-only DuckDB query, apply 1x zero-row alias self-correction,
        store full rows in ArtifactStore, and return a compact summary + dataset_id.
        """
        t0 = time.perf_counter()
        raw_sql = sql
        if not raw_sql and question:
            raw_sql = self.generate_sql_from_question(question, thinking_level=thinking_level)
        if not raw_sql or not raw_sql.strip():
            return {
                "success": False,
                "domain": "historical_sql",
                "dataset_id": None,
                "columns": [],
                "sample_rows": [],
                "error": "Could not formulate a valid SQL query from that historical question.",
                "row_count": 0,
            }

        clean_sql = normalize_historical_sql_aliases(raw_sql.strip().rstrip(";"))
        try:
            validate_sql(clean_sql)
        except Exception as ve:
            return {
                "success": False,
                "domain": "historical_sql",
                "dataset_id": None,
                "columns": [],
                "sample_rows": [],
                "error": f"SQL guardrail rejection: {ve}",
                "row_count": 0,
                "trace": {"data_domain": "historical_sql", "sql": clean_sql, "error": str(ve)},
            }

        try:
            res = self.db.execute_query(clean_sql)
        except Exception as qe:
            logger.warning(f"DuckDB SQL error cleanly handled: {qe}")
            return {"success": False, "error": f"Query execution failed: {qe}", "row_count": 0}

        correction_applied = False
        if res["row_count"] == 0:
            corrected_sql = _attempt_zero_row_correction(clean_sql)
            if corrected_sql and corrected_sql != clean_sql:
                try:
                    validate_sql(corrected_sql)
                    corrected = self.db.execute_query(corrected_sql)
                    if corrected["row_count"] > 0:
                        res = corrected
                        clean_sql = corrected_sql
                        correction_applied = True
                except Exception as err:
                    logger.warning(f"Zero-row alias correction skipped: {err}")

        exec_ms = round((time.perf_counter() - t0) * 1000, 2)
        rows = res["data"]
        cols = res["columns"]
        if rows:
            first_row = rows[0]
            if not first_row.get("driver_name") and (first_row.get("forename") or first_row.get("surname")):
                for r in rows:
                    if not r.get("driver_name"):
                        r["driver_name"] = f"{r.get('forename', '')} {r.get('surname', '')}".strip()
                if "driver_name" not in cols:
                    cols = ["driver_name"] + cols

        if res["row_count"] == 0:
            return {
                "success": False,
                "domain": "historical_sql",
                "dataset_id": None,
                "row_count": 0,
                "columns": cols,
                "sample_rows": [],
                "summary": f"Query returned 0 rows: {clean_sql}",
                "error": "No matching records found in DuckDB historical dataset (1950–2024).",
                "trace": {
                    "data_domain": "historical_sql",
                    "sql": clean_sql,
                    "execution_time_ms": exec_ms,
                    "row_count": 0,
                    "dataset_id": None,
                },
            }

        dataset_id = self.artifact_store.put(
            data=rows,
            metadata={
                "domain": "historical_sql",
                "columns": cols,
                "sql": clean_sql,
                "row_count": res["row_count"],
                "chart_title": chart_title or question or "Historical F1 Query",
                "correction_applied": correction_applied,
            },
            ttl_seconds=3600,
        )

        return {
            "success": True,
            "domain": "historical_sql",
            "dataset_id": dataset_id,
            "row_count": res["row_count"],
            "columns": cols,
            "data_preview": rows[:5],
            "sample_rows": rows[:10],
            "provider": self.last_provider,
            "execution_time_ms": exec_ms,
            "summary": self._build_clean_summary(rows, chart_title=chart_title),
            "trace": {
                "data_domain": "historical_sql",
                "sql": clean_sql,
                "execution_time_ms": exec_ms,
                "row_count": res["row_count"],
                "dataset_id": dataset_id,
                "correction_applied": correction_applied,
                "provider": self.last_provider,
            },
            "error": None,
        }


_historical_service_instance: Optional[DirectHistoricalService] = None


def get_historical_service() -> DirectHistoricalService:
    """Return application-wide DirectHistoricalService singleton."""
    global _historical_service_instance
    if _historical_service_instance is None:
        _historical_service_instance = DirectHistoricalService()
    return _historical_service_instance
