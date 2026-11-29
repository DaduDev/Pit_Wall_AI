"""
Universal Circuit Corner Engine for PitWall AI.
Integrates MultiViewer circuit geometry API with local disk cache and
resolves corner nicknames before turn numbers across all 24 modern F1 circuits.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any

import httpx

from backend.app.config import settings

logger = logging.getLogger("pitwall.data.circuit_corners")

NICKNAMES_PATH = settings.CORNER_NICKNAMES_PATH
LEARNED_ALIASES_PATH = Path("./data/learned_aliases.json")
CIRCUIT_CACHE_DIR = Path("./data/openf1_cache/circuits")

# Map colloquial circuit names, countries, and Grand Prix titles to OpenF1 circuit_key and slug
CIRCUIT_METADATA = {
    # Silverstone
    "silverstone": {"key": 2, "slug": "silverstone", "name": "Silverstone Circuit"},
    "british": {"key": 2, "slug": "silverstone", "name": "Silverstone Circuit"},
    "great britain": {"key": 2, "slug": "silverstone", "name": "Silverstone Circuit"},
    "uk": {"key": 2, "slug": "silverstone", "name": "Silverstone Circuit"},
    # Spa-Francorchamps
    "spa": {"key": 7, "slug": "spa", "name": "Circuit de Spa-Francorchamps"},
    "spa-francorchamps": {"key": 7, "slug": "spa", "name": "Circuit de Spa-Francorchamps"},
    "belgium": {"key": 7, "slug": "spa", "name": "Circuit de Spa-Francorchamps"},
    "belgian": {"key": 7, "slug": "spa", "name": "Circuit de Spa-Francorchamps"},
    # Monza
    "monza": {"key": 39, "slug": "monza", "name": "Autodromo Nazionale Monza"},
    "italy": {"key": 39, "slug": "monza", "name": "Autodromo Nazionale Monza"},
    "italian": {"key": 39, "slug": "monza", "name": "Autodromo Nazionale Monza"},
    # Suzuka
    "suzuka": {"key": 46, "slug": "suzuka", "name": "Suzuka International Racing Course"},
    "japan": {"key": 46, "slug": "suzuka", "name": "Suzuka International Racing Course"},
    "japanese": {"key": 46, "slug": "suzuka", "name": "Suzuka International Racing Course"},
    # Monaco
    "monaco": {"key": 22, "slug": "monaco", "name": "Circuit de Monaco"},
    "monte carlo": {"key": 22, "slug": "monaco", "name": "Circuit de Monaco"},
    # Interlagos
    "interlagos": {"key": 14, "slug": "interlagos", "name": "Autodromo Jose Carlos Pace"},
    "brazil": {"key": 14, "slug": "interlagos", "name": "Autodromo Jose Carlos Pace"},
    "brazilian": {"key": 14, "slug": "interlagos", "name": "Autodromo Jose Carlos Pace"},
    "sao paulo": {"key": 14, "slug": "interlagos", "name": "Autodromo Jose Carlos Pace"},
    "são paulo": {"key": 14, "slug": "interlagos", "name": "Autodromo Jose Carlos Pace"},
    # Zandvoort
    "zandvoort": {"key": 55, "slug": "zandvoort", "name": "Circuit Zandvoort"},
    "netherlands": {"key": 55, "slug": "zandvoort", "name": "Circuit Zandvoort"},
    "dutch": {"key": 55, "slug": "zandvoort", "name": "Circuit Zandvoort"},
    # Red Bull Ring
    "spielberg": {"key": 19, "slug": "spielberg", "name": "Red Bull Ring"},
    "red bull ring": {"key": 19, "slug": "spielberg", "name": "Red Bull Ring"},
    "austria": {"key": 19, "slug": "spielberg", "name": "Red Bull Ring"},
    "austrian": {"key": 19, "slug": "spielberg", "name": "Red Bull Ring"},
    # Hungaroring
    "hungaroring": {"key": 4, "slug": "hungaroring", "name": "Hungaroring"},
    "hungary": {"key": 4, "slug": "hungaroring", "name": "Hungaroring"},
    "hungarian": {"key": 4, "slug": "hungaroring", "name": "Hungaroring"},
    "budapest": {"key": 4, "slug": "hungaroring", "name": "Hungaroring"},
    # Montreal
    "montreal": {"key": 23, "slug": "montreal", "name": "Circuit Gilles Villeneuve"},
    "canada": {"key": 23, "slug": "montreal", "name": "Circuit Gilles Villeneuve"},
    "canadian": {"key": 23, "slug": "montreal", "name": "Circuit Gilles Villeneuve"},
    "gilles villeneuve": {"key": 23, "slug": "montreal", "name": "Circuit Gilles Villeneuve"},
    # Imola
    "imola": {"key": 6, "slug": "imola", "name": "Autodromo Enzo e Dino Ferrari"},
    "emilia romagna": {"key": 6, "slug": "imola", "name": "Autodromo Enzo e Dino Ferrari"},
    # Catalunya
    "catalunya": {"key": 15, "slug": "catalunya", "name": "Circuit de Barcelona-Catalunya"},
    "barcelona": {"key": 15, "slug": "catalunya", "name": "Circuit de Barcelona-Catalunya"},
    "spain": {"key": 15, "slug": "catalunya", "name": "Circuit de Barcelona-Catalunya"},
    "spanish": {"key": 15, "slug": "catalunya", "name": "Circuit de Barcelona-Catalunya"},
    # Melbourne
    "melbourne": {"key": 10, "slug": "melbourne", "name": "Albert Park Circuit"},
    "albert park": {"key": 10, "slug": "melbourne", "name": "Albert Park Circuit"},
    "australia": {"key": 10, "slug": "melbourne", "name": "Albert Park Circuit"},
    "australian": {"key": 10, "slug": "melbourne", "name": "Albert Park Circuit"},
    # COTA
    "austin": {"key": 9, "slug": "austin", "name": "Circuit of The Americas"},
    "cota": {"key": 9, "slug": "austin", "name": "Circuit of The Americas"},
    "americas": {"key": 9, "slug": "austin", "name": "Circuit of The Americas"},
    "united states": {"key": 9, "slug": "austin", "name": "Circuit of The Americas"},
    # Mexico City
    "mexico": {"key": 65, "slug": "mexico", "name": "Autodromo Hermanos Rodriguez"},
    "mexico city": {"key": 65, "slug": "mexico", "name": "Autodromo Hermanos Rodriguez"},
    "hermanos rodriguez": {"key": 65, "slug": "mexico", "name": "Autodromo Hermanos Rodriguez"},
    # Singapore
    "singapore": {"key": 61, "slug": "singapore", "name": "Marina Bay Street Circuit"},
    "marina bay": {"key": 61, "slug": "singapore", "name": "Marina Bay Street Circuit"},
    # Baku
    "baku": {"key": 144, "slug": "baku", "name": "Baku City Circuit"},
    "azerbaijan": {"key": 144, "slug": "baku", "name": "Baku City Circuit"},
    # Bahrain
    "sakhir": {"key": 63, "slug": "sakhir", "name": "Bahrain International Circuit"},
    "bahrain": {"key": 63, "slug": "sakhir", "name": "Bahrain International Circuit"},
    # Las Vegas
    "vegas": {"key": 152, "slug": "vegas", "name": "Las Vegas Strip Circuit"},
    "las vegas": {"key": 152, "slug": "vegas", "name": "Las Vegas Strip Circuit"},
    # Jeddah
    "jeddah": {"key": 149, "slug": "jeddah", "name": "Jeddah Corniche Circuit"},
    "saudi arabia": {"key": 149, "slug": "jeddah", "name": "Jeddah Corniche Circuit"},
    # Lusail
    "lusail": {"key": 150, "slug": "lusail", "name": "Lusail International Circuit"},
    "qatar": {"key": 150, "slug": "lusail", "name": "Lusail International Circuit"},
    # Yas Marina
    "yas_marina": {"key": 70, "slug": "yas_marina", "name": "Yas Marina Circuit"},
    "yas marina": {"key": 70, "slug": "yas_marina", "name": "Yas Marina Circuit"},
    "abu dhabi": {"key": 70, "slug": "yas_marina", "name": "Yas Marina Circuit"},
    # Miami
    "miami": {"key": 151, "slug": "miami", "name": "Miami International Autodrome"},
    # Shanghai
    "shanghai": {"key": 49, "slug": "shanghai", "name": "Shanghai International Circuit"},
    "china": {"key": 49, "slug": "shanghai", "name": "Shanghai International Circuit"},
    "chinese": {"key": 49, "slug": "shanghai", "name": "Shanghai International Circuit"},
}


class CircuitCornerEngine:
    """
    Universal Circuit Corner Engine providing:
    1. MultiViewer geometry coordinates with local disk cache.
    2. Nickname-first corner resolution to prevent '130R' from parsing as Turn 130.
    3. Dynamic alias learning saved to learned_aliases.json.
    """

    def __init__(
        self,
        nicknames_file: Path | str | None = None,
        learned_aliases_file: Path | str | None = None,
        cache_dir: Path | str | None = None,
    ):
        self.nicknames_file = Path(nicknames_file) if nicknames_file is not None else settings.CORNER_NICKNAMES_PATH
        self.seed_learned_aliases_file = LEARNED_ALIASES_PATH
        self.learned_aliases_file = (
            Path(learned_aliases_file) if learned_aliases_file is not None else settings.get_learned_aliases_path()
        )
        self.seed_cache_dir = CIRCUIT_CACHE_DIR
        self._allow_seed_cache = cache_dir is None
        self.cache_dir = Path(cache_dir) if cache_dir is not None else settings.get_circuit_cache_dir()
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            logger.warning(f"Circuit cache mkdir skipped ({self.cache_dir}): {e}")
        self._lock = threading.RLock()
        self._nicknames: list[dict[str, Any]] = []
        self._learned_aliases: dict[str, Any] = {}
        self._load_nickname_sources()

    def _load_nickname_sources(self) -> None:
        """Load curated and learned corner nicknames from disk."""
        if self.nicknames_file.exists():
            try:
                with open(self.nicknames_file, "r", encoding="utf-8") as f:
                    self._nicknames = json.load(f)
            except Exception as e:
                logger.error(f"Error loading {self.nicknames_file}: {e}")
                self._nicknames = []

        self._learned_aliases = {}
        for alias_path in (self.seed_learned_aliases_file, self.learned_aliases_file):
            if alias_path.exists():
                try:
                    with open(alias_path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        if isinstance(loaded, dict):
                            self._learned_aliases.update(loaded)
                except Exception as e:
                    logger.error(f"Error loading {alias_path}: {e}")

    def get_circuit_info(
        self,
        circuit_identifier: str | int,
        year: int | None = None,
    ) -> dict[str, Any] | None:
        """Resolve a circuit identifier (name, GP, key, slug) via static metadata, DuckDB, or OpenF1."""
        if isinstance(circuit_identifier, int):
            for info in CIRCUIT_METADATA.values():
                if info["key"] == circuit_identifier:
                    return info
            return {"key": circuit_identifier, "slug": f"circuit_{circuit_identifier}", "name": f"Circuit {circuit_identifier}"}

        norm = str(circuit_identifier).lower().strip()
        if not norm:
            return None

        # 1. Direct lookup
        if norm in CIRCUIT_METADATA:
            return CIRCUIT_METADATA[norm]

        # 2. Longest-key whole/partial matching
        for k in sorted(CIRCUIT_METADATA.keys(), key=len, reverse=True):
            if k in norm or (len(norm) >= 3 and norm in k):
                return CIRCUIT_METADATA[k]

        # 3. Dynamic OpenF1 session lookup for newer / previously unseen F1 calendar circuits (2023+)
        if year is not None and year >= 2023:
            try:
                from backend.app.data.openf1_client import get_openf1_client
                sessions = get_openf1_client().get_sessions(year=year)
                for s in sessions:
                    c_short = (s.get("circuit_short_name") or "").lower()
                    country = (s.get("country_name") or "").lower()
                    loc = (s.get("location") or "").lower()
                    if any(val and (val in norm or norm in val) for val in (c_short, country, loc)):
                        c_key = s.get("circuit_key")
                        if c_key is not None:
                            slug = re.sub(r"[^a-z0-9]+", "_", (c_short or loc or norm)).strip("_")
                            return {
                                "key": int(c_key),
                                "slug": slug,
                                "name": s.get("circuit_short_name") or s.get("location") or str(circuit_identifier),
                            }
            except Exception as e:
                logger.debug(f"Dynamic OpenF1 circuit lookup skipped for '{circuit_identifier}': {e}")

        return None

    def fetch_circuit_geometry(self, circuit_key: int, year: int = 2024) -> dict[str, Any] | None:
        """
        Fetch MultiViewer circuit geometry from disk cache or upstream API.
        """
        # Check runtime cache, then bundled seed cache
        candidate_files = [self.cache_dir / f"{circuit_key}_{year}.json"]
        if self._allow_seed_cache:
            seed_file = self.seed_cache_dir / f"{circuit_key}_{year}.json"
            if seed_file != candidate_files[0]:
                candidate_files.append(seed_file)
        for cache_file in candidate_files:
            if cache_file.exists():
                try:
                    with open(cache_file, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception as e:
                    logger.warning(f"Error reading circuit cache {cache_file}: {e}")
        cache_file = candidate_files[0]

        url = f"https://api.multiviewer.app/api/v1/circuits/{circuit_key}/{year}"
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(url, headers={"User-Agent": "PitWallAI/1.0"})
                if resp.status_code == 200:
                    data = resp.json()
                    try:
                        with self._lock:
                            self.cache_dir.mkdir(parents=True, exist_ok=True)
                            with open(cache_file, "w", encoding="utf-8") as f:
                                json.dump(data, f)
                    except Exception as ce:
                        logger.warning(f"Could not persist circuit geometry cache {cache_file}: {ce}")
                    return data
                logger.warning(f"MultiViewer API returned {resp.status_code} for circuit {circuit_key}/{year}")
        except Exception as e:
            logger.warning(f"Failed to fetch MultiViewer geometry for {circuit_key}/{year}: {e}")

        # Check fallback to previous year if current year not available
        if year != 2024:
            return self.fetch_circuit_geometry(circuit_key, year=2024)

        return None

    def get_corner_coordinates(self, circuit_key: int, turn_number: int, year: int = 2024) -> dict[str, Any] | None:
        """Get precise track coordinates (x, y) for a turn from MultiViewer geometry."""
        geom = self.fetch_circuit_geometry(circuit_key, year)
        if not geom or "corners" not in geom:
            return None

        for corner in geom.get("corners", []):
            if corner.get("number") == turn_number:
                pos = corner.get("trackPosition") or {}
                return {
                    "x": pos.get("x"),
                    "y": pos.get("y"),
                    "angle": corner.get("angle"),
                    "length": corner.get("length"),
                }
        return None

    def resolve_corner(
        self,
        circuit_query: str | int,
        corner_query: str,
        year: int = 2024,
    ) -> dict[str, Any]:
        """
        Resolve a corner query for a given circuit.
        GUARANTEE: Checks nicknames and learned aliases BEFORE numeric regexes
        so '130R' NEVER resolves to Turn 130!
        """
        circuit_info = self.get_circuit_info(circuit_query, year=year)
        circuit_slug = circuit_info["slug"] if circuit_info else str(circuit_query).lower()
        circuit_key = circuit_info["key"] if circuit_info else 0
        circuit_name = circuit_info["name"] if circuit_info else str(circuit_query)

        query_clean = corner_query.strip().lower()

        # Step 1: Check Learned Aliases first (web verified)
        alias_key = f"{circuit_slug}:{query_clean}"
        if alias_key in self._learned_aliases:
            learned = self._learned_aliases[alias_key]
            turn_number = learned["turn_number"]
            nickname = learned.get("nickname", corner_query)
            coords = self.get_corner_coordinates(circuit_key, turn_number, year)
            return {
                "resolved": True,
                "circuit_key": circuit_key,
                "circuit_slug": circuit_slug,
                "circuit_name": circuit_name,
                "turn_number": turn_number,
                "nickname": nickname,
                "coordinates": coords,
                "distance_m": learned.get("distance_m", 0.0),
                "source": "learned_aliases",
            }

        # Step 2: Check Curated Nicknames (BEFORE any digit/turn regex)
        # First exact or word-boundary match
        matched_entry = None
        for entry in self._nicknames:
            if entry["circuit_key"] == circuit_slug:
                entry_nick = entry["nickname"].strip().lower()
                # Exact match or normalized match (e.g., '130r' == '130r', 'copse' in 'copse corner')
                if query_clean == entry_nick:
                    matched_entry = entry
                    break
                # Handle punctuation and partial phrasing: 'turn 130r' or 'copse corner'
                cleaned_entry_nick = re.sub(r"[^a-z0-9]", "", entry_nick)
                cleaned_query = re.sub(r"[^a-z0-9]", "", query_clean)
                if cleaned_entry_nick and cleaned_entry_nick == cleaned_query:
                    matched_entry = entry
                    break
                if entry_nick in query_clean and len(entry_nick) >= 4:
                    matched_entry = entry
                    break

        if matched_entry:
            turn_number = matched_entry["turn_number"]
            nickname = matched_entry["nickname"]
            distance_m = matched_entry.get("distance_m", 0.0)
            coords = self.get_corner_coordinates(circuit_key, turn_number, year)
            return {
                "resolved": True,
                "circuit_key": circuit_key,
                "circuit_slug": circuit_slug,
                "circuit_name": circuit_name,
                "turn_number": turn_number,
                "nickname": nickname,
                "coordinates": coords,
                "distance_m": distance_m,
                "source": "curated_nicknames",
            }

        # Step 3: Only if no nickname matched, check for explicit Turn numbers
        turn_match = re.search(r"(?:turn|corner|curva|t)\s*(\d+)", query_clean)
        if not turn_match:
            # Standalone number: "1", "4", "15" (do NOT match "130r" because of the trailing 'r')
            turn_match = re.search(r"^\s*(\d+)\s*$", query_clean)

        if turn_match:
            turn_number = int(turn_match.group(1))
            geom = self.fetch_circuit_geometry(circuit_key, year) if circuit_key else None
            coords = self.get_corner_coordinates(circuit_key, turn_number, year)
            if geom and geom.get("corners") and coords is None:
                return {
                    "resolved": False,
                    "unknown_corner": True,
                    "query": corner_query,
                    "circuit": circuit_name,
                    "circuit_slug": circuit_slug,
                    "circuit_key": circuit_key,
                    "hint": (
                        f"Turn {turn_number} does not exist at {circuit_name} "
                        f"(layout has {len(geom['corners'])} turns)."
                    ),
                }
            return {
                "resolved": True,
                "circuit_key": circuit_key,
                "circuit_slug": circuit_slug,
                "circuit_name": circuit_name,
                "turn_number": turn_number,
                "nickname": f"Turn {turn_number}",
                "coordinates": coords,
                "distance_m": 0.0,
                "source": "numeric_turn",
            }

        # Step 4: Corner is unknown
        return {
            "resolved": False,
            "unknown_corner": True,
            "query": corner_query,
            "circuit": circuit_name,
            "circuit_slug": circuit_slug,
            "circuit_key": circuit_key,
            "hint": f"Unknown corner '{corner_query}' at {circuit_name}. Please specify a valid corner nickname or Turn number.",
        }

    def _iter_known_corner_entries(self, circuit_slug: str | None = None) -> list[dict[str, Any]]:
        """
        Return merged curated and learned corner entries, prioritizing entries for circuit_slug.
        Sorted longest-nickname-first to avoid partial substring collisions.
        """
        entries: list[dict[str, Any]] = []
        for entry in self._learned_aliases.values():
            if isinstance(entry, dict) and entry.get("nickname"):
                entries.append({
                    "circuit_key": str(entry.get("circuit_slug") or "").lower(),
                    "turn_number": entry.get("turn_number"),
                    "nickname": str(entry["nickname"]),
                    "marquee": False,
                })
        for entry in self._nicknames:
            if isinstance(entry, dict) and entry.get("nickname"):
                entries.append(entry)

        def _sort_key(item: dict[str, Any]) -> tuple[int, int]:
            same_circuit = 1 if (circuit_slug and item.get("circuit_key") == circuit_slug) else 0
            return (-same_circuit, -len(str(item.get("nickname", ""))))

        return sorted(entries, key=_sort_key)

    def find_corner_in_query(
        self,
        query: str,
        circuit_query: str | int | None = None,
        extract_unknown_phrase: bool = True,
        year: int | None = None,
    ) -> str | None:
        """
        Dynamically identify a corner reference in natural-language user text without
        relying on hardcoded corner lists. Checks:
        1. Curated & runtime-learned corner aliases (e.g. Copse, Maggotts, 130R, Pouhon)
        2. Explicit numeric turn references ('Turn 9', 'Curva 4', 'T12')
        3. Arbitrary corner phrasing ('through <Corner Name> at ...') so ResearchAgent
           can look up and learn previously unseen corner names on the fly.
        """
        q = (query or "").strip().lower()
        if not q:
            return None

        circuit_info = self.get_circuit_info(circuit_query, year=year) if circuit_query else None
        circuit_slug = circuit_info["slug"] if circuit_info else (str(circuit_query).lower() if circuit_query else None)

        driver_surnames = {
            "verstappen", "norris", "hamilton", "leclerc", "piastri", "alonso", "sainz", "russell",
            "perez", "antonelli", "bearman", "hadjar", "bortoleto", "lawson", "tsunoda", "albon",
            "schumacher", "senna", "prost", "lauda", "mansell", "piquet", "hakkinen", "raikkonen",
            "vettel", "bottas", "ricciardo", "massa", "button", "rosberg", "webber", "barrichello",
            "coulthard", "ocon", "gasly", "hulkenberg", "magnussen", "stroll", "colapinto", "doohan",
            "fittipaldi", "berger", "alesi", "hill", "villeneuve", "clark", "fangio", "stewart",
        }
        try:
            from backend.app.data.duckdb_manager import get_duckdb_manager
            if not hasattr(self, "_driver_surnames_cache"):
                rows = get_duckdb_manager().get_connection().execute(
                    "SELECT DISTINCT lower(surname) FROM drivers WHERE surname IS NOT NULL"
                ).fetchall()
                self._driver_surnames_cache = {str(r[0]).strip() for r in rows if r and r[0]}
            driver_surnames |= self._driver_surnames_cache
        except Exception:
            pass

        # 1. Dynamic lookup across all curated + learned nicknames (BEFORE numeric regexes)
        for entry in self._iter_known_corner_entries(circuit_slug=circuit_slug):
            nick = str(entry.get("nickname") or "").strip()
            nick_lower = nick.lower()
            if not nick_lower:
                continue
            entry_circuit = str(entry.get("circuit_key") or "").lower()
            # Guard bare driver-surname nicknames (e.g. Sakhir Turn 1 "Schumacher") from matching driver comparisons elsewhere
            if nick_lower in driver_surnames:
                if circuit_slug and entry_circuit and entry_circuit != circuit_slug:
                    continue
                if not re.search(
                    rf"\b(?:turn|corner|curva|through|into)\s+{re.escape(nick_lower)}\b|\b{re.escape(nick_lower)}\s+(?:corner|turn|chicane|bend|s)\b",
                    q,
                ):
                    continue
            if re.search(rf"(?<![a-z0-9]){re.escape(nick_lower)}(?![a-z0-9])", q):
                return nick

        # 2. Generic turn/corner number ('Turn 9', 'Corner 5', 'Curva 3', 'T1', '5th turn')
        m_turn = re.search(r"\b(?:turn|corner|curva|t)\s*(\d+)\b", q)
        if not m_turn:
            m_turn = re.search(r"\b(\d+)(?:st|nd|rd|th)\s*(?:turn|corner)\b", q)
        if m_turn:
            return f"Turn {m_turn.group(1)}"

        if not extract_unknown_phrase:
            return None

        # 3. Extract uncached corner phrase ('through <Corner>', 'in <Corner> corner/of <Circuit>')
        non_corner_tokens = driver_surnames | {
            "the", "a", "an", "lap", "full lap", "entire lap", "whole lap", "telemetry", "qualifying",
            "race", "sprint", "practice", "fp1", "fp2", "fp3", "session", "sector", "traffic",
        }
        phrase_patterns = [
            r"\b(?:through|into)\s+(?:the\s+)?([a-z0-9][a-z0-9'\-\s]{1,35}?)(?=\s+(?:at|in|on|during|for|of|gp|grand\s+prix|\d{4})\b|$)",
            r"\b(?:in|at)\s+(?:the\s+)?([a-z0-9][a-z0-9'\-\s]{1,35}?)\s+(?:corner|of\s+[a-z])",
        ]
        for pat in phrase_patterns:
            m_phrase = re.search(pat, q)
            if not m_phrase:
                continue
            candidate = m_phrase.group(1).strip(" .,?!")
            candidate_norm = re.sub(r"\b(?:corner|turn)\b", "", candidate).strip()
            if (
                candidate_norm
                and candidate_norm not in non_corner_tokens
                and candidate not in non_corner_tokens
                and not re.fullmatch(r"\d{4}", candidate_norm)
                and self.get_circuit_info(candidate_norm) is None
            ):
                return candidate.title()

        return None

    def resolve_default_corner(
        self,
        circuit_query: str | int,
        fallback: str | None = None,
        year: int | None = None,
    ) -> str:
        """
        Return the default corner for a circuit follow-up (e.g. 'What about Suzuka?')
        from corner_nicknames.json / learned_aliases / fallback, never hardcoded in orchestrator.
        """
        circuit_info = self.get_circuit_info(circuit_query, year=year)
        circuit_slug = circuit_info["slug"] if circuit_info else str(circuit_query).lower()

        for entry in self._nicknames:
            if entry.get("circuit_key") == circuit_slug and entry.get("marquee"):
                return str(entry["nickname"])

        if fallback:
            return fallback

        for entry in self._iter_known_corner_entries(circuit_slug=circuit_slug):
            if entry.get("circuit_key") == circuit_slug:
                return str(entry["nickname"])

        return "Turn 1"

    def learn_alias(
        self,
        circuit_slug: str,
        nickname: str,
        turn_number: int,
        distance_m: float = 0.0,
        source: str = "web_verified",
    ) -> None:
        """Persist a new discovered corner alias to learned_aliases.json."""
        alias_key = f"{circuit_slug.lower()}:{nickname.strip().lower()}"
        with self._lock:
            self._learned_aliases[alias_key] = {
                "circuit_slug": circuit_slug.lower(),
                "nickname": nickname.strip(),
                "turn_number": turn_number,
                "distance_m": distance_m,
                "source": source,
            }
            try:
                self.learned_aliases_file.parent.mkdir(parents=True, exist_ok=True)
                with open(self.learned_aliases_file, "w", encoding="utf-8") as f:
                    json.dump(self._learned_aliases, f, indent=2)
                logger.info(f"Learned alias saved: {alias_key} -> Turn {turn_number}")
            except Exception as e:
                logger.error(f"Failed to persist learned alias {alias_key}: {e}")


# Singleton instance
_engine_instance: CircuitCornerEngine | None = None
_engine_lock = threading.Lock()


def get_circuit_corner_engine() -> CircuitCornerEngine:
    """Get or initialize singleton CircuitCornerEngine."""
    global _engine_instance
    with _engine_lock:
        if _engine_instance is None:
            _engine_instance = CircuitCornerEngine()
        return _engine_instance
