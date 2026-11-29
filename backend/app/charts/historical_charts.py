"""
Historical Chart Builders for PitWall AI.
Constructs Plotly JSON specifications for Bar charts, Line charts,
Horizontal ranking charts, and classification tables adhering to the #0B0F17 dark HUD standard.
"""

import re
from typing import Any, Dict, List, Optional
from backend.app.charts.plotly_theme import get_hud_layout_template, HUD_ACCENT_RED


def build_horizontal_ranking_bar_chart(
    title: str,
    categories: List[str],
    values: List[Any],
    metric_name: str = "Metric",
    row_data: Optional[List[Dict[str, Any]]] = None,
    marker_color: str = HUD_ACCENT_RED,
) -> Dict[str, Any]:
    """
    Builds a horizontal ranking bar chart (orientation='h', sorted top-to-bottom)
    with values formatted cleanly outside the bars and rich hover tooltips.
    """
    layout = get_hud_layout_template()
    metric_title = metric_name.replace("_", " ").title()

    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "xaxis": {
            **layout["xaxis"],
            "title": {"text": metric_title, "font": {"color": "#94A3B8"}},
        },
        "yaxis": {
            **layout["yaxis"],
            "autorange": "reversed",  # Rank #1 displayed at the top
            "tickfont": {"color": "#FFFFFF", "size": 12, "family": "Inter, sans-serif"},
        },
        "margin": {"l": 160, "r": 70, "t": 50, "b": 45},
    })
    if len(categories) <= 2:
        layout["height"] = 250
        layout["bargap"] = 0.55

    # Determine if metric is percentage
    is_percentage = any(kw in metric_name.lower() or kw in title.lower() for kw in ["percentage", "rate", "pct", "%"])

    formatted_texts = []
    hover_texts = []

    for idx, (cat, val) in enumerate(zip(categories, values)):
        # Format text label displayed outside the bar
        if is_percentage and isinstance(val, (int, float)):
            formatted_texts.append(f"{val:.1f}%")
        elif isinstance(val, int):
            formatted_texts.append(f"{val:,}")
        elif isinstance(val, float):
            formatted_texts.append(f"{val:.2f}" if val < 1 else f"{val:.1f}")
        else:
            formatted_texts.append(str(val) if val is not None else "")

        # Format hover tooltip
        if row_data and idx < len(row_data):
            r = row_data[idx]
            if "wins" in r and "total_starts" in r:
                hover_texts.append(
                    f"<b>{cat}</b><br>{metric_title}: {val}%<br>({r.get('wins', 0)} wins / {r.get('total_starts', 0)} starts)"
                )
            elif "wins" in r:
                hover_texts.append(f"<b>{cat}</b><br>{metric_title}: {val}<br>Wins: {r.get('wins', 0)}")
            else:
                hover_texts.append(f"<b>{cat}</b><br>{metric_title}: {val}")
        else:
            hover_texts.append(f"<b>{cat}</b><br>{metric_title}: {val}")

    resolved_color = "#38BDF8" if (len(categories) == 1 and marker_color == HUD_ACCENT_RED) else marker_color
    trace: Dict[str, Any] = {
        "type": "bar",
        "orientation": "h",
        "y": categories,
        "x": values,
        "text": formatted_texts,
        "textposition": "outside",
        "textfont": {"color": "#FFFFFF", "family": "JetBrains Mono, monospace", "size": 11},
        "hovertext": hover_texts,
        "hoverinfo": "text",
        "marker": {
            "color": resolved_color,
            "line": {"color": "#1E293B", "width": 1},
        },
    }
    if len(categories) <= 2:
        trace["width"] = 0.42

    return {
        "chart_type": "bar",
        "spec": {
            "data": [trace],
            "layout": layout,
            "config": {"responsive": True, "displayModeBar": False},
        },
        "caption": title,
    }


