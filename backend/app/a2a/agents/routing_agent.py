"""
Intent & Routing Specialist Agent (`RoutingAgent`) for PitWall AI (A2A).

Sits at the entry of every user chat turn to:
1. Respond naturally to conversational greetings / help prompts without running SQL or charts.
2. Politely decline non-F1 (off-topic) requests and point users to general web chatbots.
3. Check standalone query cache hits and extract user/data constraints (year, circuit, drivers, corner, chart format).
4. Route F1 queries cleanly to Direct DuckDB (`1950–2024`), Direct OpenF1 (`2023+`),
   the Gap-Filling Agent Pipeline (`RetrievalAgent -> VerificationAgent`), or clarification.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, Field

from a2a.types import AgentCard, AgentInterface, AgentSkill

from backend.app.cache import get_query_cache, normalize_query_key
from backend.app.charts.historical_charts import detect_requested_chart_format
from backend.app.data.circuit_corners import get_circuit_corner_engine
from backend.app.llm import generate_with_failover

logger = logging.getLogger("pitwall.a2a.routing")

# Shared circuit alias table used by both RoutingAgent and Orchestrator
ORCHESTRATOR_CIRCUIT_MAP: Dict[str, Tuple[str, str]] = {
    "montreal": ("Montreal", "montreal"),
    "canada": ("Montreal", "montreal"),
    "canadian": ("Montreal", "montreal"),
    "gilles villeneuve": ("Montreal", "montreal"),
    "silverstone": ("Silverstone", "silverstone"),
    "british": ("Silverstone", "silverstone"),
    "britain": ("Silverstone", "silverstone"),
    "great britain": ("Silverstone", "silverstone"),
    "suzuka": ("Suzuka", "suzuka"),
    "japan": ("Suzuka", "suzuka"),
    "japanese": ("Suzuka", "suzuka"),
    "monza": ("Monza", "monza"),
    "italian": ("Monza", "monza"),
    "italy": ("Monza", "monza"),
    "spa-francorchamps": ("Spa-Francorchamps", "spa"),
    "spa": ("Spa-Francorchamps", "spa"),
    "belgium": ("Spa-Francorchamps", "spa"),
    "belgian": ("Spa-Francorchamps", "spa"),
    "bahrain": ("Sakhir", "sakhir"),
    "sakhir": ("Sakhir", "sakhir"),
    "jeddah": ("Jeddah", "jeddah"),
    "saudi": ("Jeddah", "jeddah"),
    "melbourne": ("Melbourne", "melbourne"),
    "australia": ("Melbourne", "melbourne"),
    "australian": ("Melbourne", "melbourne"),
    "albert park": ("Melbourne", "melbourne"),
    "monaco": ("Monte Carlo", "monaco"),
    "monte carlo": ("Monte Carlo", "monaco"),
    "zandvoort": ("Zandvoort", "zandvoort"),
    "dutch": ("Zandvoort", "zandvoort"),
    "netherlands": ("Zandvoort", "zandvoort"),
    "singapore": ("Singapore", "singapore"),
    "marina bay": ("Singapore", "singapore"),
    "austin": ("Austin", "austin"),
    "cota": ("Austin", "austin"),
    "usa": ("Austin", "austin"),
    "united states": ("Austin", "austin"),
    "las vegas": ("Las Vegas", "las_vegas"),
    "miami": ("Miami", "miami"),
    "imola": ("Imola", "imola"),
    "emilia romagna": ("Imola", "imola"),
    "barcelona": ("Barcelona", "barcelona"),
    "spain": ("Barcelona", "barcelona"),
    "spanish": ("Barcelona", "barcelona"),
    "catalunya": ("Barcelona", "barcelona"),
    "spielberg": ("Spielberg", "spielberg"),
    "austria": ("Spielberg", "spielberg"),
    "austrian": ("Spielberg", "spielberg"),
    "red bull ring": ("Spielberg", "spielberg"),
    "budapest": ("Budapest", "budapest"),
    "hungary": ("Budapest", "budapest"),
    "hungarian": ("Budapest", "budapest"),
    "hungaroring": ("Budapest", "budapest"),
    "baku": ("Baku", "baku"),
    "azerbaijan": ("Baku", "baku"),
    "mexico": ("Mexico City", "mexico"),
    "mexican": ("Mexico City", "mexico"),
    "brazil": ("Interlagos", "interlagos"),
    "brazilian": ("Interlagos", "interlagos"),
    "interlagos": ("Interlagos", "interlagos"),
    "sao paulo": ("Interlagos", "interlagos"),
    "são paulo": ("Interlagos", "interlagos"),
    "lusail": ("Lusail", "lusail"),
    "qatar": ("Lusail", "lusail"),
    "abu dhabi": ("Yas Marina", "yas_marina"),
    "yas marina": ("Yas Marina", "yas_marina"),
    "shanghai": ("Shanghai", "shanghai"),
    "china": ("Shanghai", "shanghai"),
    "chinese": ("Shanghai", "shanghai"),
}

KNOWN_DRIVERS: Dict[str, str] = {
    "verstappen": "VER", "ver": "VER", "max": "VER",
    "norris": "NOR", "nor": "NOR", "lando": "NOR",
    "hamilton": "HAM", "ham": "HAM", "lewis": "HAM",
    "leclerc": "LEC", "lec": "LEC", "charles": "LEC",
    "piastri": "PIA", "pia": "PIA", "oscar": "PIA",
    "alonso": "ALO", "alo": "ALO", "fernando": "ALO",
    "sainz": "SAI", "sai": "SAI", "carlos": "SAI",
    "russell": "RUS", "rus": "RUS", "george": "RUS",
    "perez": "PER", "per": "PER", "checo": "PER",
    "antonelli": "ANT", "kimi antonelli": "ANT", "ant": "ANT",
    "bearman": "BEA", "oliver bearman": "BEA", "bea": "BEA",
    "hadjar": "HAD", "isack hadjar": "HAD", "had": "HAD",
    "bortoleto": "BOR", "gabriel bortoleto": "BOR", "bor": "BOR",
    "lawson": "LAW", "liam lawson": "LAW", "law": "LAW",
    "doohan": "DOO", "jack doohan": "DOO", "doo": "DOO",
    "colapinto": "COL", "franco colapinto": "COL", "col": "COL",
    "tsunoda": "TSU", "yuki tsunoda": "TSU", "tsu": "TSU",
    "albon": "ALB", "alex albon": "ALB", "alb": "ALB",
    "gasly": "GAS", "pierre gasly": "GAS", "gas": "GAS",
    "ocon": "OCO", "esteban ocon": "OCO", "oco": "OCO",
    "stroll": "STR", "lance stroll": "STR", "str": "STR",
    "hulkenberg": "HUL", "nico hulkenberg": "HUL", "hul": "HUL",
    "bottas": "BOT", "valtteri bottas": "BOT", "bot": "BOT",
    "zhou": "ZHO", "zho": "ZHO",
    "magnussen": "MAG", "kevin magnussen": "MAG", "mag": "MAG",
    "ricciardo": "RIC", "daniel ricciardo": "RIC", "ric": "RIC",
    "vettel": "VET", "sebastian vettel": "VET", "vet": "VET",
    "raikkonen": "RAI", "kimi raikkonen": "RAI", "rai": "RAI",
    "rosberg": "ROS", "nico rosberg": "ROS", "ros": "ROS",
    "button": "BUT", "jenson button": "BUT", "but": "BUT",
    "massa": "MAS", "felipe massa": "MAS", "mas": "MAS",
    "webber": "WEB", "mark webber": "WEB",
    "barrichello": "BAR", "rubens barrichello": "BAR",
    "coulthard": "COU", "david coulthard": "COU",
    "hakkinen": "HAK", "mika hakkinen": "HAK",
    "schumacher": "MSC", "michael schumacher": "MSC", "msc": "MSC",
    "senna": "SEN", "ayrton senna": "SEN", "sen": "SEN",
    "prost": "PRO", "alain prost": "PRO", "pro": "PRO",
    "mansell": "MAN", "nigel mansell": "MAN",
    "piquet": "PIQ", "nelson piquet": "PIQ",
    "lauda": "LAU", "niki lauda": "LAU",
}

_GREETING_EXACT_PATTERNS = re.compile(
    r"^(?:"
    r"hi+|hello+|hey+|heya|yo|sup|howdy|greetings|"
    r"good\s+(?:morning|afternoon|evening|night)|"
    r"how\s+are\s+(?:you|u)(?:\s+doing)?|"
    r"what(?:'s|\s+is)\s+up|"
    r"thanks(?:\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|thx|ty|"
    r"bye|goodbye|see\s+you(?:\s+soon)?|cya|"
    r"ok(?:ay)?|cool|nice|great|awesome|"
    r"who\s+are\s+you|what\s+are\s+you|"
    r"what\s+can\s+you\s+do|how\s+can\s+you\s+help|help(?:\s+me)?|ping|test"
    r")[\s!.,?]*$",
    re.IGNORECASE,
)

_GREETING_PREFIX_PATTERN = re.compile(
    r"^(?:hi+|hello+|hey+|good\s+(?:morning|afternoon|evening))\s*(?:pitwall|engineer|ai|there|bot|team)?[\s!.,?]*$",
    re.IGNORECASE,
)

_RESEARCH_KEYWORDS = (
    "incident", "what happened", "crash", "collision", "penalty", "penalties",
    "steward", "stewarding", "investigation", "regulation", "regulations",
    "rule change", "budget cap", "technical directive", "engine rules", "engine regulation",
    "why was", "why did", "protest", "disqualified", "disqualification",
    "undercut", "overcut", "drs", "porpoising", "ground effect", "sprint format",
)

_F1_DOMAIN_TERMS = {
    "formula", "grand", "prix", "driver", "drivers", "constructor", "constructors",
    "championship", "standings", "qualifying", "pole", "sprint", "podium", "podiums",
    "telemetry", "sector", "sectors", "apex", "braking", "throttle", "gear", "rpm", "drs",
    "tyre", "tyres", "tire", "tires", "stint", "stints", "degradation", "deg",
    "pit", "stop", "stops", "fastest", "overtake", "steward", "stewards", "penalty",
    "fia", "red bull", "ferrari", "mercedes", "mclaren", "aston martin", "williams",
    "alpine", "haas", "sauber", "rb", "alphatauri", "toro rosso", "renault", "lotus", "brawn",
}

_OFF_TOPIC_KEYWORDS = (
    "recipe", "pasta", "pizza", "cook", "cooking", "bake", "calories",
    "python", "javascript", "typescript", "react component", "html", "css", "leetcode",
    "fifa", "world cup", "champions league", "premier league", "nba", "nfl", "cricket", "ipl", "tennis",
    "stock market", "bitcoin", "crypto", "ethereum", "weather", "forecast",
    "poem", "essay", "homework", "calculus", "integral", "derivative",
    "capital of", "prime minister", "president", "movie", "lyrics", "song", "joke",
)

DEFAULT_OFF_TOPIC_REPLY = (
    "We only talk about **Formula 1** here on the PitWall! "
    "I'm dedicated strictly to F1 race statistics, championship history, car telemetry, and strategy. "
    "For topics outside Formula 1, please try a general web chatbot instead — or ask me anything about F1 (e.g., race winners since 1950 or 2023+ corner telemetry)!"
)

DEFAULT_CLARIFY_REPLY = (
    "Could you please specify your Formula 1 request? "
    "For car telemetry comparisons (2023–present), include drivers, a corner or full lap, and a circuit "
    "(e.g., *'Compare Verstappen and Norris through Copse at 2024 Silverstone'*). "
    "For historical race data (1950–2024+), specify a season, Grand Prix, or driver."
)


class RouteConstraints(BaseModel):
    """Structured domain constraints extracted from user prompt and session state."""

    year: Optional[int] = None
    grand_prix: Optional[str] = None
    circuit_key: Optional[str] = None
    drivers: List[str] = Field(default_factory=list)
    corner: Optional[str] = None
    session_type: Optional[str] = None
    requested_format: str = "auto"


class RouteDecision(BaseModel):
    """Typed decision returned by RoutingAgent."""

    route: Literal[
        "greeting",
        "off_topic",
        "conversational_followup",
        "cache",
        "direct_historical",
        "direct_telemetry",
        "agent_gap_pipeline",
        "clarify",
    ]
    telemetry_mode: Optional[Literal["corner", "full_lap", "tyre_stints"]] = None
    classifier_tier: Literal["deterministic", "llm", "cache"] = "deterministic"
    is_f1_related: bool = True
    confidence: float = 0.95
    reason: str = ""
    conversational_reply: Optional[str] = None
    cache_key: Optional[str] = None
    constraints: RouteConstraints = Field(default_factory=RouteConstraints)


def _extract_json_dict(text: str) -> Optional[Dict[str, Any]]:
    """Safely parse a JSON object out of LLM output."""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


class RoutingAgent:
    """Hybrid deterministic + LLM intent and constraint router for PitWall AI."""

    _MODERN_DRIVERS_CACHE: Optional[Dict[str, str]] = None

    def __init__(self, name: str = "routing_agent") -> None:
        self.name = name

    def get_known_drivers_map(self) -> Dict[str, str]:
        """Return driver surname/code lookup merged dynamically from DuckDB (2018+ codes + legends)."""
        cls = type(self)
        if cls._MODERN_DRIVERS_CACHE is not None:
            return cls._MODERN_DRIVERS_CACHE
        merged = dict(KNOWN_DRIVERS)
        try:
            from backend.app.data.duckdb_manager import get_duckdb_manager

            rows = (
                get_duckdb_manager()
                .get_connection()
                .execute(
                    """
                    SELECT DISTINCT d.surname, d.code
                    FROM drivers d
                    JOIN results res ON d.driverId = res.driverId
                    JOIN races r ON res.raceId = r.raceId
                    WHERE r.year >= 2018 AND d.code IS NOT NULL AND d.surname IS NOT NULL
                    """
                )
                .fetchall()
            )
            stop_codes = {"for", "and", "the", "are", "was", "who", "can", "per", "gas", "law", "fit", "ait", "ant"}
            for surname, code in rows:
                c_up = str(code).strip().upper()
                s_low = str(surname).strip().lower()
                if c_up and len(s_low) >= 4:
                    merged.setdefault(s_low, c_up)
                if len(c_up) == 3 and c_up.lower() not in stop_codes:
                    merged.setdefault(c_up.lower(), c_up)
        except Exception:
            pass
        cls._MODERN_DRIVERS_CACHE = merged
        return merged

    def extract_drivers_in_order(self, q_lower: str) -> List[str]:
        """Extract FIA 3-letter driver codes in order of appearance."""
        hits: List[Tuple[int, str]] = []
        for name, code in self.get_known_drivers_map().items():
            m = re.search(rf"\b{re.escape(name)}\b", q_lower)
            if m:
                hits.append((m.start(), code))
        hits.sort(key=lambda item: item[0])
        ordered: List[str] = []
        for _, code in hits:
            if code not in ordered:
                ordered.append(code)
        return ordered

    def extract_circuit_and_key(
        self,
        query: str,
        *,
        session_entities: Optional[Dict[str, Any]] = None,
        year: Optional[int] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Extract Grand Prix & circuit slug dynamically without defaulting blindly when absent."""
        q = query.lower()

        for alias in sorted(ORCHESTRATOR_CIRCUIT_MAP.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(alias)}\b", q):
                return ORCHESTRATOR_CIRCUIT_MAP[alias]

        try:
            from backend.app.data.entity_resolver import EntityResolver

            for circ in EntityResolver()._ensure_circuits_loaded():
                for field in ("location", "country", "circuitRef"):
                    val = str(circ.get(field) or "").strip().lower()
                    if len(val) >= 4 and re.search(rf"\b{re.escape(val)}\b", q):
                        label = str(circ.get("location") or circ.get("name") or val.title())
                        slug = str(circ.get("circuitRef") or val.replace(" ", "_"))
                        return label, slug
        except Exception:
            pass

        m_explicit = re.search(
            r"\b(?:of|at|in)\s+([a-z][a-z\s\-]{2,24}?)(?=\s+(?:gp|grand\s+prix|in\s+\d{4}|during|\d{4})\b|\?|$)",
            q,
        )
        explicit_place = m_explicit.group(1).strip() if m_explicit else ""
        non_circuit_words = {
            "the", "turn", "corner", "lap", "qualifying", "race", "sprint",
            "season", "practice", "fp1", "fp2", "fp3", "q1", "q2", "q3", "f1", "formula 1",
        }
        if explicit_place and explicit_place not in non_circuit_words and explicit_place not in self.get_known_drivers_map():
            info = get_circuit_corner_engine().get_circuit_info(explicit_place, year=year)
            if info:
                return str(info["name"]), str(info["slug"])
            if any(w in q for w in [" gp", "grand prix", "circuit", "autodromo", "autódromo"]) or re.search(r"\bof\s+[a-z]", q):
                return explicit_place.title(), re.sub(r"[^a-z0-9]+", "_", explicit_place).strip("_")

        has_gp_mention = any(w in q for w in [" gp", "grand prix", "circuit", "autodromo", "autódromo"])
        if not has_gp_mention and session_entities and session_entities.get("grand_prix"):
            gp = str(session_entities["grand_prix"])
            ckey = str(session_entities.get("circuit_key") or gp.lower())
            return gp, ckey

        return None, None

    def _has_f1_signal(
        self,
        q_lower: str,
        *,
        drivers: List[str],
        circuit_name: Optional[str],
        corner_found: Optional[str],
    ) -> bool:
        """Return True if the prompt mentions F1 drivers, circuits, corners, or motorsport terminology."""
        if drivers or circuit_name or corner_found:
            return True
        if re.search(r"(?<!non[\s-])\b(?:f1|gp)\b", q_lower):
            return True
        words = set(re.findall(r"\b[a-z]+\b", q_lower))
        if words & _F1_DOMAIN_TERMS:
            return True
        # Two-word F1 team/phrase checks
        return any(term in q_lower for term in ("red bull", "aston martin", "grand prix", "pit stop", "pole position", "fastest lap"))

    @staticmethod
    def _is_pure_greeting(q_stripped: str, has_f1_signal: bool) -> bool:
        """Detect pure greetings / conversational small talk with no F1 data request."""
        if has_f1_signal:
            return False
        if _GREETING_EXACT_PATTERNS.match(q_stripped):
            return True
        if _GREETING_PREFIX_PATTERN.match(q_stripped):
            return True
        return False

    def _llm_classify_ambiguous(
        self,
        query: str,
        *,
        session_entities: Optional[Dict[str, Any]],
        conversation_summary: str,
    ) -> Optional[Dict[str, Any]]:
        """Invoke Tier-2 structured LLM classifier for nuanced or out-of-domain prompts."""
        prompt = (
            "You are the Intent & Routing Agent for PitWall AI (a Formula 1-only analytics and telemetry app).\n"
            "Classify the user's latest prompt cleanly using strict JSON.\n\n"
            "Available Routes:\n"
            "- 'greeting': Casual hello, thanks, goodbye, small talk, or asking what PitWall AI can do.\n"
            "- 'off_topic': NOT related to Formula 1 / Grand Prix motorsport (e.g., cooking, coding, general trivia, other sports).\n"
            "- 'conversational_followup': User is replying conversationally to the previous F1 turn (asking why/explain/tell me more/elaborate/summarize/commenting on the prior answer without needing a brand-new database chart).\n"
            "- 'direct_historical': F1 race results, standings, winners, podiums, qualifying, pit stops covered by 1950–2024 database (including follow-ups changing year/driver/race from prior turn).\n"
            "- 'direct_telemetry': F1 car speed/throttle/brake/corner/lap/tyre stint comparison in 2023–present.\n"
            "- 'agent_gap_pipeline': Pre-2023 F1 telemetry/speed comparisons, 2025/2026+ F1 results, incidents, stewarding, regulations, or F1 concepts.\n"
            "- 'clarify': Genuine F1 query with NO prior conversation context that is too incomplete/ambiguous to run.\n\n"
            f"Prior Session Context: {json.dumps(session_entities or {}, default=str)}\n"
            f"Recent Turn Summary: {conversation_summary or 'None'}\n"
            f"User Message: {query!r}\n\n"
            "Output ONLY valid JSON:\n"
            "{\n"
            '  "classification": "greeting|off_topic|conversational_followup|direct_historical|direct_telemetry|agent_gap_pipeline|clarify",\n'
            '  "is_f1_related": true,\n'
            '  "year": null,\n'
            '  "grand_prix": null,\n'
            '  "drivers": [],\n'
            '  "reason": "short rationale",\n'
            '  "reply": null\n'
            "}"
        )
        try:
            res = generate_with_failover(prompt, ollama_timeout=20.0)
            return _extract_json_dict(res.text)
        except Exception as exc:
            logger.debug(f"LLM route classification skipped cleanly: {exc}")
            return None

    def classify_and_route(
        self,
        query: str,
        *,
        has_prior_turns: bool = False,
        session_entities: Optional[Dict[str, Any]] = None,
        conversation_summary: str = "",
    ) -> RouteDecision:
        """Hybrid two-tier prompt & constraint router."""
        raw = (query or "").strip()
        q_lower = raw.lower()
        requested_format = detect_requested_chart_format(raw)

        if not raw:
            return RouteDecision(
                route="clarify",
                classifier_tier="deterministic",
                is_f1_related=True,
                reason="Empty query.",
                conversational_reply=DEFAULT_CLARIFY_REPLY,
            )

        # Extract core constraints once
        m_year = re.search(r"\b(19\d\d|20\d\d)\b", q_lower)
        explicit_year = int(m_year.group(1)) if m_year else None
        year_found = explicit_year or (
            int(session_entities["year"])
            if session_entities and session_entities.get("year")
            else None
        )
        explicit_drivers = self.extract_drivers_in_order(q_lower)
        drivers = list(explicit_drivers)
        if not drivers and session_entities and session_entities.get("drivers"):
            drivers = [str(d) for d in session_entities["drivers"] if d]

        circuit_found, circuit_key = self.extract_circuit_and_key(
            raw, session_entities=session_entities, year=year_found
        )
        corner_found = get_circuit_corner_engine().find_corner_in_query(
            raw, circuit_query=circuit_key, year=year_found
        )
        has_explicit_circuit = any(
            re.search(rf"\b{re.escape(alias)}\b", q_lower)
            for alias in ORCHESTRATOR_CIRCUIT_MAP
        )
        has_f1 = self._has_f1_signal(
            q_lower,
            drivers=explicit_drivers,
            circuit_name=circuit_found if has_explicit_circuit else None,
            corner_found=corner_found,
        )

        has_session_context = has_prior_turns or bool(
            session_entities
            and any(
                session_entities.get(k)
                for k in ("year", "grand_prix", "circuit_key", "drivers", "corner", "last_query", "last_route")
            )
        )
        has_new_entity = any(
            (explicit_year is not None, bool(explicit_drivers), has_explicit_circuit, corner_found is not None)
        )
        last_route = str((session_entities or {}).get("last_route") or "")
        last_tool = str((session_entities or {}).get("tool") or "")

        # 1. Pure greeting / conversational help check BEFORE cache or DB
        if self._is_pure_greeting(raw, has_f1):
            return RouteDecision(
                route="greeting",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.99,
                reason="Conversational greeting or PitWall capability inquiry without F1 data query.",
                constraints=RouteConstraints(requested_format=requested_format),
            )

        # 2. Explicit non-F1 keyword check before cache/LLM
        if not has_f1 and any(re.search(rf"\b{re.escape(kw)}\b", q_lower) for kw in _OFF_TOPIC_KEYWORDS):
            return RouteDecision(
                route="off_topic",
                classifier_tier="deterministic",
                is_f1_related=False,
                confidence=0.97,
                reason="Prompt matched non-F1 off-topic domain keywords.",
                conversational_reply=DEFAULT_OFF_TOPIC_REPLY,
                constraints=RouteConstraints(requested_format=requested_format),
            )

        # 3. Standalone Cache Hit check
        qcache_key = normalize_query_key(raw, has_prior_turns=has_prior_turns)
        if qcache_key and get_query_cache().get(qcache_key):
            return RouteDecision(
                route="cache",
                classifier_tier="cache",
                is_f1_related=True,
                confidence=1.0,
                cache_key=qcache_key,
                reason="Verified standalone QueryResponseCache hit.",
                constraints=RouteConstraints(
                    year=year_found,
                    grand_prix=circuit_found,
                    circuit_key=circuit_key,
                    drivers=drivers,
                    corner=corner_found,
                    requested_format=requested_format,
                ),
            )

        # Session type resolution
        session_type = "Qualifying"
        if re.search(r"\brace\b", q_lower):
            session_type = "Race"
        elif "sprint" in q_lower:
            session_type = "Sprint"
        elif "fp1" in q_lower:
            session_type = "FP1"
        elif "fp2" in q_lower:
            session_type = "FP2"
        elif "fp3" in q_lower:
            session_type = "FP3"

        constraints = RouteConstraints(
            year=year_found,
            grand_prix=circuit_found,
            circuit_key=circuit_key,
            drivers=drivers,
            corner=corner_found,
            session_type=session_type,
            requested_format=requested_format,
        )

        # 4. Deterministic F1 Routing (research, telemetry, historical)
        if any(kw in q_lower for kw in _RESEARCH_KEYWORDS):
            return RouteDecision(
                route="agent_gap_pipeline",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.95,
                reason="F1 incident, regulation, or concept research inquiry.",
                constraints=constraints,
            )

        # Tyre stints / degradation
        if any(
            kw in q_lower
            for kw in (
                "tyre", "tire", "tyres", "tires", "stint", "stints",
                "degradation", "deg rate", "race pace", "tyre wear", "tire wear",
                "pit strategy", "stint strategy", "1-stop", "2-stop", "one stop", "two stop",
            )
        ):
            eff_year = year_found or 2024
            constraints.year = eff_year
            route_target = "agent_gap_pipeline" if eff_year < 2023 else "direct_telemetry"
            return RouteDecision(
                route=route_target,
                telemetry_mode="tyre_stints",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.95,
                reason=f"Tyre stint analysis ({eff_year}); {'pre-2023 gap' if eff_year < 2023 else 'OpenF1 2023+'}.",
                constraints=constraints,
            )

        # Full-lap overlay
        if any(
            kw in q_lower
            for kw in (
                "full lap", "full-lap", "entire lap", "whole lap", "complete lap",
                "overlay lap", "overlay laps", "lap overlay", "overlay full",
                "full telemetry", "lap comparison", "overlay",
            )
        ) and len(drivers) >= 2:
            eff_year = year_found or 2024
            constraints.year = eff_year
            route_target = "agent_gap_pipeline" if eff_year < 2023 else "direct_telemetry"
            return RouteDecision(
                route=route_target,
                telemetry_mode="full_lap",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.95,
                reason=f"Full-lap overlay ({eff_year}); {'pre-2023 gap' if eff_year < 2023 else 'OpenF1 2023+'}.",
                constraints=constraints,
            )

        # Clear historical DuckDB stats triggers vs telemetry corner comparisons
        historical_cues = any(
            w in q_lower
            for w in (
                "who won", "winner", "winners", "podium", "podiums", "standings",
                "championship", "champion", "pole", "qualifying", "pit stop", "pit stops",
                "win percentage", "win rate", "wins", "results", "classification", "finish time",
            )
        )

        # Corner telemetry comparison (explicit corner OR 2+ drivers with telemetry/speed/circuit cues)
        speed_or_corner_cues = any(
            w in q_lower
            for w in (
                "faster", "fastest", "quicker", "quickest", "speed", "braking", "brake",
                "throttle", "gear", "telemetry", "delta", "apex", "compare", "vs", "versus",
            )
        )
        telemetry_explicit = any(
            w in q_lower
            for w in ("telemetry", "speed", "braking", "brake", "throttle", "gear", "delta", "apex", "faster", "fastest", "quicker")
        )
        is_corner_telemetry = (
            corner_found is not None and (speed_or_corner_cues or len(drivers) >= 2)
        ) or (
            not historical_cues
            and len(drivers) >= 2
            and telemetry_explicit
            and (has_explicit_circuit or bool(circuit_found))
        )
        if is_corner_telemetry:
            eff_year = year_found or 2024
            constraints.year = eff_year
            if not constraints.corner and circuit_key:
                last_corner = session_entities.get("corner") if session_entities else None
                constraints.corner = get_circuit_corner_engine().resolve_default_corner(
                    circuit_key, fallback=last_corner, year=eff_year
                )
            route_target = "agent_gap_pipeline" if eff_year < 2023 else "direct_telemetry"
            return RouteDecision(
                route=route_target,
                telemetry_mode="corner",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.94,
                reason=f"Corner comparison at {constraints.corner or 'default corner'} ({eff_year}).",
                constraints=constraints,
            )

        is_followup_cue = bool(
            re.search(
                r"\b(?:what\s+about|how\s+about|and\s+(?:in\s+)?(?:\d{4}|[a-z]+)|then\s+|same\s+for|compare\s+with|instead)\b",
                q_lower,
            )
        )
        defer_to_telemetry_followup = (
            has_session_context
            and is_followup_cue
            and not historical_cues
            and (last_tool in ("telemetry", "full_lap", "strategy") or last_route == "direct_telemetry")
        )

        if (
            has_f1
            and not defer_to_telemetry_followup
            and (historical_cues or explicit_year is not None or explicit_drivers or has_explicit_circuit)
        ):
            if explicit_year and explicit_year > 2024:
                return RouteDecision(
                    route="agent_gap_pipeline",
                    classifier_tier="deterministic",
                    is_f1_related=True,
                    confidence=0.92,
                    reason=f"Season {explicit_year} exceeds DuckDB coverage (1950–2024); using Retrieval -> Verification.",
                    constraints=constraints,
                )
            return RouteDecision(
                route="direct_historical",
                classifier_tier="deterministic",
                is_f1_related=True,
                confidence=0.92,
                reason="Historical F1 records query within DuckDB coverage (1950–2024).",
                constraints=constraints,
            )

        # Follow-up without explicit keywords when prior session context exists
        # e.g., "Then what about 2021", "What about Suzuka?", "And Verstappen?", "What about 2025?"
        if has_session_context and (has_new_entity or is_followup_cue or bool(conversation_summary)):
            eff_year = year_found or 2024
            constraints.year = eff_year
            if last_tool in ("telemetry", "full_lap", "strategy") or last_route == "direct_telemetry" or corner_found:
                is_telem_follow = bool(corner_found or len(drivers) >= 2 or has_explicit_circuit or explicit_year)
                if is_telem_follow and (
                    corner_found
                    or last_tool in ("telemetry", "full_lap", "strategy")
                    or last_route == "direct_telemetry"
                ):
                    t_mode = (
                        "strategy"
                        if last_tool == "strategy"
                        else ("full_lap" if last_tool == "full_lap" else "corner")
                    )
                    if t_mode == "strategy":
                        t_mode_out = "tyre_stints"
                    elif t_mode == "full_lap":
                        t_mode_out = "full_lap"
                    else:
                        t_mode_out = "corner"
                    if t_mode_out == "corner" and not constraints.corner and circuit_key:
                        last_corner = session_entities.get("corner") if session_entities else None
                        constraints.corner = get_circuit_corner_engine().resolve_default_corner(
                            circuit_key, fallback=last_corner, year=eff_year
                        )
                    return RouteDecision(
                        route="agent_gap_pipeline" if eff_year < 2023 else "direct_telemetry",
                        telemetry_mode=t_mode_out,
                        classifier_tier="deterministic",
                        is_f1_related=True,
                        confidence=0.9,
                        reason="Multi-turn F1 telemetry follow-up inheriting session context.",
                        constraints=constraints,
                    )

            if has_new_entity or requested_format != "auto":
                if eff_year > 2024:
                    return RouteDecision(
                        route="agent_gap_pipeline",
                        classifier_tier="deterministic",
                        is_f1_related=True,
                        confidence=0.9,
                        reason=f"Multi-turn follow-up for season {eff_year} (>2024) routed to Retrieval -> Verification.",
                        constraints=constraints,
                    )
                return RouteDecision(
                    route="direct_historical",
                    classifier_tier="deterministic",
                    is_f1_related=True,
                    confidence=0.9,
                    reason="Multi-turn historical F1 follow-up inheriting session context.",
                    constraints=constraints,
                )

            # Conversational follow-up referencing prior response without requesting new DB/telemetry entities
            if re.search(
                r"\b(?:explain|elaborate|tell\s+me\s+more|more\s+detail|why|how\s+come|what\s+does\s+that|summarize|summary|go\s+on|continue|meaning|did\s+he|was\s+he|was\s+that|that\s+race|that\s+season|there|good\s+or\s+bad|better|worse|compared\s+to\s+before)\b",
                q_lower,
            ):
                return RouteDecision(
                    route="conversational_followup",
                    classifier_tier="deterministic",
                    is_f1_related=True,
                    confidence=0.88,
                    reason="Conversational follow-up referring to prior turn context.",
                    constraints=constraints,
                )

        # 5. Tier 2: Ambiguous / Nuanced Prompts -> Structured LLM Hybrid Classifier
        llm_res = self._llm_classify_ambiguous(
            raw,
            session_entities=session_entities,
            conversation_summary=conversation_summary,
        )
        if llm_res:
            cls_choice = str(llm_res.get("classification") or "").strip().lower()
            is_f1 = bool(llm_res.get("is_f1_related", True))
            reason = str(llm_res.get("reason") or "Classified via LLM router.").strip()
            custom_reply = llm_res.get("reply")

            if cls_choice == "greeting":
                return RouteDecision(
                    route="greeting",
                    classifier_tier="llm",
                    is_f1_related=True,
                    confidence=0.9,
                    reason=reason,
                    conversational_reply=str(custom_reply) if custom_reply else None,
                    constraints=constraints,
                )
            if cls_choice == "conversational_followup":
                return RouteDecision(
                    route="conversational_followup",
                    classifier_tier="llm",
                    is_f1_related=True,
                    confidence=0.9,
                    reason=reason,
                    conversational_reply=str(custom_reply) if custom_reply else None,
                    constraints=constraints,
                )
            if not is_f1 or cls_choice == "off_topic":
                return RouteDecision(
                    route="off_topic",
                    classifier_tier="llm",
                    is_f1_related=False,
                    confidence=0.92,
                    reason=reason,
                    conversational_reply=str(custom_reply) if custom_reply else DEFAULT_OFF_TOPIC_REPLY,
                    constraints=constraints,
                )
            if cls_choice == "clarify":
                return RouteDecision(
                    route="clarify",
                    classifier_tier="llm",
                    is_f1_related=True,
                    confidence=0.85,
                    reason=reason,
                    conversational_reply=str(custom_reply) if custom_reply else DEFAULT_CLARIFY_REPLY,
                    constraints=constraints,
                )
            if cls_choice in {"direct_historical", "direct_telemetry", "agent_gap_pipeline"}:
                if llm_res.get("year") and not constraints.year:
                    try:
                        constraints.year = int(llm_res["year"])
                    except (TypeError, ValueError):
                        pass
                if llm_res.get("grand_prix") and not constraints.grand_prix:
                    constraints.grand_prix = str(llm_res["grand_prix"])
                if cls_choice == "direct_historical" and constraints.year and constraints.year > 2024:
                    cls_choice = "agent_gap_pipeline"
                return RouteDecision(
                    route=cls_choice,  # type: ignore[arg-type]
                    classifier_tier="llm",
                    is_f1_related=True,
                    confidence=0.85,
                    reason=reason,
                    constraints=constraints,
                )

        # 6. Offline Deterministic Fallback (when LLM unreachable)
        if not has_f1:
            words = re.findall(r"\b[a-zA-Z]{3,}\b", q_lower)
            if words and any(w in q_lower for w in ("what", "how", "why", "who", "write", "explain", "tell", "give", "make")):
                return RouteDecision(
                    route="off_topic",
                    classifier_tier="deterministic",
                    is_f1_related=False,
                    confidence=0.78,
                    reason="Non-F1 general question detected offline without F1 entities.",
                    conversational_reply=DEFAULT_OFF_TOPIC_REPLY,
                    constraints=constraints,
                )
            return RouteDecision(
                route="clarify",
                classifier_tier="deterministic",
                is_f1_related=False,
                confidence=0.7,
                reason="Unclear/gibberish prompt without F1 context.",
                conversational_reply=DEFAULT_CLARIFY_REPLY,
                constraints=constraints,
            )

        return RouteDecision(
            route="clarify",
            classifier_tier="deterministic",
            is_f1_related=True,
            confidence=0.7,
            reason="F1 prompt missing specific circuit, driver, or season constraints.",
            conversational_reply=DEFAULT_CLARIFY_REPLY,
            constraints=constraints,
        )

    @classmethod
    def get_agent_card(cls, base_url: str = "http://localhost:8000/a2a/route") -> AgentCard:
        """Construct standard A2A AgentCard for RoutingAgent."""
        return AgentCard(
            name="routing_agent",
            description=(
                "Hybrid Intent & Constraint Routing Agent for PitWall AI. Separates greetings, "
                "non-F1 off-topic queries, cache hits, DuckDB SQL (1950–2024), OpenF1 telemetry (2023+), "
                "and Retrieval->Verification gaps."
            ),
            version="1.0.0",
            supported_interfaces=[
                AgentInterface(url=base_url, protocol_binding="HTTP_JSON", protocol_version="1.0")
            ],
            skills=[
                AgentSkill(
                    id="classify_and_route",
                    name="classify_and_route",
                    description="Classifies user prompts and selects direct APIs, agent pipelines, cache, or conversational replies.",
                    tags=["routing", "intent", "constraints", "f1-scope"],
                )
            ],
        )


_routing_agent_instance: Optional[RoutingAgent] = None


def get_routing_agent() -> RoutingAgent:
    """Return singleton RoutingAgent."""
    global _routing_agent_instance
    if _routing_agent_instance is None:
        _routing_agent_instance = RoutingAgent()
    return _routing_agent_instance
