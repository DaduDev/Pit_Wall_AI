"""
OpenF1 REST API Client & Persistent Disk Cache for PitWall AI.
Replaces paywalled FastF1 live timing with OpenF1 (https://api.openf1.org/v1/)
for free, unauthenticated telemetry from 2023 onward.

Features:
- Persistent disk caching in ./data/openf1_cache/ (instant repeat queries)
- Lightweight rate limiter (<= 2.5 req/sec, max 28 req/min, 429 exponential backoff)
- Free unauthenticated access to sessions, drivers, laps, car_data, location, stints, position, pit
- Timestamp alignment via pd.merge_asof (UTC)
- Cumulative Distance integration (Speed * dt) scaled to circuit lap length
- Native team colors from OpenF1 drivers.team_colour
"""

from collections import deque
import hashlib
import json
import logging
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta

import httpx
import numpy as np
import pandas as pd

from backend.app.config import settings

logger = logging.getLogger(__name__)

# Standard circuit lap lengths in meters for normalization
CIRCUIT_LENGTHS_M = {
    "silverstone": 5891.0,
    "spa": 7004.0,
    "spa-francorchamps": 7004.0,
    "monza": 5793.0,
    "monaco": 3337.0,
    "monte carlo": 3337.0,
    "suzuka": 5807.0,
    "zandvoort": 4259.0,
    "red_bull_ring": 4318.0,
    "spielberg": 4318.0,
    "catalunya": 4657.0,
    "barcelona": 4657.0,
    "hungaroring": 4381.0,
    "marina_bay": 4940.0,
    "singapore": 4940.0,
    "cota": 5513.0,
    "austin": 5513.0,
    "interlagos": 4309.0,
    "sao paulo": 4309.0,
    "são paulo": 4309.0,
    "yas_marina": 5281.0,
    "abu_dhabi": 5281.0,
    "bahrain": 5412.0,
    "sakhir": 5412.0,
    "jeddah": 6174.0,
    "melbourne": 5278.0,
    "albert_park": 5278.0,
    "baku": 6003.0,
    "miami": 5412.0,
    "montreal": 4361.0,
    "villeneuve": 4361.0,
    "las_vegas": 6201.0,
    "losail": 5419.0,
    "lusail": 5419.0,
    "qatar": 5419.0,
    "imola": 4909.0,
    "shanghai": 5451.0,
    "mexico_city": 4304.0,
}

# Grand Prix / Circuit aliases for flexible entity resolution
CIRCUIT_ALIASES = {
    # Canada / Montreal
    "canadian": "montreal",
    "canada": "montreal",
    "montreal": "montreal",
    "montréal": "montreal",
    "villeneuve": "montreal",
    "circuit gilles villeneuve": "montreal",
    "gilles villeneuve": "montreal",
    "gilles-villeneuve": "montreal",
    # Great Britain / Silverstone
    "british": "silverstone",
    "britain": "silverstone",
    "silverstone": "silverstone",
    "great britain": "silverstone",
    "united kingdom": "silverstone",
    "uk": "silverstone",
    "england": "silverstone",
    # Belgium / Spa
    "belgian": "spa-francorchamps",
    "belgium": "spa-francorchamps",
    "spa": "spa-francorchamps",
    "spa-francorchamps": "spa-francorchamps",
    "francorchamps": "spa-francorchamps",
    # Italy / Monza
    "italian": "monza",
    "italy": "monza",
    "monza": "monza",
    "autodromo nazionale di monza": "monza",
    # Japan / Suzuka
    "japanese": "suzuka",
    "japan": "suzuka",
    "suzuka": "suzuka",
    # Netherlands / Zandvoort
    "dutch": "zandvoort",
    "netherlands": "zandvoort",
    "zandvoort": "zandvoort",
    "holland": "zandvoort",
    # Monaco
    "monaco": "monte carlo",
    "monte carlo": "monte carlo",
    "monte-carlo": "monte carlo",
    # Brazil / Interlagos
    "brazilian": "interlagos",
    "brazil": "interlagos",
    "interlagos": "interlagos",
    "sao paulo": "interlagos",
    "são paulo": "interlagos",
    "autódromo josé carlos pace": "interlagos",
    "jose carlos pace": "interlagos",
    # Austria / Spielberg
    "austrian": "spielberg",
    "austria": "spielberg",
    "spielberg": "spielberg",
    "red bull ring": "spielberg",
    "red_bull_ring": "spielberg",
    # Bahrain / Sakhir
    "bahrain": "sakhir",
    "sakhir": "sakhir",
    # Saudi Arabia / Jeddah
    "saudi": "jeddah",
    "saudi arabia": "jeddah",
    "saudi arabian": "jeddah",
    "jeddah": "jeddah",
    # Australia / Melbourne
    "australian": "melbourne",
    "australia": "melbourne",
    "melbourne": "melbourne",
    "albert park": "melbourne",
    # Azerbaijan / Baku
    "azerbaijan": "baku",
    "baku": "baku",
    # Miami
    "miami": "miami",
    # Emilia Romagna / Imola
    "emilia": "imola",
    "emilia romagna": "imola",
    "emilia-romagna": "imola",
    "imola": "imola",
    "san marino": "imola",
    "enzo e dino ferrari": "imola",
    # Spain / Catalunya
    "spanish": "catalunya",
    "spain": "catalunya",
    "catalunya": "catalunya",
    "barcelona": "catalunya",
    "circuit de barcelona-catalunya": "catalunya",
    # Hungary / Hungaroring
    "hungarian": "hungaroring",
    "hungary": "hungaroring",
    "hungaroring": "hungaroring",
    "budapest": "hungaroring",
    # Singapore
    "singapore": "singapore",
    "marina bay": "singapore",
    # United States / Austin
    "united states": "austin",
    "usa": "austin",
    "us": "austin",
    "cota": "austin",
    "austin": "austin",
    "circuit of the americas": "austin",
    # Mexico / Mexico City
    "mexico": "mexico city",
    "mexican": "mexico city",
    "mexico city": "mexico city",
    "hermanos rodriguez": "mexico city",
    "autódromo hermanos rodríguez": "mexico city",
    "rodriguez": "mexico city",
    # Las Vegas
    "las vegas": "las vegas",
    "vegas": "las vegas",
    # Qatar / Lusail
    "qatar": "lusail",
    "lusail": "lusail",
    "losail": "lusail",
    # Abu Dhabi / Yas Marina
    "abu dhabi": "yas marina circuit",
    "yas marina": "yas marina circuit",
    "yas marina circuit": "yas marina circuit",
    "yas island": "yas marina circuit",
    # China / Shanghai
    "chinese": "shanghai",
    "china": "shanghai",
    "shanghai": "shanghai",
}

