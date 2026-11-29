"""
Direct Historical & OpenF1 Telemetry REST APIs for PitWall AI.
Handles queries covered by DuckDB (1950–2024) and OpenF1 (2023–present) directly
without Retrieval or Verification agent overhead, passing outputs straight to
the Visualization Agent.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.auth.dependencies import get_current_user
from backend.app.a2a.artifact_store import get_artifact_store
from backend.app.a2a.agents.presentation_agent import get_presentation_agent
from backend.app.agent.tools.corner_compare import compare_corner_telemetry
from backend.app.agent.tools.strategy import analyze_tyre_stints
from backend.app.agent.tools.telemetry import compare_full_lap_telemetry
from backend.app.data.circuit_corners import get_circuit_corner_engine
from backend.app.data.historical_service import get_historical_service

router = APIRouter(tags=["Direct Data & Telemetry APIs"])


class DirectHistoricalRequest(BaseModel):
    question: Optional[str] = None
    sql: Optional[str] = None
    chart_title: Optional[str] = None
    chart_format: Optional[str] = None


class DirectCornerRequest(BaseModel):
    year: int
    grand_prix: str
    corner: str
    driver_1: str = "AUTO_P1"
    driver_2: str = "AUTO_P2"
    session_type: str = "Q"
    chart_format: Optional[str] = None


class DirectFullLapRequest(BaseModel):
    year: int
    grand_prix: str
    driver_1: str
    driver_2: str
    session_type: str = "Q"
    chart_format: Optional[str] = None


class DirectTyreStintRequest(BaseModel):
    year: int
    grand_prix: str
    drivers: list[str]
    session_type: str = "Race"
    chart_format: Optional[str] = None


@router.post("/api/historical/query")
async def direct_historical_query(
    req: DirectHistoricalRequest,
    _user: Any = Depends(get_current_user),
) -> Dict[str, Any]:
    """Direct DuckDB historical query + Visualization Agent rendering."""
    res = get_historical_service().execute_query(
        question=req.question,
        sql=req.sql,
        chart_title=req.chart_title or req.question or "",
    )
    if not res.get("success"):
        raise HTTPException(status_code=404, detail=res.get("error") or "No matching historical records")

    viz = get_presentation_agent().render_visualization(
        dataset_id=res["dataset_id"],
        user_query=req.question or req.chart_title or "",
        domain="historical_sql",
        summary=res.get("summary", ""),
        display_preferences={"chart_format": req.chart_format} if req.chart_format else None,
    )
    return {**res, "chart": viz}


@router.post("/api/telemetry/compare-corners")
async def direct_corner_compare(
    req: DirectCornerRequest,
    _user: Any = Depends(get_current_user),
) -> Dict[str, Any]:
    """Direct OpenF1 (2023+) corner telemetry comparison + Visualization Agent rendering."""
    if req.year < 2023:
        raise HTTPException(
            status_code=422,
            detail="Direct OpenF1 telemetry covers 2023–present. Use /api/chat/stream for Retrieval + Verification agent handling.",
        )

    corner_res = get_circuit_corner_engine().resolve_corner(req.grand_prix, req.corner, year=req.year)
    if not corner_res.get("resolved"):
        raise HTTPException(status_code=404, detail=corner_res.get("hint") or f"Corner '{req.corner}' not recognized.")

    try:
        base_res = compare_corner_telemetry(
            year=req.year,
            grand_prix=req.grand_prix,
            corner=str(corner_res.get("turn_number") or req.corner),
            driver1=req.driver_1,
            driver2=req.driver_2,
            session_type=req.session_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    dataset_id = get_artifact_store().put(
        data={
            "metrics": base_res.get("metrics"),
            "chart_spec": base_res.get("chart", {}).get("spec"),
            "minimap_spec": base_res.get("minimap", {}).get("spec"),
            "metadata": base_res.get("chart", {}).get("metadata"),
        },
        metadata={"domain": "corner_telemetry", "year": req.year, "grand_prix": req.grand_prix},
        ttl_seconds=3600,
    )
    viz = get_presentation_agent().render_visualization(
        dataset_id=dataset_id,
        user_query=f"Compare through {req.corner} at {req.year} {req.grand_prix}",
        domain="corner_telemetry",
        summary=base_res.get("summary", ""),
        display_preferences={"chart_format": req.chart_format} if req.chart_format else None,
    )
    return {"success": True, "dataset_id": dataset_id, "metrics": base_res.get("metrics"), "chart": viz}


@router.post("/api/telemetry/compare-lap")
async def direct_full_lap_compare(
    req: DirectFullLapRequest,
    _user: Any = Depends(get_current_user),
) -> Dict[str, Any]:
    """Direct OpenF1 (2023+) full-lap comparison + Visualization Agent rendering."""
    if req.year < 2023:
        raise HTTPException(
            status_code=422,
            detail="Direct OpenF1 telemetry covers 2023–present. Use /api/chat/stream for Retrieval + Verification agent handling.",
        )
    try:
        base_res = compare_full_lap_telemetry(
            year=req.year,
            grand_prix=req.grand_prix,
            driver1=req.driver_1,
            driver2=req.driver_2,
            session_type=req.session_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    dataset_id = get_artifact_store().put(
        data={
            "metrics": base_res.get("metrics"),
            "chart_spec": base_res.get("chart", {}).get("spec"),
            "metadata": base_res.get("chart", {}).get("metadata"),
        },
        metadata={"domain": "full_lap_telemetry", "year": req.year, "grand_prix": req.grand_prix},
        ttl_seconds=3600,
    )
    viz = get_presentation_agent().render_visualization(
        dataset_id=dataset_id,
        user_query=f"Full lap {req.driver_1} vs {req.driver_2} {req.year} {req.grand_prix}",
        domain="full_lap_telemetry",
        summary=base_res.get("summary", ""),
        display_preferences={"chart_format": req.chart_format} if req.chart_format else None,
    )
    return {"success": True, "dataset_id": dataset_id, "metrics": base_res.get("metrics"), "chart": viz}


@router.post("/api/telemetry/tyre-stints")
async def direct_tyre_stints(
    req: DirectTyreStintRequest,
    _user: Any = Depends(get_current_user),
) -> Dict[str, Any]:
    """Direct OpenF1 (2023+) tyre stint degradation + Visualization Agent rendering."""
    if req.year < 2023:
        raise HTTPException(
            status_code=422,
            detail="Direct OpenF1 telemetry covers 2023–present. Use /api/chat/stream for Retrieval + Verification agent handling.",
        )
    try:
        base_res = analyze_tyre_stints(
            year=req.year,
            grand_prix=req.grand_prix,
            drivers=req.drivers,
            session_type=req.session_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    dataset_id = get_artifact_store().put(
        data={
            "stints": base_res.get("stints"),
            "chart_spec": base_res.get("chart", {}).get("spec"),
            "metadata": base_res.get("chart", {}).get("metadata"),
        },
        metadata={"domain": "tyre_degradation", "year": req.year, "grand_prix": req.grand_prix},
        ttl_seconds=3600,
    )
    viz = get_presentation_agent().render_visualization(
        dataset_id=dataset_id,
        user_query=f"Tyre stints {req.year} {req.grand_prix}",
        domain="tyre_degradation",
        summary=base_res.get("summary", ""),
        display_preferences={"chart_format": req.chart_format} if req.chart_format else None,
    )
    return {"success": True, "dataset_id": dataset_id, "stints": base_res.get("stints"), "chart": viz}