def build_bar_chart(
    title: str,
    x: List[Any],
    y: List[Any],
    x_title: str = "",
    y_title: str = "",
    marker_color: str = HUD_ACCENT_RED,
) -> Dict[str, Any]:
    """Builds a standard vertical bar chart."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "xaxis": {**layout["xaxis"], "title": {"text": x_title, "font": {"color": "#94A3B8"}}},
        "yaxis": {**layout["yaxis"], "title": {"text": y_title, "font": {"color": "#94A3B8"}}},
    })

    trace = {
        "type": "bar",
        "x": x,
        "y": y,
        "marker": {
            "color": marker_color,
            "line": {"color": "#1E293B", "width": 1},
        },
        "text": [str(val) for val in y],
        "textposition": "auto",
        "textfont": {"color": "#FFFFFF", "family": "JetBrains Mono, monospace"},
        "hoverinfo": "x+y",
    }

    return {
        "chart_type": "bar",
        "spec": {
            "data": [trace],
            "layout": layout,
            "config": {"responsive": True, "displayModeBar": False},
        },
        "caption": title,
    }


def build_line_chart(
    title: str,
    x: List[Any],
    y: List[Any],
    x_title: str = "",
    y_title: str = "",
    line_color: str = "#38BDF8",
    name: str = "Series",
) -> Dict[str, Any]:
    """Builds a continuous trend line chart with markers."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "xaxis": {**layout["xaxis"], "title": {"text": x_title, "font": {"color": "#94A3B8"}}},
        "yaxis": {**layout["yaxis"], "title": {"text": y_title, "font": {"color": "#94A3B8"}}},
    })

    trace = {
        "type": "scatter",
        "mode": "lines+markers",
        "x": x,
        "y": y,
        "name": name,
        "line": {"color": line_color, "width": 2.5, "shape": "spline"},
        "marker": {"color": line_color, "size": 6},
        "hoverinfo": "x+y",
    }

    return {
        "chart_type": "line",
        "spec": {
            "data": [trace],
            "layout": layout,
            "config": {"responsive": True, "displayModeBar": False},
        },
        "caption": title,
    }