# Session type mapping
SESSION_TYPE_MAP = {
    "q": "Qualifying",
    "qualifying": "Qualifying",
    "r": "Race",
    "race": "Race",
    "fp1": "Practice 1",
    "practice 1": "Practice 1",
    "fp2": "Practice 2",
    "practice 2": "Practice 2",
    "fp3": "Practice 3",
    "practice 3": "Practice 3",
    "sq": "Sprint Qualifying",
    "sprint qualifying": "Sprint Qualifying",
    "sprint shootout": "Sprint Qualifying",
    "sprint": "Sprint",
}


class OpenF1Client:
    """
    HTTP client for the free OpenF1 REST API with disk caching and rate limiting.
    """

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        base_url: Optional[str] = None,
        min_request_interval: float = 0.42,  # ~2.38 req/s
        max_requests_per_minute: int = 28,   # Safe margin under OpenF1 30 req/min cap
    ):
        self.seed_cache_dir = Path(settings.OPENF1_CACHE_DIR)
        self._allow_seed_cache = cache_dir is None
        self.cache_dir = Path(cache_dir) if cache_dir is not None else settings.get_openf1_runtime_cache_dir()
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            logger.warning(f"OpenF1 runtime cache mkdir skipped ({self.cache_dir}): {e}")
        self.base_url = (base_url or settings.OPENF1_BASE_URL).rstrip("/")
        self.min_interval = min_request_interval
        self.max_per_minute = max_requests_per_minute

        self._lock = threading.Lock()
        self._last_request_time = 0.0
        self._request_timestamps: deque = deque()

    def _get_cache_path(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        base_dir: Optional[Path] = None,
    ) -> Path:
        """Generates deterministic safe filename for local JSON cache with session key isolation."""
        target_dir = base_dir or self.cache_dir
        param_str = ""
        prefix = endpoint
        if params:
            sorted_items = sorted((str(k), str(v)) for k, v in params.items())
            param_str = "_".join(f"{k}={v}" for k, v in sorted_items)
            if "session_key" in params:
                prefix = f"{endpoint}_session_key={params['session_key']}"

        # If simple and short, use readable name; otherwise hash
        safe_param_slug = re.sub(r'[^a-zA-Z0-9_\-=]', '_', param_str)
        if len(safe_param_slug) <= 80 and not any(c in param_str for c in "><:?*|\""):
            filename = f"{endpoint}_{safe_param_slug}.json" if safe_param_slug else f"{endpoint}.json"
        else:
            h = hashlib.md5(param_str.encode("utf-8")).hexdigest()[:12]
            # Maintain backward compatibility with existing cached files
            legacy_file = target_dir / f"{endpoint}_{h}.json"
            if legacy_file.exists():
                return legacy_file
            filename = f"{prefix}_{h}.json"

        return target_dir / filename

    def _wait_for_rate_limit(self):
        """Enforces <= 2.5 req/sec and <= 28 req/min rate limits."""
        with self._lock:
            now = time.time()

            # 1. Purge timestamps older than 60 seconds
            while self._request_timestamps and now - self._request_timestamps[0] > 60.0:
                self._request_timestamps.popleft()

            # 2. Per-minute limit check
            if len(self._request_timestamps) >= self.max_per_minute:
                oldest = self._request_timestamps[0]
                sleep_sec = max(0.0, 60.0 - (now - oldest) + 0.1)
                logger.info(f"OpenF1 rate limit guard: reached {len(self._request_timestamps)} req/min. Sleeping {sleep_sec:.2f}s...")
                time.sleep(sleep_sec)
                now = time.time()

            # 3. Per-second interval check
            elapsed_since_last = now - self._last_request_time
            if elapsed_since_last < self.min_interval:
                time.sleep(self.min_interval - elapsed_since_last)

            now = time.time()
            self._last_request_time = now
            self._request_timestamps.append(now)

    def get(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        use_cache: bool = True,
        max_retries: int = 3,
    ) -> Any:
        """
        Executes GET request against OpenF1 API with cache-first lookup and 429 backoff retry.
        """
        cache_path = self._get_cache_path(endpoint, params, base_dir=self.cache_dir)

        # 1. Cache hit (runtime writable cache first, then bundled read-only seed cache)
        if use_cache:
            candidate_paths = [cache_path]
            if self._allow_seed_cache:
                seed_path = self._get_cache_path(endpoint, params, base_dir=self.seed_cache_dir)
                if seed_path != cache_path:
                    candidate_paths.append(seed_path)
            for candidate in candidate_paths:
                if candidate.exists():
                    try:
                        with open(candidate, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        return data
                    except Exception as e:
                        logger.warning(f"Failed to read cache file {candidate}: {e}")

        # 2. Network fetch with rate-limiter and retry
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}

        last_err = None
        for attempt in range(max_retries + 1):
            self._wait_for_rate_limit()
            try:
                with httpx.Client(timeout=20.0) as client:
                    resp = client.get(url, params=clean_params)

                if resp.status_code == 200:
                    data = resp.json()
                    # Cache successful response
                    try:
                        self.cache_dir.mkdir(parents=True, exist_ok=True)
                        with open(cache_path, "w", encoding="utf-8") as f:
                            json.dump(data, f)
                    except Exception as ce:
                        logger.warning(f"Could not write cache file {cache_path}: {ce}")
                    return data

                elif resp.status_code in (401, 403):
                    detail = ""
                    try:
                        payload = resp.json()
                        if isinstance(payload, dict):
                            detail = str(payload.get("detail") or payload.get("message") or "").strip()
                    except Exception:
                        detail = (resp.text or "").strip()[:240]
                    reason = (
                        detail
                        or "OpenF1 temporarily restricts unauthenticated telemetry access while a live F1 session is in progress."
                    )
                    raise RuntimeError(
                        f"OpenF1 upstream API rejected unauthenticated request (HTTP {resp.status_code}): {reason} "
                        "Cached telemetry sessions still work offline; please retry uncached telemetry once the live F1 session ends, "
                        "or ask historical race/qualifying/standings questions (1950–2024+ via DuckDB) in the meantime."
                    )

                elif resp.status_code == 429:
                    retry_after = 2.0 * (2 ** attempt)
                    if "Retry-After" in resp.headers:
                        try:
                            retry_after = float(resp.headers["Retry-After"])
                        except ValueError:
                            pass
                    logger.warning(f"OpenF1 429 rate limit hit. Backing off for {retry_after}s (attempt {attempt + 1}/{max_retries})...")
                    time.sleep(retry_after)
                    continue

                elif resp.status_code == 404:
                    # Session or lap not found
                    return []

                else:
                    resp.raise_for_status()

            except RuntimeError:
                raise
            except Exception as e:
                last_err = e
                if attempt < max_retries:
                    wait_sec = 1.0 * (2 ** attempt)
                    logger.warning(f"OpenF1 request error: {e}. Retrying in {wait_sec}s...")
                    time.sleep(wait_sec)
                else:
                    logger.error(f"OpenF1 request failed after {max_retries + 1} attempts for {url}: {e}")

        raise RuntimeError(f"OpenF1 request failed for {endpoint}: {last_err}") from last_err

    # -------------------------------------------------------------
    # Core Endpoint Wrappers
    # -------------------------------------------------------------

    def get_sessions(
        self,
        year: Optional[int] = None,
        circuit_short_name: Optional[str] = None,
        country_name: Optional[str] = None,
        session_name: Optional[str] = None,
        session_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetches F1 sessions from OpenF1."""
        params: Dict[str, Any] = {}
        if year is not None:
            params["year"] = year
        if circuit_short_name is not None:
            params["circuit_short_name"] = circuit_short_name
        if country_name is not None:
            params["country_name"] = country_name
        if session_name is not None:
            params["session_name"] = session_name
        if session_type is not None:
            params["session_type"] = session_type

        data = self.get("sessions", params)
        return data if isinstance(data, list) else []

    def get_drivers(self, session_key: int) -> List[Dict[str, Any]]:
        """Fetches driver details for a given session."""
        data = self.get("drivers", {"session_key": session_key})
        return data if isinstance(data, list) else []

    def get_laps(
        self,
        session_key: int,
        driver_number: Optional[int] = None,
        lap_number: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Fetches lap timings for a session / driver."""
        params: Dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        if lap_number is not None:
            params["lap_number"] = lap_number
        data = self.get("laps", params)
        return data if isinstance(data, list) else []

    def get_car_data(
        self,
        session_key: int,
        driver_number: int,
        date_start: str,
        date_end: str,
    ) -> List[Dict[str, Any]]:
        """Fetches high-frequency telemetry channels (Speed, Throttle, Brake, Gear, RPM, DRS)."""
        params = {
            "session_key": session_key,
            "driver_number": driver_number,
            "date>": date_start,
            "date<": date_end,
        }
        data = self.get("car_data", params)
        return data if isinstance(data, list) else []

    def get_location(
        self,
        session_key: int,
        driver_number: int,
        date_start: str,
        date_end: str,
    ) -> List[Dict[str, Any]]:
        """Fetches high-frequency GPS coordinates (X, Y, Z)."""
        params = {
            "session_key": session_key,
            "driver_number": driver_number,
            "date>": date_start,
            "date<": date_end,
        }
        data = self.get("location", params)
        return data if isinstance(data, list) else []

    def get_stints(self, session_key: int, driver_number: Optional[int] = None) -> List[Dict[str, Any]]:
        """Fetches stint details and tyre compound data."""
        params: Dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        data = self.get("stints", params)
        return data if isinstance(data, list) else []

    def get_position(self, session_key: int, driver_number: Optional[int] = None) -> List[Dict[str, Any]]:
        """Fetches driver running positions during session."""
        params: Dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        data = self.get("position", params)
        return data if isinstance(data, list) else []

    def get_pit(self, session_key: int, driver_number: Optional[int] = None) -> List[Dict[str, Any]]:
        """Fetches pit stop details."""
        params: Dict[str, Any] = {"session_key": session_key}
        if driver_number is not None:
            params["driver_number"] = driver_number
        data = self.get("pit", params)
        return data if isinstance(data, list) else []

    def get_session_result(self, session_key: int) -> List[Dict[str, Any]]:
        """Fetches official session classification (2023–present) from OpenF1."""
        data = self.get("session_result", {"session_key": session_key})
        return data if isinstance(data, list) else []

    def get_championship_drivers(self, session_key: int) -> List[Dict[str, Any]]:
        """Fetches World Drivers' Championship standings snapshot after a race session."""
        data = self.get("championship_drivers", {"session_key": session_key})
        return data if isinstance(data, list) else []

    # -------------------------------------------------------------
    # High-Level Telemetry Resolution & Processing
    # -------------------------------------------------------------

    def resolve_session(
        self,
        year: int,
        grand_prix: str,
        session_type: str = "Q",
    ) -> Optional[Dict[str, Any]]:
        """
        Resolves a session record from year, circuit/grand prix name, and session type.
        """
        all_sessions = self.get_sessions(year=year)
        if not all_sessions:
            return None

        # Normalize target session type
        target_session = SESSION_TYPE_MAP.get(session_type.lower().strip(), "Qualifying")

        # Normalize target circuit
        clean_gp = grand_prix.lower().strip()
        matched_circuit_key = None
        # Sort aliases by length descending so longer phrases match first
        for alias in sorted(CIRCUIT_ALIASES.keys(), key=len, reverse=True):
            if alias in clean_gp:
                matched_circuit_key = CIRCUIT_ALIASES[alias]
                break
        if not matched_circuit_key:
            matched_circuit_key = clean_gp

        # Filter candidate sessions
        candidates = []
        for s in all_sessions:
            circ = (s.get("circuit_short_name") or "").lower()
            country = (s.get("country_name") or "").lower()
            loc = (s.get("location") or "").lower()

            if (
                matched_circuit_key in circ
                or circ in matched_circuit_key
                or matched_circuit_key in country
                or country in matched_circuit_key
                or matched_circuit_key in loc
                or loc in matched_circuit_key
            ):
                candidates.append(s)

        if not candidates:
            # Fallback: token match on meaningful non-stop words (ignore generic words like 'circuit', 'autodromo', 'grand', 'prix')
            stop_words = {"circuit", "autodromo", "autódromo", "international", "grand", "prix", "track", "street", "park", "ring"}
            words = [w for w in re.split(r'\W+', clean_gp) if len(w) > 3 and w not in stop_words]
            for s in all_sessions:
                circ = (s.get("circuit_short_name") or "").lower()
                country = (s.get("country_name") or "").lower()
                loc = (s.get("location") or "").lower()
                if any(w in circ or w in country or w in loc for w in words):
                    candidates.append(s)

        # Match session type within candidates
        for s in candidates:
            s_name = s.get("session_name", "")
            s_type = s.get("session_type", "")
            if (
                target_session.lower() in s_name.lower()
                or target_session.lower() in s_type.lower()
                or s_type.lower() == target_session.lower()
            ):
                return s

        return candidates[0] if candidates else None

    def resolve_top_session_drivers(
        self,
        year: int,
        grand_prix: str,
        session_type: str = "Q",
        exclude: Optional[str] = None,
        limit: int = 2,
    ) -> List[str]:
        """
        Dynamically identify the fastest drivers in an OpenF1 session by best valid timed lap.
        Used when a user asks e.g. 'Who was faster in Turn 5 of Suzuka?' without naming drivers.
        """
        session = self.resolve_session(year=year, grand_prix=grand_prix, session_type=session_type)
        if not session:
            raise ValueError(f"Could not find OpenF1 session for {year} {grand_prix} '{session_type}'")

        session_key = session["session_key"]
        drivers = self.get_drivers(session_key=session_key)
        laps = self.get_laps(session_key=session_key)
        if not drivers or not laps:
            raise ValueError(f"No driver/lap classification available in OpenF1 session {session_key}")

        num_to_code: Dict[int, str] = {}
        for d in drivers:
            num = d.get("driver_number")
            acr = (d.get("name_acronym") or "").strip().upper()
            if num is not None and acr:
                num_to_code[int(num)] = acr

        best_by_driver: Dict[str, float] = {}
        for lap in laps:
            dur = lap.get("lap_duration")
            num = lap.get("driver_number")
            if dur is None or num is None or lap.get("date_start") is None:
                continue
            if lap.get("is_pit_out_lap", False):
                continue
            code = num_to_code.get(int(num))
            if not code:
                continue
            dur_f = float(dur)
            if dur_f > 0 and (code not in best_by_driver or dur_f < best_by_driver[code]):
                best_by_driver[code] = dur_f

        if not best_by_driver:
            for lap in laps:
                dur = lap.get("lap_duration")
                num = lap.get("driver_number")
                if dur is None or num is None:
                    continue
                code = num_to_code.get(int(num))
                if code:
                    dur_f = float(dur)
                    if dur_f > 0 and (code not in best_by_driver or dur_f < best_by_driver[code]):
                        best_by_driver[code] = dur_f

        excl_upper = exclude.strip().upper() if exclude else None
        ranked = [
            code
            for code, _ in sorted(best_by_driver.items(), key=lambda kv: kv[1])
            if code != excl_upper
        ]
        return ranked[:limit]

    def load_openf1_driver_lap(
        self,
        year: int,
        grand_prix: str,
        driver_code: str,
        session_type: str = "Q",
        lap_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Loads aligned car channels and GPS coordinates for a driver's lap via OpenF1.
        1. Resolves session
        2. Resolves driver and driver_number
        3. Fetches laps and identifies target (or fastest) lap
        4. Fetches car_data and location across lap interval
        5. Aligns channels via pd.merge_asof (UTC date)
        6. Computes elapsed Time and integrated Distance
        7. Scales Distance to circuit lap length
        """
        # 1. Resolve session
        session = self.resolve_session(year=year, grand_prix=grand_prix, session_type=session_type)
        if not session:
            raise ValueError(f"Could not find OpenF1 session for {year} {grand_prix} '{session_type}'")

        session_key = session["session_key"]
        circuit_name = session.get("circuit_short_name", grand_prix)

        # 2. Resolve driver
        drivers = self.get_drivers(session_key=session_key)
        drv = None
        code_upper = driver_code.strip().upper()

        for d in drivers:
            acronym = (d.get("name_acronym") or "").upper()
            last_name = (d.get("last_name") or "").upper()
            full_name = (d.get("full_name") or "").upper()
            num_str = str(d.get("driver_number", ""))

            if code_upper in (acronym, num_str) or code_upper in last_name or code_upper in full_name:
                drv = d
                break

        if not drv:
            raise ValueError(f"Driver '{driver_code}' not found in OpenF1 session {session_key} ({year} {circuit_name})")

        driver_number = drv["driver_number"]
        team_name = drv.get("team_name", "Unknown")
        team_colour = drv.get("team_colour") or "38BDF8"
        team_color = f"#{team_colour.lstrip('#')}"

        # 3. Fetch laps
        laps = self.get_laps(session_key=session_key, driver_number=driver_number)
        if not laps:
            raise ValueError(f"No laps recorded for {driver_code} in OpenF1 session {session_key}")

        valid_laps = [
            l for l in laps
            if l.get("lap_duration") is not None
            and l.get("date_start") is not None
            and not l.get("is_pit_out_lap", False)
        ]
        if not valid_laps:
            # Fallback to any timed lap if all were flagged as pit-out
            valid_laps = [l for l in laps if l.get("lap_duration") is not None and l.get("date_start") is not None]

        if not valid_laps:
            raise ValueError(f"No valid timed laps for {driver_code} in OpenF1 session {session_key}")

        if lap_number is not None:
            matched_laps = [l for l in valid_laps if l.get("lap_number") == lap_number]
            target_lap = matched_laps[0] if matched_laps else min(valid_laps, key=lambda l: l["lap_duration"])
        else:
            target_lap = min(valid_laps, key=lambda l: l["lap_duration"])

        actual_lap_number = target_lap["lap_number"]
        lap_duration = float(target_lap["lap_duration"])
        t_start_str = target_lap["date_start"]

        # Parse start and end date (+0.5s safety buffer for exit telemetry)
        dt_start = datetime.fromisoformat(t_start_str)
        dt_end = dt_start + timedelta(seconds=lap_duration + 0.5)
        t_end_str = dt_end.isoformat()

        # 4. Fetch car_data & location
        car_raw = self.get_car_data(session_key, driver_number, t_start_str, t_end_str)
        loc_raw = self.get_location(session_key, driver_number, t_start_str, t_end_str)

        if not car_raw:
            raise ValueError(f"No car telemetry data available for {driver_code} on Lap {actual_lap_number}")

        # 5. Build DataFrames & Align by UTC timestamp
        car_df = pd.DataFrame(car_raw)
        car_df["date"] = pd.to_datetime(car_df["date"])
        car_df = car_df.sort_values("date").reset_index(drop=True)

        if loc_raw:
            loc_df = pd.DataFrame(loc_raw)
            loc_df["date"] = pd.to_datetime(loc_df["date"])
            loc_df = loc_df.sort_values("date").reset_index(drop=True)
            merged = pd.merge_asof(
                car_df,
                loc_df[["date", "x", "y", "z"]],
                on="date",
                direction="nearest",
            )
            merged["X"] = merged["x"].fillna(0.0).astype(float)
            merged["Y"] = merged["y"].fillna(0.0).astype(float)
            merged["Z"] = merged["z"].fillna(0.0).astype(float)
        else:
            merged = car_df.copy()
            merged["X"] = 0.0
            merged["Y"] = 0.0
            merged["Z"] = 0.0

        # Channel normalization (null-safe for e.g. 2026 cars where DRS is null)
        def _numeric_channel(col: str, dtype: Any, default: float | int = 0) -> pd.Series:
            if col not in merged:
                return pd.Series(default, index=merged.index, dtype=dtype)
            return pd.to_numeric(merged[col], errors="coerce").fillna(default).astype(dtype)

        merged["Speed"] = _numeric_channel("speed", float, 0.0)
        merged["Throttle"] = _numeric_channel("throttle", float, 0.0)
        merged["Brake"] = np.where(_numeric_channel("brake", float, 0.0) > 0, 100.0, 0.0)
        merged["nGear"] = _numeric_channel("n_gear", int, 0)
        merged["RPM"] = _numeric_channel("rpm", float, 0.0)
        merged["DRS"] = _numeric_channel("drs", int, 0)

        # Elapsed time in seconds
        t0 = merged["date"].iloc[0]
        merged["Time"] = (merged["date"] - t0).dt.total_seconds().to_numpy(dtype=float)

        # 6. Cumulative Distance (Speed in km/h -> m/s integrated over dt)
        speeds_ms = merged["Speed"].to_numpy() * (1000.0 / 3600.0)
        dt = np.diff(merged["Time"].to_numpy(), prepend=0.0)
        dt[0] = 0.0
        merged["Distance"] = np.cumsum(speeds_ms * dt)

        # 7. Scale Distance to standard circuit lap length if available
        circ_key_clean = re.sub(r'[^a-zA-Z0-9]', '', circuit_name.lower())
        target_len = None
        for ck, cl in CIRCUIT_LENGTHS_M.items():
            if re.sub(r'[^a-zA-Z0-9]', '', ck) in circ_key_clean or circ_key_clean in re.sub(r'[^a-zA-Z0-9]', '', ck):
                target_len = cl
                break

        max_dist = merged["Distance"].iloc[-1]
        if target_len and max_dist > 0:
            scale = target_len / max_dist
            merged["Distance"] = merged["Distance"] * scale

        # Tyre compound from stints (non-fatal if stints endpoint unavailable during live session)
        compound = "SOFT"
        try:
            stints = self.get_stints(session_key=session_key, driver_number=driver_number)
        except Exception:
            stints = []
        for s in stints:
            lap_s = s.get("lap_start", 0) or 0
            lap_e = s.get("lap_end", 999) or 999
            if lap_s <= actual_lap_number <= lap_e:
                compound = str(s.get("compound", "SOFT")).upper()
                break

        metadata = {
            "session_key": session_key,
            "event_name": session.get("circuit_short_name", grand_prix),
            "year": year,
            "session_type": session.get("session_name", session_type),
            "driver_code": (drv.get("name_acronym") or driver_code).upper(),
            "driver_number": driver_number,
            "lap_number": actual_lap_number,
            "lap_time": lap_duration,
            "duration_sector_1": target_lap.get("duration_sector_1"),
            "duration_sector_2": target_lap.get("duration_sector_2"),
            "duration_sector_3": target_lap.get("duration_sector_3"),
            "i1_speed": target_lap.get("i1_speed"),
            "i2_speed": target_lap.get("i2_speed"),
            "st_speed": target_lap.get("st_speed"),
            "compound": compound,
            "team": team_name,
            "team_color": team_color,
            "weather": "Dry",
        }

        # Keep clean sorted columns
        cols = ["Distance", "Speed", "Throttle", "Brake", "nGear", "RPM", "DRS", "X", "Y", "Z", "Time"]
        clean_df = merged[cols].drop_duplicates(subset=["Distance"]).sort_values("Distance").reset_index(drop=True)

        return {"telemetry": clean_df, "metadata": metadata}

    @staticmethod
    def _format_duration_or_gap(val: Any, is_gap: bool = False) -> str:
        """Format OpenF1 duration/gap seconds into human timing strings."""
        if val is None or val == "":
            return ""
        if isinstance(val, str):
            return val
        try:
            sec = float(val)
        except (TypeError, ValueError):
            return str(val)
        if sec == 0 and is_gap:
            return "Leader"
        if is_gap:
            return f"+{sec:.3f}s"
        hours = int(sec // 3600)
        rem = sec - hours * 3600
        mins = int(rem // 60)
        secs = rem - mins * 60
        if hours > 0:
            return f"{hours}:{mins:02d}:{secs:06.3f}"
        if mins > 0:
            return f"{mins}:{secs:06.3f}"
        return f"{secs:.3f}s"

    def fetch_session_classification(
        self,
        year: int,
        grand_prix: Optional[str] = None,
        session_type: str = "Race",
        drivers: Optional[List[str]] = None,
        standings_only: bool = False,
        max_season_races: int = 8,
    ) -> Dict[str, Any]:
        """
        Retrieve verified 2023–present race/qualifying classification or championship standings
        directly from OpenF1 REST endpoints (/sessions, /session_result, /drivers, /championship_drivers).
        """
        from datetime import timezone

        now_utc = datetime.now(timezone.utc)
        norm_drivers = [str(d).strip().upper() for d in (drivers or []) if d and not str(d).startswith("AUTO")]

        def _is_completed(sess: Dict[str, Any]) -> bool:
            if sess.get("is_cancelled"):
                return False
            raw_dt = sess.get("date_end") or sess.get("date_start")
            if not raw_dt:
                return False
            try:
                dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt <= now_utc
            except Exception:
                return False

        # Case 1: Specific Grand Prix session classification (e.g., "Who won in Qatar 2026")
        if grand_prix and not standings_only:
            session = self.resolve_session(year=year, grand_prix=grand_prix, session_type=session_type)
            if not session or not _is_completed(session):
                return {"success": False, "rows": [], "summary": "", "sources": []}

            session_key = int(session["session_key"])
            raw_results = self.get_session_result(session_key)
            raw_drivers = self.get_drivers(session_key)
            if not raw_results:
                return {"success": False, "rows": [], "summary": "", "sources": []}

            drv_map: Dict[int, Dict[str, Any]] = {}
            for d in raw_drivers:
                if d.get("driver_number") is not None:
                    drv_map[int(d["driver_number"])] = d

            gp_label = f"{session.get('country_name') or grand_prix} Grand Prix"
            s_name = session.get("session_name") or session_type
            s_date = str(session.get("date_start") or "")[:10]

            rows: List[Dict[str, Any]] = []
            for r in sorted(raw_results, key=lambda x: (x.get("position") is None, x.get("position") or 999)):
                num = r.get("driver_number")
                d_info = drv_map.get(int(num), {}) if num is not None else {}
                acr = (d_info.get("name_acronym") or str(num or "")).upper()
                full_name = d_info.get("full_name") or (
                    f"{d_info.get('first_name', '')} {d_info.get('last_name', '')}".strip()
                ) or acr
                # Normalize OpenF1 "Lando NORRIS" -> "Lando Norris" while keeping non-empty name
                if d_info.get("first_name") and d_info.get("last_name"):
                    full_name = f"{d_info['first_name']} {d_info['last_name']}".strip()
                pos = r.get("position")
                status = "DSQ" if r.get("dsq") else ("DNS" if r.get("dns") else ("DNF" if r.get("dnf") else "Finished"))
                gap_str = self._format_duration_or_gap(r.get("gap_to_leader"), is_gap=True)
                dur_raw = r.get("duration")
                if isinstance(dur_raw, list):
                    best_q = [x for x in dur_raw if x]
                    dur_val = self._format_duration_or_gap(best_q[-1], is_gap=False) if best_q else ""
                else:
                    dur_val = self._format_duration_or_gap(dur_raw, is_gap=False)
                finish_disp = dur_val if (pos == 1 and dur_val) else (gap_str or dur_val or status)

                rows.append(
                    {
                        "year": year,
                        "grand_prix": gp_label,
                        "circuit": session.get("circuit_short_name") or grand_prix,
                        "session_type": s_name,
                        "date": s_date,
                        "position": pos,
                        "driver_name": full_name,
                        "driver_code": acr,
                        "constructor": d_info.get("team_name") or "Unknown",
                        "points": r.get("points") if r.get("points") is not None else 0,
                        "laps": r.get("number_of_laps"),
                        "finish_time": finish_disp,
                        "status": status,
                        "session_key": session_key,
                    }
                )

            if norm_drivers:
                filtered = [row for row in rows if row.get("driver_code") in norm_drivers]
                # Keep requested drivers plus race winner (P1) when comparing
                if filtered:
                    p1 = rows[0] if rows else None
                    combined = list(filtered)
                    if p1 and p1 not in combined:
                        combined.insert(0, p1)
                    rows_out = combined[:10]
                else:
                    rows_out = rows[:10]
            else:
                rows_out = rows[:10]

            winner = rows[0] if rows else {}
            p2 = rows[1] if len(rows) > 1 else {}
            p3 = rows[2] if len(rows) > 2 else {}
            summary = (
                f"At the {year} {gp_label} ({s_name}, {s_date}), "
                f"{winner.get('driver_name')} ({winner.get('constructor')}) took P1"
                + (f" in {winner.get('finish_time')}" if winner.get("finish_time") else "")
                + (f", followed by {p2.get('driver_name')} ({p2.get('finish_time')})" if p2 else "")
                + (f" and {p3.get('driver_name')} ({p3.get('finish_time')})" if p3 else "")
                + "."
            )
            return {
                "success": bool(rows_out),
                "rows": rows_out,
                "summary": summary,
                "session_key": session_key,
                "sources": [
                    {
                        "title": f"OpenF1 Official Classification — {year} {gp_label} ({s_name})",
                        "url": f"https://api.openf1.org/v1/session_result?session_key={session_key}",
                    }
                ],
            }

        # Case 2: Season standings or driver season performance (2023–present)
        race_sessions = [
            s
            for s in (self.get_sessions(year=year, session_type="Race") or [])
            if (s.get("session_name") or "").lower() == "race" and _is_completed(s)
        ]
        race_sessions.sort(key=lambda s: str(s.get("date_start") or ""))
        if not race_sessions:
            return {"success": False, "rows": [], "summary": "", "sources": []}

        latest_race = race_sessions[-1]
        latest_sk = int(latest_race["session_key"])
        latest_drivers = self.get_drivers(latest_sk)
        drv_map = {int(d["driver_number"]): d for d in latest_drivers if d.get("driver_number") is not None}

        if standings_only or not norm_drivers:
            champ_rows = self.get_championship_drivers(latest_sk)
            if champ_rows:
                out_rows: List[Dict[str, Any]] = []
                for c in sorted(champ_rows, key=lambda x: (x.get("position_current") is None, x.get("position_current") or 999)):
                    num = c.get("driver_number")
                    d_info = drv_map.get(int(num), {}) if num is not None else {}
                    full_name = (
                        f"{d_info.get('first_name', '')} {d_info.get('last_name', '')}".strip()
                        or d_info.get('full_name')
                        or str(num)
                    )
                    out_rows.append(
                        {
                            "year": year,
                            "grand_prix": f"Through {latest_race.get('country_name', '')}",
                            "position": c.get("position_current"),
                            "driver_name": full_name,
                            "driver_code": (d_info.get("name_acronym") or "").upper(),
                            "constructor": d_info.get("team_name") or "Unknown",
                            "points": c.get("points_current"),
                        }
                    )
                leader = out_rows[0] if out_rows else {}
                return {
                    "success": bool(out_rows),
                    "rows": out_rows[:15],
                    "summary": (
                        f"In the {year} Drivers' Championship (through {latest_race.get('country_name')}), "
                        f"{leader.get('driver_name')} ({leader.get('constructor')}) leads with {leader.get('points')} points."
                    ),
                    "session_key": latest_sk,
                    "sources": [
                        {
                            "title": f"OpenF1 {year} Championship Standings",
                            "url": f"https://api.openf1.org/v1/championship_drivers?session_key={latest_sk}",
                        }
                    ],
                }

        # Driver season performance across recent completed races
        target_code = norm_drivers[0] if norm_drivers else ""
        season_rows: List[Dict[str, Any]] = []
        recent_races = list(reversed(race_sessions[-max_season_races:]))
        for sess in recent_races:
            sk = int(sess["session_key"])
            s_drivers = self.get_drivers(sk)
            s_res = self.get_session_result(sk)
            s_map = {int(d["driver_number"]): d for d in s_drivers if d.get("driver_number") is not None}
            for r in s_res:
                num = r.get("driver_number")
                d_info = s_map.get(int(num), {}) if num is not None else {}
                acr = (d_info.get("name_acronym") or "").upper()
                if acr != target_code:
                    continue
                full_name = (
                    f"{d_info.get('first_name', '')} {d_info.get('last_name', '')}".strip()
                    or d_info.get("full_name")
                    or acr
                )
                gp_label = f"{sess.get('country_name') or sess.get('circuit_short_name')} Grand Prix"
                season_rows.append(
                    {
                        "year": year,
                        "grand_prix": gp_label,
                        "date": str(sess.get("date_start") or "")[:10],
                        "position": r.get("position"),
                        "driver_name": full_name,
                        "driver_code": acr,
                        "constructor": d_info.get("team_name") or "Unknown",
                        "points": r.get("points") if r.get("points") is not None else 0,
                        "status": "DSQ" if r.get("dsq") else ("DNS" if r.get("dns") else ("DNF" if r.get("dnf") else "Finished")),
                    }
                )
                break

        if not season_rows:
            return {"success": False, "rows": [], "summary": "", "sources": []}

        # Include championship position summary if available
        champ_note = ""
        for c in (self.get_championship_drivers(latest_sk) or []):
            num = c.get("driver_number")
            d_info = drv_map.get(int(num), {}) if num is not None else {}
            if (d_info.get("name_acronym") or "").upper() == target_code:
                champ_note = f" Championship standing: P{c.get('position_current')} with {c.get('points_current')} points."
                break

        drv_disp = season_rows[0].get("driver_name") or target_code
        summary = (
            f"{drv_disp} ({season_rows[0].get('constructor')}) recent {year} Grand Prix results "
            f"across {len(season_rows)} completed rounds.{champ_note}"
        )
        return {
            "success": True,
            "rows": season_rows,
            "summary": summary,
            "session_key": latest_sk,
            "sources": [
                {
                    "title": f"OpenF1 {year} Race Classifications — {drv_disp}",
                    "url": f"https://api.openf1.org/v1/session_result?session_key={latest_sk}",
                }
            ],
        }


# Global singleton instance
_openf1_client: Optional[OpenF1Client] = None


def get_openf1_client() -> OpenF1Client:
    """Returns application-wide singleton OpenF1Client."""
    global _openf1_client
    if _openf1_client is None:
        _openf1_client = OpenF1Client()
    return _openf1_client
