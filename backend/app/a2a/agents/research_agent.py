"""
Research Specialist Agent for PitWall AI (A2A).
Handles:
- Off-dataset Formula 1 questions (regulations, steward decisions, driver quotes, weather, technical updates)
- Grounded web search via Google Gemini google_search grounding (when GOOGLE_API_KEY available)
- Graceful offline fallback in local Ollama mode
- Web verification of unknown corner nicknames -> turn numbers, persisting to learned_aliases.json
- Storing research sources & cards in ArtifactStore with dataset_id
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional

from google.adk.agents.llm_agent import LlmAgent
from a2a.types import AgentCard, AgentSkill, AgentInterface

from backend.app.config import settings
from backend.app.llm import (
    generate_with_failover,
    get_gemini_config,
    is_ollama_fallback_enabled,
)
from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.data.circuit_corners import get_circuit_corner_engine

logger = logging.getLogger("pitwall.a2a.research")


def sanitize_bullets(raw_items: Any) -> List[str]:
    """
    Normalize a list of bullet strings or newline-separated lines:
    splits embedded newlines, strips repeated '-', '*', '•', or '1.' prefixes,
    and drops empty/punctuation-only rows so stray blank '- ' lines never render.
    """
    if not isinstance(raw_items, (list, tuple)):
        return []
    cleaned: List[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            continue
        for subline in item.splitlines():
            s = subline.replace("\u200b", "").replace("\ufeff", "").strip()
            while s:
                next_s = re.sub(r"^(?:[-•*–—]+|\d+[.)]+)\s*", "", s).strip()
                if next_s == s:
                    break
                s = next_s
            if not s or re.fullmatch(r"[-•*–—.\s]+", s):
                continue
            cleaned.append(s)
    return cleaned


def sanitize_summary_text(text: str) -> str:
    """Remove standalone empty bullet lines ('- ', '* ') from research summary text."""
    lines = [
        line for line in (text or "").splitlines()
        if not re.fullmatch(r"\s*[-•*–—]+\s*", line)
    ]
    return "\n".join(lines).strip()


def _extract_clean_bullets(text: str) -> List[str]:
    """
    Extract bullet takeaways cleanly from markdown or plain prose, stripping leading list markers
    and dropping any empty or whitespace-only entries (prevents blank '- ' bullets).
    """
    candidate_lines: List[str] = []
    for raw_line in (text or "").splitlines():
        s = raw_line.replace("\u200b", "").replace("\ufeff", "").strip()
        if not s:
            continue
        if s.startswith(("-", "•", "*", "–", "—")) or re.match(r"^\d+[\.\)]\s+", s):
            candidate_lines.append(s)

    bullets = sanitize_bullets(candidate_lines)
    if not bullets and (text or "").strip():
        clean_prose = sanitize_summary_text(text)
        sentences = [seg.strip() for seg in re.split(r"(?<=[.!?])\s+", clean_prose) if seg.strip()]
        bullets = sanitize_bullets([s for s in sentences[:3] if len(s) > 3])

    return bullets


class ResearchAgent:
    """Specialist agent for web intelligence and corner nickname discovery."""

    def __init__(self, name: str = "research_agent", cache_dir: Optional[Path] = None):
        self.name = name
        self.artifact_store = get_artifact_store()
        self.corner_engine = get_circuit_corner_engine()
        self.seed_cache_dir = Path(getattr(settings, "RESEARCH_CACHE_DIR", Path("./data/research_cache")))
        self.cache_dir = (
            Path(cache_dir)
            if cache_dir is not None
            else settings.get_research_runtime_cache_dir()
        )
        self._explicit_cache_dir = cache_dir is not None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.warning(f"Research runtime cache mkdir skipped ({self.cache_dir}): {e}")
        cfg = get_gemini_config()
        self.api_key = cfg.get("api_key", "")
        self.has_gemini = bool(self.api_key or cfg.get("use_vertex"))
        self.adk_agent = self._build_adk_agent()

    def _build_adk_agent(self) -> LlmAgent:
        """Create ADK LlmAgent wrapper."""
        tools = [self.research_topic, self.resolve_and_learn_corner]
        return LlmAgent(
            name=self.name,
            model=settings.GEMINI_MODEL if self.has_gemini else f"ollama_chat/{settings.OLLAMA_MODEL}",
            instruction=(
                "You are the PitWall AI Research Engineer. Search live web sources for off-dataset F1 inquiries "
                "such as regulations, driver quotes, weather forecasts, technical upgrades, and track corner designations. "
                "Always provide source citations."
            ),
            tools=tools,
        )

    def _cache_path_for_query(self, query: str, base_dir: Optional[Path] = None) -> Path:
        norm = re.sub(r"\s+", " ", query.strip().lower())
        key = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        return (base_dir or self.cache_dir) / f"{key}.json"

    def _read_research_cache(self, query: str) -> Optional[Dict[str, Any]]:
        """Read runtime research cache first, falling back to seeded ./data/research_cache/."""
        candidates = [self._cache_path_for_query(query, self.cache_dir)]
        if not self._explicit_cache_dir and self.seed_cache_dir != self.cache_dir:
            candidates.append(self._cache_path_for_query(query, self.seed_cache_dir))

        for path in candidates:
            if not path.exists():
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("grounded") is True and data.get("sources"):
                    return data
            except Exception as e:
                logger.warning(f"Failed reading research cache {path}: {e}")
        return None

    def _write_research_cache(self, query: str, payload: Dict[str, Any]) -> None:
        if not payload.get("grounded") or not payload.get("sources"):
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._cache_path_for_query(query, self.cache_dir)
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            tmp.replace(path)
        except Exception as e:
            logger.warning(f"Failed writing research cache ({self.cache_dir}): {e}")

    def research_topic(self, query: str) -> Dict[str, Any]:
        """
        Execute web research on an F1 topic in strict priority order:
        1) Persistent Disk Cache (./data/research_cache/) for previously grounded queries (0 API calls)
        2) Gemini + Google Search Grounding (saves grounded results to disk cache)
        3) Local Ollama Fallback (qwen3.5:4b) on 429 / network error (grounded=False, provider='ollama_fallback')
        4) Clean fallback notice if Ollama is also unreachable (zero raw tracebacks/JSON leaks).
        """
        t_start = time.perf_counter()

        sources: List[Dict[str, str]] = []
        findings: List[str] = []
        summary = ""
        is_grounded = False
        provider = "gemini"

        # Step 1: Persistent Disk Cache (0 API quota spent)
        cached = self._read_research_cache(query)
        if cached:
            summary = sanitize_summary_text(cached.get("summary", ""))
            findings = sanitize_bullets(cached.get("findings", []))
            if not findings:
                findings = _extract_clean_bullets(summary)
            sources = cached.get("sources", [])
            is_grounded = True
            provider = "cache"
        else:
            # Step 2 -> Step 3 -> Step 4 via Unified Failover Client
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            prompt = (
                f"Current Date (UTC): {today_str}\n"
                f"Formula 1 research question: {query}\n"
                "Rules:\n"
                "- Use live grounded search results up to the current date above for 2025/2026+ Grand Prix results.\n"
                "- Never assume a Grand Prix before the current date hasn't happened yet based on an outdated cutoff.\n"
                "- Reply concisely (max 120 words): 1-2 short summary sentences followed by "
                "2-3 brief factual bullet points formatted as '- fact'."
            )
            llm_res = generate_with_failover(
                prompt,
                use_google_search=True,
                ollama_timeout=150.0,
            )

            if llm_res.provider == "gemini" and llm_res.text:
                summary = sanitize_summary_text(llm_res.text)
                sources = llm_res.sources
                is_grounded = bool(llm_res.grounded and sources)
                findings = _extract_clean_bullets(summary)
                provider = "gemini"
                if is_grounded and sources:
                    self._write_research_cache(
                        query,
                        {
                            "query": query,
                            "summary": summary,
                            "findings": findings,
                            "sources": sources,
                            "grounded": True,
                            "cached_at": time.time(),
                        },
                    )
            elif llm_res.text:
                # Step 3: Cloud (Groq / OpenRouter) or Local Ollama Fallback succeeded (no live search)
                raw_fallback_text = sanitize_summary_text(llm_res.text)
                year_m = re.search(r"\b(202[5-9]|203\d)\b", query or "")
                stale_cutoff_claim = bool(
                    re.search(
                        r"\b(?:hasn['’]?t\s+happened|has\s+not\s+happened|hasn['’]?t\s+occurred|has\s+not\s+occurred|"
                        r"has\s+not\s+yet\s+taken\s+place|future\s+event|future\s+race|"
                        r"don['’]?t\s+have\s+(?:the\s+)?information|do\s+not\s+have\s+(?:the\s+)?information|"
                        r"cannot\s+(?:say|predict|confirm)\s+who)\b",
                        raw_fallback_text,
                        re.IGNORECASE,
                    )
                )
                if year_m and stale_cutoff_claim:
                    summary = (
                        f"Live web search is temporarily rate-limited to verify recent {year_m.group(1)} details for '{query}'. "
                        "Please retry shortly for live grounded coverage."
                    )
                    findings = [
                        f"Live web grounding is temporarily rate-limited for {year_m.group(1)} coverage.",
                        "Please retry in a moment to fetch verified latest race sources.",
                    ]
                else:
                    summary = raw_fallback_text
                    findings = _extract_clean_bullets(summary)
                sources = []
                is_grounded = False
                provider = llm_res.provider or "ollama_fallback"
            else:
                # Step 4: All enabled providers are unreachable -> clean user notice
                ollama_on = is_ollama_fallback_enabled()
                summary = (
                    f"Live web search and fallback models are temporarily unavailable for '{query}'. "
                    + (
                        "Please retry shortly or ensure local Ollama is running."
                        if ollama_on
                        else "Please retry shortly."
                    )
                )
                findings = [
                    "Live web grounding is temporarily rate-limited or offline.",
                    (
                        "Cloud and local Ollama fallback models could not be reached at this moment."
                        if ollama_on
                        else "Configured fallback providers could not be reached at this moment."
                    ),
                ]
                sources = []
                is_grounded = False
                provider = llm_res.provider or ("ollama_fallback" if ollama_on else "gemini")

        exec_time = round((time.perf_counter() - t_start) * 1000, 2)

        # Store research payload in ArtifactStore
        dataset_metadata = {
            "domain": "research",
            "query": query,
            "sources_count": len(sources),
            "grounded": is_grounded,
            "provider": provider,
        }
        dataset_id = self.artifact_store.put(
            data={
                "query": query,
                "summary": summary,
                "findings": findings,
                "sources": sources,
                "grounded": is_grounded,
                "provider": provider,
            },
            metadata=dataset_metadata,
            ttl_seconds=3600,
        )

        web_card = {
            "topic": query,
            "summary": summary,
            "key_findings": findings,
            "sources": sources,
            "grounded": is_grounded,
            "provider": provider,
            "confidence": 0.95 if is_grounded else 0.70,
        }

        return {
            "success": True,
            "domain": "research",
            "dataset_id": dataset_id,
            "summary": summary,
            "web_card": web_card,
            "sources": sources,
            "grounded": is_grounded,
            "provider": provider,
            "execution_time_ms": exec_time,
            "trace": {
                "data_domain": "research",
                "query": query,
                "sources_count": len(sources),
                "provider": provider,
                "grounding_provider": (
                    "cache"
                    if provider == "cache"
                    else ("gemini_google_search" if is_grounded else provider)
                ),
            },
        }

    def _gather_duckdb_context(
        self,
        year: Optional[int] = None,
        grand_prix: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Gather factual qualifying/fastest-lap context from DuckDB (1950–2024) when available."""
        if not year or year > 2024 or not grand_prix:
            return []
        try:
            from backend.app.data.duckdb_manager import get_duckdb_manager

            db = get_duckdb_manager()
            gp_clean = re.sub(r"[^a-z0-9\s\-]", "", grand_prix.strip().lower()).strip()
            if any(b in gp_clean for b in ("brazil", "interlagos", "sao paulo", "são paulo")):
                gp_filter = (
                    "(lower(grand_prix) LIKE '%brazil%' OR lower(grand_prix) LIKE '%são paulo%' "
                    "OR lower(circuit_country) = 'brazil' OR lower(circuit_ref) = 'interlagos')"
                )
            else:
                gp_filter = (
                    f"(lower(grand_prix) LIKE '%{gp_clean}%' OR lower(circuit) LIKE '%{gp_clean}%' "
                    f"OR lower(circuit_country) LIKE '%{gp_clean}%' OR lower(circuit_location) LIKE '%{gp_clean}%' "
                    f"OR lower(circuit_ref) LIKE '%{gp_clean}%')"
                )
            sql = (
                "SELECT year, round, grand_prix, position, driver_name, driver_code, constructor, "
                "fastestLapTime AS fastest_lap, fastestLapSpeed AS fastest_lap_kph, finish_time, grid, points "
                f"FROM v_race_results WHERE year = {int(year)} AND {gp_filter} "
                "ORDER BY fastestLapSpeed DESC NULLS LAST, position ASC LIMIT 10"
            )
            res = db.execute_query(sql)
            return res.get("data") or []
        except Exception as e:
            logger.debug(f"DuckDB context lookup skipped: {e}")
            return []

    def _gather_openf1_results_context(
        self,
        query: str,
        *,
        year: Optional[int] = None,
        grand_prix: Optional[str] = None,
        drivers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Gather official 2023–present race/qualifying/standings rows from OpenF1 when available."""
        q_lower = (query or "").lower()
        eff_year = year
        if eff_year is None:
            m_yr = re.search(r"\b(202[3-9])\b", q_lower)
            if m_yr:
                eff_year = int(m_yr.group(1))
        if not eff_year or eff_year < 2023:
            return {}

        # Skip pure conceptual/incident/regulation/corner questions where OpenF1 classification isn't the primary ask
        is_incident_or_rules = any(
            w in q_lower
            for w in (
                "incident", "crash", "collision", "penalty", "steward", "regulation", "rule",
                "technical directive", "weather", "quote", "porpoising", "drs", "corner", "turn ",
            )
        )
        is_results_or_standings = any(
            w in q_lower
            for w in (
                "won", "winner", "winners", "win", "podium", "standings", "championship",
                "champion", "pole", "qualifying", "result", "results", "performance", "finish",
                "finished", "points", "classification", "sprint",
            )
        )
        if is_incident_or_rules and not is_results_or_standings:
            return {}

        eff_gp = grand_prix
        if not eff_gp:
            from backend.app.a2a.agents.routing_agent import get_routing_agent

            eff_gp, _ = get_routing_agent().extract_circuit_and_key(query or "", year=eff_year)

        eff_drivers = [str(d).upper() for d in (drivers or []) if d and not str(d).startswith("AUTO")]
        if not eff_drivers:
            from backend.app.a2a.agents.routing_agent import get_routing_agent

            eff_drivers = get_routing_agent().extract_drivers_in_order(q_lower)

        s_type = "Race"
        if any(w in q_lower for w in ("qualifying", "pole", "quali")):
            s_type = "Qualifying"
        elif "sprint" in q_lower:
            s_type = "Sprint"

        is_standings = any(w in q_lower for w in ("standings", "championship", "champion", "title"))

        try:
            from backend.app.data.openf1_client import get_openf1_client

            res = get_openf1_client().fetch_session_classification(
                year=int(eff_year),
                grand_prix=eff_gp,
                session_type=s_type,
                drivers=eff_drivers,
                standings_only=is_standings,
            )
            return res if res.get("success") and res.get("rows") else {}
        except Exception as e:
            logger.debug(f"OpenF1 classification context lookup skipped: {e}")
            return {}

    def retrieve_f1_evidence(
        self,
        query: str,
        year: Optional[int] = None,
        grand_prix: Optional[str] = None,
        corner: Optional[str] = None,
        drivers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Agent 1 (Retrieval Agent) entry point for uncovered telemetry/eras (1950–2022 or missing sessions/years).
        Gathers verified OpenF1 classifications for 2023+ (including 2025/2026+) plus grounded web search & DuckDB context.
        """
        openf1_ctx = self._gather_openf1_results_context(
            query, year=year, grand_prix=grand_prix, drivers=drivers
        )
        duckdb_rows = self._gather_duckdb_context(year=year, grand_prix=grand_prix)

        if openf1_ctx and not corner:
            of1_rows = openf1_ctx.get("rows") or []
            of1_summary = openf1_ctx.get("summary") or ""
            of1_sources = openf1_ctx.get("sources") or []
            bullets: List[str] = []
            for r in of1_rows[:3]:
                pos = r.get("position")
                drv = r.get("driver_name") or r.get("driver_code")
                team = r.get("constructor")
                gp_label = r.get("grand_prix") or ""
                ftime = r.get("finish_time") or ""
                pts = r.get("points")
                pos_txt = f"P{pos}" if pos is not None else ""
                bits = [b for b in (pos_txt, drv, f"({team})" if team else "", gp_label, ftime, f"{pts} pts" if pts is not None else "") if b]
                if bits:
                    bullets.append(" ".join(bits))

            dataset_id = self.artifact_store.put(
                data={
                    "query": query,
                    "summary": of1_summary,
                    "findings": bullets,
                    "sources": of1_sources,
                    "grounded": True,
                    "provider": "openf1",
                },
                metadata={
                    "domain": "research",
                    "query": query,
                    "sources_count": len(of1_sources),
                    "grounded": True,
                    "provider": "openf1",
                },
                ttl_seconds=3600,
            )
            return {
                "success": True,
                "query": query,
                "year": year,
                "grand_prix": grand_prix,
                "corner": corner,
                "drivers": drivers or [],
                "summary": of1_summary,
                "findings": bullets,
                "sources": of1_sources,
                "duckdb_rows": of1_rows,
                "grounded": True,
                "provider": "openf1",
                "retrieval_dataset_id": dataset_id,
            }

        web_res = self.research_topic(query)
        web_card = web_res.get("web_card") or {}
        combined_rows = duckdb_rows or (openf1_ctx.get("rows") if openf1_ctx else []) or []
        return {
            "success": bool(web_res.get("success")),
            "query": query,
            "year": year,
            "grand_prix": grand_prix,
            "corner": corner,
            "drivers": drivers or [],
            "summary": web_res.get("summary", ""),
            "findings": web_card.get("key_findings", []),
            "sources": web_res.get("sources", []),
            "duckdb_rows": combined_rows,
            "grounded": bool(web_res.get("grounded")),
            "provider": web_res.get("provider", "gemini"),
            "retrieval_dataset_id": web_res.get("dataset_id"),
        }

    def resolve_and_learn_corner(self, circuit: str, corner_query: str, year: int = 2024) -> Dict[str, Any]:
        """
        Research an unknown corner nickname, determine its official turn number,
        verify against MultiViewer geometry, and save to learned_aliases.json.
        """
        circuit_info = self.corner_engine.get_circuit_info(circuit, year=year)
        circuit_slug = circuit_info["slug"] if circuit_info else circuit.lower().replace(" ", "_")
        circuit_key = circuit_info["key"] if circuit_info else 0

        # Ask targeted query
        search_prompt = (
            f"What official Turn number is the corner called '{corner_query}' at the Formula 1 circuit "
            f"'{circuit_info['name'] if circuit_info else circuit}'? Reply with just the number or 'Turn X'."
        )
        research_res = self.research_topic(search_prompt)
        text = research_res.get("summary", "")

        turn_match = re.search(r"(?:turn|corner|curva|t)\s*(\d+)", text, re.IGNORECASE)
        if not turn_match:
            turn_match = re.search(r"\b(\d{1,2})\b", text)

        if turn_match:
            candidate_turn = int(turn_match.group(1))
            # Verify candidate turn against MultiViewer circuit geometry
            coords = self.corner_engine.get_corner_coordinates(circuit_key, candidate_turn)
            if coords:
                # Successfully verified! Learn alias
                self.corner_engine.learn_alias(
                    circuit_slug=circuit_slug,
                    nickname=corner_query,
                    turn_number=candidate_turn,
                    distance_m=float(coords.get("length", 0.0) / 10.0) if coords.get("length") else 0.0,
                    source="web_verified",
                )
                return {
                    "success": True,
                    "verified": True,
                    "circuit": circuit_slug,
                    "corner_nickname": corner_query,
                    "turn_number": candidate_turn,
                    "coordinates": coords,
                    "message": f"Successfully verified '{corner_query}' as Turn {candidate_turn} at {circuit_slug} and updated learned aliases.",
                }

        return {
            "success": False,
            "verified": False,
            "circuit": circuit_slug,
            "corner_nickname": corner_query,
            "message": f"Could not definitively verify Turn number for corner '{corner_query}' at {circuit_slug}.",
        }

    @classmethod
    def get_agent_card(cls, base_url: str = "http://localhost:8000/a2a/research") -> AgentCard:
        """Construct standard A2A AgentCard for ResearchAgent."""
        return AgentCard(
            name="research_agent",
            description="Formula 1 Web Research & Grounding Agent powered by Google Gemini Search Grounding.",
            version="1.0.0",
            supported_interfaces=[
                AgentInterface(url=base_url, protocol_binding="HTTP_JSON", protocol_version="1.0")
            ],
            skills=[
                AgentSkill(
                    id="research_topic",
                    name="research_topic",
                    description="Performs grounded web search for off-dataset F1 inquiries (regulations, driver quotes, weather, technical upgrades).",
                    tags=["research", "web", "regulations", "news"],
                ),
                AgentSkill(
                    id="resolve_and_learn_corner",
                    name="resolve_and_learn_corner",
                    description="Researches and verifies an unknown track corner nickname against MultiViewer geometry.",
                    tags=["circuit", "corners", "verification"],
                ),
            ],
        )


_research_agent_instance: Optional[ResearchAgent] = None


def get_research_agent() -> ResearchAgent:
    """Get singleton ResearchAgent."""
    global _research_agent_instance
    if _research_agent_instance is None:
        _research_agent_instance = ResearchAgent()
    return _research_agent_instance