def build_classification_table(
    title: str,
    headers: List[str],
    rows: List[List[Any]],
) -> Dict[str, Any]:
    """Builds a dark HUD Plotly table visualization."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "margin": {"l": 20, "r": 20, "t": 50, "b": 20},
    })

    num_cols = len(headers)
    column_values = [[] for _ in range(num_cols)]
    for row in rows:
        for idx in range(num_cols):
            val = row[idx] if idx < len(row) else ""
            column_values[idx].append(str(val) if val is not None else "-")

    trace = {
        "type": "table",
        "header": {
            "values": [f"<b>{h.upper()}</b>" for h in headers],
            "fill": {"color": "#1E293B"},
            "align": "left",
            "font": {"family": "JetBrains Mono, monospace", "size": 12, "color": "#FFFFFF"},
            "height": 30,
        },
        "cells": {
            "values": column_values,
            "fill": {"color": ["#0B0F17", "#121824"]},
            "align": "left",
            "font": {"family": "Inter, sans-serif", "size": 12, "color": "#E2E8F0"},
            "height": 26,
        },
    }

    return {
        "chart_type": "table",
        "spec": {
            "data": [trace],
            "layout": layout,
            "config": {"responsive": True, "displayModeBar": False},
        },
        "caption": title,
    }


def pick_ranking_metric_column(sql: str, columns: List[str], data: List[Dict[str, Any]]) -> Optional[str]:
    """
    Picks the target value/metric column intelligently:
    1. Prefers column referenced in SQL ORDER BY.
    2. Matches prioritized keywords (percentage, rate, wins, points, avg).
    3. Excludes structural identifiers and non-ranking metrics (race_id, driver_id, total_starts).
    """
    numeric_cols = [
        c for c in columns
        if any(_coerce_float(row.get(c)) is not None for row in data[:10])
    ]
    EXCLUDED_METRICS = {
        "race_id", "driver_id", "constructor_id", "circuit_id", "status_id",
        "year", "round", "grid", "position", "rank", "stop", "lap", "number"
    }
    candidate_metrics = [c for c in numeric_cols if c.lower() not in EXCLUDED_METRICS]
    if not candidate_metrics:
        return None

    # Step 1: Check SQL ORDER BY clause
    order_by_match = re.search(r"ORDER\s+BY\s+([a-zA-Z0-9_\(\)]+)", sql, re.IGNORECASE)
    if order_by_match:
        raw_order_col = order_by_match.group(1).strip().lower()
        for c in candidate_metrics:
            if c.lower() == raw_order_col or raw_order_col.endswith(c.lower()):
                return c

    # Step 2: Match against prioritized ranking metric keywords
    PRIORITY_KEYWORDS = [
        "fastest_lap_kph", "fastestlapspeed", "speed", "kph", "mph",
        "win_percentage", "win_pct", "win_rate", "percentage", "rate", "pct",
        "wins", "victories", "podiums", "points", "poles", "fastest_laps",
        "avg", "average", "metric_value", "value",
    ]
    for kw in PRIORITY_KEYWORDS:
        for c in candidate_metrics:
            if kw in c.lower():
                return c

    # Step 3: If starts is present with other metrics, deprioritize starts
    non_starts = [c for c in candidate_metrics if "start" not in c.lower()]
    if non_starts:
        return non_starts[0]

    return candidate_metrics[0]


def pick_category_label_column(columns: List[str], data: List[Dict[str, Any]]) -> Optional[str]:
    """
    Selects category label column without NULLs:
    Prefers driver_name, constructor, circuit, country, or combined forename/surname.
    Never picks driver_code when a full name column exists.
    """
    lower_cols = {c.lower(): c for c in columns}

    for key in [
        "driver_name", "driver", "constructor_name", "constructor", "team",
        "circuit_name", "circuit", "grand_prix", "country"
    ]:
        if key in lower_cols:
            return lower_cols[key]

    if "forename" in lower_cols and "surname" in lower_cols:
        return "__combined_forename_surname__"

    if "surname" in lower_cols:
        return lower_cols["surname"]

    non_code_text = [
        c for c in columns
        if c.lower() != "driver_code" and any(isinstance(row.get(c), str) for row in data[:5])
    ]
    if non_code_text:
        return non_code_text[0]

    return lower_cols.get("driver_code")


def get_clean_label(row: Dict[str, Any], label_col: str, index: int) -> str:
    """Extracts and coalesces category label so Plotly never groups entries under 'None'."""
    if label_col == "__combined_forename_surname__":
        val = f"{row.get('forename', '')} {row.get('surname', '')}".strip()
    else:
        val = row.get(label_col)

    if val is None or str(val).strip() in ("", "None", "NULL"):
        if row.get("driver_name"):
            return str(row["driver_name"])
        if row.get("forename") or row.get("surname"):
            return f"{row.get('forename', '')} {row.get('surname', '')}".strip()
        if row.get("constructor"):
            return str(row["constructor"])
        if row.get("driver_id"):
            return f"Driver #{row['driver_id']}"
        return f"Entry #{index + 1}"

    return str(val).strip()


def _attach_historical_metadata(
    chart_dict: Optional[Dict[str, Any]],
    sql: str,
    columns: List[str],
    data: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not chart_dict:
        return None
    m_year = re.search(r"\b(19\d\d|20\d\d)\b", sql)
    extracted_year = int(m_year.group(1)) if m_year else (data[0].get("year") if data and "year" in data[0] else None)
    gp_name = None
    if data and "grand_prix" in data[0]:
        gp_name = data[0].get("grand_prix")

    hist_meta = {
        "domain": "historical",
        "year": extracted_year,
        "grand_prix": gp_name,
        "session_name": "Official Classification" if any("position" in c.lower() for c in columns) else "Historical Records",
        "mode_label": "Historical Analytics • DuckDB",
        "drivers": [],
        "track_status": None,
    }
    chart_dict["metadata"] = hist_meta
    if "spec" in chart_dict and isinstance(chart_dict["spec"], dict):
        chart_dict["spec"]["metadata"] = hist_meta
    return chart_dict


def auto_build_historical_chart(
    sql: str,
    columns: List[str],
    data: List[Dict[str, Any]],
    title_hint: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Intelligently determines and constructs the most informative Plotly visualization
    for historical query results based on returned columns and SQL intent.
    """
    if not data or not columns:
        return None

    title = title_hint or "Formula 1 Historical Query Results"
    lower_cols = [c.lower() for c in columns]

    # Pattern 1: Classification table (explicit finish order when no speed/numeric comparison metric dominates)
    has_speed_col = any(c in ("fastest_lap_kph", "fastestlapspeed") for c in lower_cols) and any(
        _coerce_float(r.get("fastest_lap_kph") or r.get("fastestLapSpeed")) is not None for r in data[:5]
    )
    if "position" in lower_cols and len(columns) >= 6 and not has_speed_col and not any(kw in sql.lower() for kw in ["group by", "count("]):
        display_cols = [c for c in columns if c.lower() in [
            "position", "driver_name", "driver_code", "surname", "constructor", "grid", "points", "status", "finish_time"
        ]]
        if not display_cols:
            display_cols = columns[:7]

        headers = [c.replace("_", " ").title() for c in display_cols]
        rows = [[row.get(c) for c in display_cols] for row in data[:20]]
        return _attach_historical_metadata(build_classification_table(title, headers, rows), sql, columns, data)

    # Pattern 2: Time-series / Trend over Years (only when multiple distinct seasons/years exist)
    year_col = next((c for c in columns if c.lower() == "year" or "season" in c.lower()), None)
    distinct_years = (
        len({row.get(year_col) for row in data if row.get(year_col) is not None})
        if year_col
        else 0
    )
    if year_col and distinct_years >= 2:
        metric_col = pick_ranking_metric_column(sql, columns, data)
        if metric_col and metric_col != year_col:
            x_vals = [row.get(year_col) for row in data]
            y_vals = [row.get(metric_col) for row in data]
            return _attach_historical_metadata(
                build_line_chart(
                    title=title,
                    x=x_vals,
                    y=y_vals,
                    x_title="Season Year",
                    y_title=metric_col.replace("_", " ").title(),
                    name=metric_col.replace("_", " ").title(),
                ),
                sql,
                columns,
                data,
            )

    # Pattern 3: Driver / Team / Circuit Leaderboard & Rankings (Horizontal Bar Chart)
    label_col = pick_category_label_column(columns, data)
    metric_col = pick_ranking_metric_column(sql, columns, data)

    if label_col and metric_col:
        # Filter rows that actually have a numeric value for metric_col when possible
        plottable = [r for r in data if _coerce_float(r.get(metric_col)) is not None] or data
        top_data = plottable[:15]
        clean_categories = [get_clean_label(row, label_col, idx) for idx, row in enumerate(top_data)]
        metric_values = [_coerce_float(row.get(metric_col)) for row in top_data]

        return _attach_historical_metadata(
            build_horizontal_ranking_bar_chart(
                title=title,
                categories=clean_categories,
                values=metric_values,
                metric_name=_humanize_metric_label(metric_col, top_data),
                row_data=top_data,
            ),
            sql,
            columns,
            top_data,
        )

    # Fallback to Table for any result with <= 8 columns
    if len(columns) <= 8:
        headers = [c.replace("_", " ").title() for c in columns]
        rows = [[row.get(c) for c in columns] for row in data[:20]]
        return _attach_historical_metadata(build_classification_table(title, headers, rows), sql, columns, data)

    return None


def detect_requested_chart_format(user_query: str, explicit_format: Optional[str] = None) -> str:
    """
    Detect explicit user-requested visualization format from natural language or override.
    Returns one of: 'auto', 'horizontal_bar', 'bar', 'line', 'scatter', 'pie', 'table', 'kpi', 'radar'.
    """
    if explicit_format:
        norm = explicit_format.strip().lower()
        if norm in {"horizontal_bar", "bar", "line", "scatter", "pie", "table", "kpi", "radar", "auto"}:
            return norm

    q = (user_query or "").lower()
    if not q:
        return "auto"

    if re.search(r"\bhorizontal\s+bar\b", q):
        return "horizontal_bar"
    if re.search(r"\b(?:bar\s+(?:chart|graph|plot)|bars|as\s+a\s+bar)\b", q):
        return "bar"
    if re.search(r"\b(?:line\s+(?:chart|graph|plot)|trend\s*line|as\s+a\s+line)\b", q):
        return "line"
    if re.search(r"\b(?:scatter\s*(?:plot|chart|graph)?|dot\s*plot)\b", q):
        return "scatter"
    if re.search(r"\b(?:pie\s*(?:chart|graph)?|donut\s*(?:chart|graph)?)\b", q):
        return "pie"
    if re.search(r"\b(?:data\s*table|as\s+(?:a\s+)?table|in\s+table\s+format|tabular)\b", q):
        return "table"
    if re.search(r"\b(?:kpi\s*(?:card)?|summary\s+card|stat\s+card)\b", q):
        return "kpi"
    if re.search(r"\b(?:radar\s*(?:chart|plot)?|spider\s*(?:chart|plot)?)\b", q):
        return "radar"
    return "auto"


def build_pie_chart(
    title: str,
    labels: List[Any],
    values: List[Any],
) -> Dict[str, Any]:
    """Build a dark HUD Plotly donut/pie chart."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "xaxis": {"visible": False},
        "yaxis": {"visible": False},
        "margin": {"l": 30, "r": 30, "t": 55, "b": 30},
    })
    palette = ["#E10600", "#38BDF8", "#22C55E", "#F59E0B", "#A855F7", "#EC4899", "#14B8A6", "#F97316"]
    trace = {
        "type": "pie",
        "labels": labels,
        "values": values,
        "hole": 0.35,
        "marker": {"colors": palette[: len(labels)], "line": {"color": "#0B0F17", "width": 2}},
        "textinfo": "label+percent",
        "textfont": {"color": "#FFFFFF", "family": "JetBrains Mono, monospace", "size": 11},
    }
    return {
        "chart_type": "pie",
        "spec": {"data": [trace], "layout": layout, "config": {"responsive": True, "displayModeBar": False}},
        "caption": title,
    }


def build_scatter_chart(
    title: str,
    x: List[Any],
    y: List[Any],
    x_title: str = "",
    y_title: str = "",
    labels: Optional[List[str]] = None,
    color: str = "#38BDF8",
) -> Dict[str, Any]:
    """Build a dark HUD Plotly scatter plot."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "xaxis": {**layout["xaxis"], "title": {"text": x_title, "font": {"color": "#94A3B8"}}},
        "yaxis": {**layout["yaxis"], "title": {"text": y_title, "font": {"color": "#94A3B8"}}},
    })
    trace: Dict[str, Any] = {
        "type": "scatter",
        "mode": "markers+text" if labels and len(labels) <= 12 else "markers",
        "x": x,
        "y": y,
        "text": labels,
        "textposition": "top center",
        "textfont": {"color": "#E2E8F0", "size": 10},
        "marker": {"color": color, "size": 10, "line": {"color": "#FFFFFF", "width": 1}},
    }
    return {
        "chart_type": "scatter",
        "spec": {"data": [trace], "layout": layout, "config": {"responsive": True, "displayModeBar": False}},
        "caption": title,
    }


def build_radar_chart(
    title: str,
    categories: List[str],
    series: Dict[str, List[float]],
) -> Dict[str, Any]:
    """Build a dark HUD Plotly radar (scatterpolar) chart for multi-metric comparison."""
    layout = get_hud_layout_template()
    layout.update({
        "title": {
            "text": title,
            "font": {"color": "#FFFFFF", "size": 15, "family": "Inter, sans-serif"},
            "x": 0.02,
        },
        "polar": {
            "bgcolor": "#0B0F17",
            "radialaxis": {"visible": True, "gridcolor": "#1E293B", "tickfont": {"color": "#94A3B8"}},
            "angularaxis": {"gridcolor": "#1E293B", "tickfont": {"color": "#E2E8F0"}},
        },
        "xaxis": {"visible": False},
        "yaxis": {"visible": False},
    })
    colors = ["#E10600", "#38BDF8", "#22C55E", "#F59E0B"]
    traces = []
    closed_cats = list(categories) + ([categories[0]] if categories else [])
    for idx, (name, vals) in enumerate(series.items()):
        closed_vals = list(vals) + ([vals[0]] if vals else [])
        c = colors[idx % len(colors)]
        traces.append({
            "type": "scatterpolar",
            "r": closed_vals,
            "theta": closed_cats,
            "fill": "toself",
            "name": name,
            "line": {"color": c, "width": 2},
        })
    return {
        "chart_type": "radar",
        "spec": {"data": traces, "layout": layout, "config": {"responsive": True, "displayModeBar": False}},
        "caption": title,
    }


def _humanize_metric_label(metric_col: str, rows: List[Dict[str, Any]]) -> str:
    """Format an axis/legend label cleanly with units when present."""
    low = metric_col.lower()
    if low in {"fastest_lap_kph", "fastestlapspeed"}:
        return "Fastest Lap Speed (km/h)"
    unit = next((str(r.get("unit")).strip() for r in rows if isinstance(r, dict) and r.get("unit")), "")
    base = "Speed" if low == "metric_value" and "km/h" in unit.lower() else metric_col.replace("_", " ").title()
    if base.lower() == "metric value":
        base = "Measured Value"
    return f"{base} ({unit})" if unit and f"({unit.lower()})" not in base.lower() else base


def _coerce_float(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = re.sub(r"[^0-9.\-]", "", val.strip())
        if cleaned and cleaned not in {".", "-", "-."}:
            try:
                return float(cleaned)
            except ValueError:
                return None
    return None


def build_custom_format_chart(
    data: List[Dict[str, Any]],
    columns: List[str],
    chart_format: str,
    title: str,
    sql: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Build a Plotly figure matching an explicit user format ('bar', 'horizontal_bar',
    'line', 'scatter', 'pie', 'radar') from tabular rows.
    """
    if not data or chart_format not in {"bar", "horizontal_bar", "line", "scatter", "pie", "radar"}:
        return None

    cols = columns or list(data[0].keys())
    excluded = {"race_id", "driver_id", "constructor_id", "circuit_id", "status_id", "round", "year"}
    label_col = pick_category_label_column(cols, data) or cols[0]
    numeric_cols = [
        c for c in cols
        if c.lower() not in excluded
        and c != label_col
        and any(_coerce_float(row.get(c)) is not None for row in data[:10])
    ]

    # For time-series line/scatter, use year/season/lap on X ONLY if it actually varies across >=2 distinct values
    x_col = label_col
    year_col = next((c for c in cols if c.lower() in {"year", "season", "lap"}), None)
    distinct_x_series = (
        len({row.get(year_col) for row in data if row.get(year_col) is not None})
        if year_col
        else 0
    )
    if chart_format in {"line", "scatter"} and year_col and distinct_x_series >= 2:
        x_col = year_col

    # Prefer genuine performance/ranking metric over positional or identifier columns
    metric_col = pick_ranking_metric_column(sql, cols, data)
    if not metric_col or metric_col == x_col:
        non_id_nums = [
            c for c in numeric_cols
            if c != x_col and c.lower() not in {"grid", "position", "rank", "stop", "lap", "number"}
        ]
        fallback_nums = [c for c in numeric_cols if c != x_col]
        metric_col = (
            non_id_nums[0]
            if non_id_nums
            else (fallback_nums[0] if fallback_nums else None)
        )
    if not metric_col:
        return None

    plottable = [row for row in data if _coerce_float(row.get(metric_col)) is not None] or data
    sliced = plottable[:20]
    x_vals = [get_clean_label(row, x_col, i) if x_col == label_col else row.get(x_col) for i, row in enumerate(sliced)]
    y_vals = [_coerce_float(row.get(metric_col)) or 0.0 for row in sliced]
    metric_label = _humanize_metric_label(metric_col, sliced)
    x_label = "Driver" if x_col in {"driver_name", "driver", "driver_code", "surname"} else x_col.replace("_", " ").title()

    if chart_format == "horizontal_bar":
        built = build_horizontal_ranking_bar_chart(title=title, categories=[str(v) for v in x_vals], values=y_vals, metric_name=metric_label, row_data=sliced)
    elif chart_format == "bar":
        built = build_bar_chart(title=title, x=x_vals, y=y_vals, x_title=x_label, y_title=metric_label)
    elif chart_format == "line":
        built = build_line_chart(title=title, x=x_vals, y=y_vals, x_title=x_label, y_title=metric_label, name=metric_label)
    elif chart_format == "scatter":
        labels = [get_clean_label(row, label_col, i) for i, row in enumerate(sliced)]
        built = build_scatter_chart(title=title, x=x_vals, y=y_vals, x_title=x_label, y_title=metric_label, labels=labels)
    elif chart_format == "pie":
        pos_pairs = [(str(lbl), max(0.0, val)) for lbl, val in zip(x_vals, y_vals) if val > 0]
        if not pos_pairs:
            pos_pairs = [(str(lbl), abs(val)) for lbl, val in zip(x_vals, y_vals)]
        built = build_pie_chart(title=title, labels=[p[0] for p in pos_pairs], values=[p[1] for p in pos_pairs])
    else:  # radar
        radar_cols = [c for c in numeric_cols if c != year_col][:5] or [metric_col]
        cats = [c.replace("_", " ").title() for c in radar_cols]
        series_map: Dict[str, List[float]] = {}
        for i, row in enumerate(sliced[:4]):
            sname = get_clean_label(row, label_col, i)
            series_map[sname] = [_coerce_float(row.get(c)) or 0.0 for c in radar_cols]
        built = build_radar_chart(title=title, categories=cats, series=series_map)

    return _attach_historical_metadata(built, sql, cols, sliced)
