"""BikeOps dashboard (Streamlit) — Mission 1 (live board) and Mission 3 (estimated lost trips).

Reads only data/published/current.json and the Parquet files of the run it points to (interface I4):
never DuckDB, never raw files. Layout: docs/PRODUCT.md §4. Refreshes every 60 s; data age is computed from
the current clock, outside any cache, so a stopped collector visibly degrades freshness.

Design: theme in .streamlit/config.toml; chart colors below follow the dataviz reference palette. Light and
dark each have their own validated steps (picked from the viewer's theme, not flipped). Status colors mean
state only and always come with a label; every chart has a table view.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from common.settings import load_settings

settings = load_settings()
st.set_page_config(page_title="BikeOps — live board", page_icon=":material/pedal_bike:", layout="wide")

FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
MAP_STATES = ["Empty", "Full", "Empty and full", "Service restricted", "Unknown / stale", "OK"]
MAX_FEED_AGE_S = 300  # dbt var max_feed_age_seconds
MAX_COLLECTION_AGE_S = 120  # dbt var max_collection_age_seconds


@dataclass(frozen=True)
class Look:
    """One mode's colors. Map states: red/blue/aqua pass the palette checks (CVD, normal vision) per mode."""

    dark: bool
    ink: str
    ink2: str
    grid: str
    surface: str
    accent: str
    states: dict
    timeline: dict
    basemap: str
    land: str
    water: str


LIGHT = Look(
    dark=False,
    ink="#191919",
    ink2="#666666",
    grid="#e7e7e7",
    surface="#ffffff",
    accent="#257de0",
    states={
        "Empty": "#dc3c3d",
        "Full": "#257de0",
        "Empty and full": "#00b894",
        "Service restricted": "#474747",
        "Unknown / stale": "#9c9c9c",
        "OK": "#cfcfcf",
    },
    timeline={
        "EMPTY": "#dc3c3d",
        "AVAILABLE": "#cfcfcf",
        "UNKNOWN": "#efefef",
        "RENTALS_DISABLED": "#474747",
        "INACTIVE": "#474747",
    },
    basemap="carto-positron",
    land="#f2f2f2",
    water="#dde8f3",
)
DARK = Look(
    dark=True,
    ink="#efefef",
    ink2="#9c9c9c",
    grid="#2e2e2e",
    surface="#191919",
    accent="#338ced",
    states={
        "Empty": "#dc3c3d",
        "Full": "#338ced",
        "Empty and full": "#00a888",
        "Service restricted": "#bdbdbd",
        "Unknown / stale": "#7a7a7a",
        "OK": "#4a4a4a",
    },
    timeline={
        "EMPTY": "#dc3c3d",
        "AVAILABLE": "#4a4a4a",
        "UNKNOWN": "#2a2a2a",
        "RENTALS_DISABLED": "#bdbdbd",
        "INACTIVE": "#bdbdbd",
    },
    basemap="carto-darkmatter",
    land="#202020",
    water="#14202c",
)

st.html(
    """<style>
    .block-container {padding-top: 2.2rem; padding-bottom: 3rem;}
    [data-testid="stMetricValue"] {font-variant-numeric: proportional-nums; font-weight: 600;
        font-size: clamp(1.35rem, 2.2vw, 2.25rem); line-height: 1.2;}
    [data-testid="stMetricLabel"] p {font-size: 0.82rem;}
    /* KPI tiles: wrap a long label or value instead of cutting it to "233…" in a narrow window */
    [data-testid="stMetricValue"] [data-testid="stMarkdownContainer"],
    [data-testid="stMetricLabel"] [data-testid="stMarkdownContainer"] {
        overflow: visible; text-overflow: clip; white-space: normal;}
    [data-testid="stMetricValue"] p, [data-testid="stMetricLabel"] p {white-space: normal;}
    h1 {letter-spacing: -0.01em;}
    </style>"""
)


def current_look() -> Look:
    theme = getattr(st.context, "theme", None)
    return DARK if theme is not None and theme.type == "dark" else LIGHT


@st.cache_data(show_spinner=False)
def load_run(run_id: str) -> dict:
    """Every published table of one run (I4); a table the run doesn't have is an empty frame."""
    run_dir = settings.published_dir / run_id
    tables = {"meta": json.loads((run_dir / "run_metadata.json").read_text())}
    for name in (
        "live_board",
        "pipeline_health",
        "lost_trips_station_day",
        "lost_trips_segment",
        "station_interval",
    ):
        path = run_dir / f"{name}.parquet"
        tables[name] = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    return tables


def ny_time(ts) -> str:
    if ts is None or pd.isna(ts):
        return ""
    return pd.Timestamp(ts).tz_localize("UTC").tz_convert(settings.business_timezone).strftime("%H:%M")


def ny_stamp(ts) -> str:
    """NY time, with the date when it is not today (the trip history is months old)."""
    if ts is None or pd.isna(ts):
        return ""
    local = pd.Timestamp(ts).tz_localize("UTC").tz_convert(settings.business_timezone)
    today = pd.Timestamp.now(tz=settings.business_timezone).date()
    return local.strftime("%H:%M" if local.date() == today else "%Y-%m-%d %H:%M")


def status_of(row) -> str:
    if row.rental_state == "UNKNOWN" or row.return_state == "UNKNOWN":
        return "Unknown / stale"
    if row.rental_state in ("INACTIVE", "RENTALS_DISABLED") or row.return_state == "RETURNS_DISABLED":
        return "Service restricted"
    if row.rental_state == "EMPTY" and row.return_state == "FULL":
        return "Empty and full"
    if row.rental_state == "EMPTY":
        return "Empty"
    if row.return_state == "FULL":
        return "Full"
    return "OK"


def age_text(seconds: float | None) -> str:
    if seconds is None or pd.isna(seconds):
        return "n/a"
    seconds = int(seconds)
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds // 60} min"
    return f"{seconds / 3600:.1f} h"


def since_text(ts, unknown: bool) -> str:
    if ts is None or pd.isna(ts):
        return ""
    local = pd.Timestamp(ts).tz_localize("UTC").tz_convert(settings.business_timezone)
    return ("observed since " if unknown else "since ") + local.strftime("%H:%M")


def styled(fig: go.Figure, look: Look, height: int) -> go.Figure:
    """Recessive chart chrome: transparent background, hairline grid, text inks, legend on top."""
    fig.update_layout(
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": FONT, "size": 12, "color": look.ink2},
        margin={"l": 0, "r": 8, "t": 28, "b": 0},
        legend={
            "orientation": "h",
            "x": 0,
            "y": 1.0,
            "yanchor": "bottom",
            "title": None,
            "font": {"color": look.ink},
            "bgcolor": "rgba(0,0,0,0)",
        },
        hoverlabel={
            "bgcolor": look.surface,
            "bordercolor": look.grid,
            "font": {"color": look.ink, "family": FONT},
        },
    )
    axis = {"gridcolor": look.grid, "gridwidth": 1, "zeroline": False, "linecolor": look.grid, "ticks": ""}
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


def show_chart(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", theme=None, config={"displaylogo": False, "displayModeBar": False})


def map_figure(pts: pd.DataFrame, look: Look, street: bool) -> go.Figure:
    """One trace per state, in a fixed order: the color follows the state, whatever the filter shows."""
    fig = go.Figure()
    hover = (
        "<b>%{customdata[0]}</b><br>%{customdata[1]}<br>bikes %{customdata[2]} · docks %{customdata[3]}"
        "<br>%{customdata[4]}<extra></extra>"
    )
    for state in MAP_STATES:
        part = pts[pts.status == state]
        if not len(part):
            continue
        custom = part[["name", "status", "bikes_available", "docks_available", "duration"]]
        size = 6 if state == "OK" else 10
        if street:
            fig.add_trace(
                go.Scattermap(
                    lat=part.lat,
                    lon=part.lon,
                    mode="markers",
                    name=state,
                    marker={"size": size, "color": look.states[state], "opacity": 0.9},
                    customdata=custom,
                    hovertemplate=hover,
                )
            )
        else:
            fig.add_trace(
                go.Scattergeo(
                    lat=part.lat,
                    lon=part.lon,
                    mode="markers",
                    name=state,
                    marker={
                        "size": size,
                        "color": look.states[state],
                        "line": {"width": 1, "color": look.surface},  # surface ring between overlapping dots
                    },
                    customdata=custom,
                    hovertemplate=hover,
                )
            )
    styled(fig, look, 660)
    fig.update_layout(margin={"l": 0, "r": 0, "t": 30, "b": 0})
    if street:
        fig.update_layout(map={"style": look.basemap, "zoom": 10.9, "center": {"lat": 40.73, "lon": -73.94}})
    else:
        fig.update_geos(
            fitbounds="locations",
            showland=True,
            landcolor=look.land,
            showocean=True,
            oceancolor=look.water,
            showlakes=True,
            lakecolor=look.water,
            showcountries=False,
            showcoastlines=False,
            bgcolor="rgba(0,0,0,0)",
            resolution=50,
        )
    return fig


def freshness_badge(data_age: float | None) -> None:
    if data_age is None:
        st.badge("No live data", icon=":material/error:", color="red")
    elif data_age > MAX_FEED_AGE_S:
        st.badge(f"Stale · data {age_text(data_age)} old", icon=":material/warning:", color="orange")
    else:
        st.badge(f"Live · data {age_text(data_age)} old", icon=":material/check_circle:", color="green")


def health_status(row) -> str:
    """Icon + label for measures that have a documented limit; the others are informational."""
    v = row.value
    if pd.isna(v):
        return "— info"
    limits = {
        "FRESH-gbfs": v <= MAX_FEED_AGE_S,
        "FRESH-collector": v <= MAX_COLLECTION_AGE_S,
        "FRESH-weather": v <= 2 * 3600,
        "FRESH-trips": v >= 1,
        "DQ-03": v >= 0.97,  # dbt test assert_trip_start_link_coverage
    }
    if row.measure_id not in limits:
        return "— info"
    return "✓ OK" if limits[row.measure_id] else "⚠ Check"


def health_value(row) -> str:
    if pd.isna(row.value):
        return ny_time(row.source_time_utc) + " NY" if pd.notna(row.source_time_utc) else "n/a"
    if row.measure_id.startswith("FRESH-") and row.measure_id != "FRESH-trips":
        return age_text(max(row.value, 0))  # a fetch that landed during the run reads as 0, not negative
    if row.measure_id == "FRESH-trips":
        return f"{row.numerator:.0f} of {row.denominator:.0f} months"
    if row.measure_id == "LT-01":
        return f"{row.value:,.0f} trips"
    return f"{row.value:.1%}"


@st.fragment(run_every=60)
def page() -> None:
    look = current_look()
    head, badge = st.columns([5, 2], vertical_alignment="bottom")
    with head:
        st.title("BikeOps", anchor=False)
        st.caption(
            "Citi Bike operations · which station problems should we address first to help the most riders? "
            "Mission 1: empty and full stations, and for how long. Mission 3: trips probably lost today."
        )
    current = settings.published_dir / "current.json"
    if not current.exists():
        with badge:
            freshness_badge(None)
        st.info(
            "No publication yet. The collector lands the live feed, then the scheduler publishes gold tables "
            "(interface I4): about 2 minutes after `docker compose up`.",
            icon=":material/hourglass_top:",
        )
        return
    pointer = json.loads(current.read_text())
    run = load_run(pointer["run_id"])
    board, health, meta = run["live_board"], run["pipeline_health"], run["meta"]
    lost_day, segments, intervals = (
        run["lost_trips_station_day"],
        run["lost_trips_segment"],
        run["station_interval"],
    )
    now = datetime.now(UTC)
    latest = pd.Timestamp(meta["latest_snapshot_utc"]) if meta.get("latest_snapshot_utc") else None
    data_age = (now - latest.to_pydatetime()).total_seconds() if latest is not None else None
    stale = data_age is None or data_age > MAX_FEED_AGE_S

    board = board.assign(status=board.apply(status_of, axis=1))
    nyc = len(board)
    empty = board[board.rental_state == "EMPTY"]
    full = board[board.return_state == "FULL"]
    usable = int((board.rental_state != "UNKNOWN").sum())

    with badge:
        freshness_badge(data_age)
        st.caption(f"Publication `{meta['run_id']}` · refreshes every minute")

    if stale:
        st.warning(
            f"Live data is {age_text(data_age)} old: the collector or the scheduler may be stopped. "
            "The counts below describe the last publication, not now.",
            icon=":material/warning:",
        )

    # 1. KPI row (PRODUCT.md §4): what is wrong right now, then what it cost today, then trust
    k = st.columns(6)
    k[0].metric(
        "Empty · LB-01",
        f"{len(empty):,}",
        help="Stations empty now: fresh report, installed, renting, 0 bikes available.",
        border=True,
    )
    k[1].metric(
        "Full · LB-02",
        f"{len(full):,}",
        help="Stations full now: fresh report, installed, returning, 0 docks available.",
        border=True,
    )
    scored_now = empty[empty.baseline_available] if "baseline_available" in empty else empty.iloc[0:0]
    k[2].metric(
        "Unmet now · LT-02",
        f"{scored_now.expected_departures_per_hour.sum():,.0f} / h" if len(scored_now) else "n/a",
        help="Usual departures per hour at the stations that are empty right now (stations with a baseline: "
        f"{len(scored_now)} of {len(empty)}).",
        border=True,
    )
    if len(lost_day):
        lost_total = lost_day.estimated_unmet_departures.sum()
        unscored_min = lost_day.unscored_empty_seconds.sum() / 60
        coverage = lost_day.covered_seconds.sum() / max(lost_day.expected_seconds.sum(), 1)
        k[3].metric(
            "Lost today · LT-01",
            f"{lost_total:,.0f}",
            delta="partial" if unscored_min > 0 else None,
            delta_color="off",
            delta_arrow="off",
            help=(
                "Estimated lost trips today: expected departures per hour x empty time, hour by hour, within today's observed window "
                f"({coverage:.0%} of station-time observed). Not extrapolated to unobserved time; a lower "
                f"bound. Empty time without a baseline: {unscored_min:,.0f} min."
            ),
            border=True,
        )
    else:
        k[3].metric("Lost today · LT-01", "n/a", help="No lost-trips table yet.", border=True)
    k[4].metric(
        "Coverage · DQ-01",
        f"{usable / nyc:.1%}" if nyc else "n/a",
        help=f"{usable:,} of {nyc:,} NYC stations have a usable report under {MAX_FEED_AGE_S} s old.",
        border=True,
    )
    k[5].metric(
        "Data age",
        age_text(data_age),
        help=f"Latest snapshot {meta.get('latest_snapshot_utc')} UTC",
        border=True,
    )

    view = st.segmented_control(
        "View",
        ["Map", "Action queue", "Lost trips", "Data health"],
        default="Map",
        key="view",
        label_visibility="collapsed",
    )
    view = view or "Map"

    if view == "Map":
        map_view(board, look)
    elif view == "Action queue":
        queue_view(board)
    elif view == "Lost trips":
        lost_view(lost_day, segments, intervals, meta, look)
    else:
        health_view(board, health, meta)


def map_view(board: pd.DataFrame, look: Look) -> None:
    """Full-width map: the first view, so the city is visible without scrolling past anything else."""
    controls, toggle = st.columns([5, 1], vertical_alignment="bottom")
    with controls:
        show = st.pills(
            "States shown",
            MAP_STATES,
            selection_mode="multi",
            default=[s for s in MAP_STATES if s != "OK"],
            key="map_filter",
        )
    with toggle:
        street = st.toggle(
            "Street map",
            value=True,
            key="street_map",
            help="Needs WebGL. Off: a plain outline map that works in any browser.",
        )
    pts = board[board.status.isin(show or [])].copy()
    pts["duration"] = [
        f"empty for {e:.0f} min" if pd.notna(e) else (f"full for {f:.0f} min" if pd.notna(f) else "")
        for e, f in zip(pts.empty_minutes, pts.full_minutes, strict=True)
    ]
    show_chart(map_figure(pts, look, street))
    counts = board.status.value_counts().reindex(MAP_STATES, fill_value=0)
    st.caption(" · ".join(f"{s}: {n:,}" for s, n in counts.items()) + " · hover a dot for its details")


def queue_view(board: pd.DataFrame) -> None:
    st.caption(
        "Empty stations first, ranked by the departures they usually serve at this hour (LT-02), then by "
        "duration; full stations after them. Ranks review, it does not dispatch trucks."
    )
    queue = board[board.action_label.isin(["review replenishment", "review bike removal"])].copy()
    queue["minutes"] = queue.empty_minutes.fillna(queue.full_minutes)
    queue["since"] = [
        since_text(e if pd.notna(e) else f, u)
        for e, f, u in zip(queue.empty_since_utc, queue.full_since_utc, queue.start_unknown, strict=True)
    ]
    queue["is_empty"] = queue.action_label == "review replenishment"
    queue["usual_per_hour"] = queue.expected_departures_per_hour.where(queue.is_empty)
    queue["lost_today"] = [
        f"{v:.1f}" if pd.notna(v) else ("estimate unavailable" if e else "")
        for v, e in zip(queue.estimated_lost_trips_today, queue.is_empty, strict=True)
    ]
    queue["action"] = queue.action_label.map(
        {"review replenishment": "▼ Replenish", "review bike removal": "▲ Remove bikes"}
    )
    queue = queue.sort_values(
        ["is_empty", "usual_per_hour", "minutes"], ascending=[False, False, False], na_position="last"
    )
    top_rate = float(queue.usual_per_hour.max()) if queue.usual_per_hour.notna().any() else 1.0
    st.dataframe(
        queue[
            [
                "action",
                "name",
                "usual_per_hour",
                "minutes",
                "since",
                "lost_today",
                "bikes_available",
                "docks_available",
            ]
        ],
        hide_index=True,
        height=600,
        width="stretch",
        column_config={
            "action": st.column_config.TextColumn("Action", width=118),
            "name": st.column_config.TextColumn("Station", width="medium"),
            "usual_per_hour": st.column_config.ProgressColumn(
                "Usual dep./h", format="%.1f", min_value=0.0, max_value=max(top_rate, 1.0), width="small"
            ),
            "minutes": st.column_config.NumberColumn("For (min)", format="%d"),
            "since": st.column_config.TextColumn("Since (NY)"),
            "lost_today": st.column_config.TextColumn("Lost today"),
            "bikes_available": st.column_config.NumberColumn("Bikes", format="%d"),
            "docks_available": st.column_config.NumberColumn("Docks", format="%d"),
        },
    )

    with st.expander(
        "Stations needing other attention: maintenance, restricted service, unverifiable data",
        icon=":material/build:",
    ):
        other = board[board.action_label.isin(["review maintenance", "service restricted", "verify data"])]
        st.dataframe(
            other[
                [
                    "action_label",
                    "name",
                    "rental_state",
                    "return_state",
                    "bikes_disabled",
                    "docks_disabled",
                    "capacity",
                    "report_age_s",
                ]
            ].sort_values("action_label"),
            hide_index=True,
            width="stretch",
            column_config={
                "action_label": "Action",
                "name": "Station",
                "rental_state": "Rental state",
                "return_state": "Return state",
                "bikes_disabled": "Bikes disabled",
                "docks_disabled": "Docks disabled",
                "capacity": "Capacity",
                "report_age_s": st.column_config.NumberColumn("Report age (s)", format="%d"),
            },
        )


def lost_view(
    lost_day: pd.DataFrame, segments: pd.DataFrame, intervals: pd.DataFrame, meta: dict, look: Look
) -> None:
    if not len(lost_day):
        st.info("No lost-trips table in this publication yet.", icon=":material/hourglass_top:")
        return
    total = lost_day.estimated_unmet_departures.sum()
    ranked = lost_day[lost_day.estimated_unmet_departures > 0].sort_values(
        "estimated_unmet_departures", ascending=False
    )
    share = ranked.head(5).estimated_unmet_departures.sum() / max(total, 1e-9)
    covered = lost_day.covered_seconds.sum() / max(lost_day.expected_seconds.sum(), 1)

    h = st.columns(3)
    h[0].metric(
        "Top 5 stations' share · LT-03",
        f"{share:.0%}",
        help="Share of today's estimated lost trips at the 5 stations with the most.",
        border=True,
    )
    h[1].metric("Stations with lost trips", f"{len(ranked):,}", border=True)
    h[2].metric(
        "Station-time observed today · DQ-02",
        f"{covered:.0%}",
        help="The estimate counts only observed time: a lower bound, not extrapolated.",
        border=True,
    )

    left, right = st.columns([2, 3], gap="large")
    with left:
        st.subheader("Where trips were lost today", anchor=False)
        top = ranked.head(15).iloc[::-1]
        fig = go.Figure(
            go.Bar(
                x=top.estimated_unmet_departures,
                y=top.name,
                orientation="h",
                marker={"color": look.accent, "cornerradius": 4},
                customdata=(top.scored_empty_seconds / 60).round(0),
                hovertemplate="<b>%{y}</b><br>%{x:.1f} lost trips · empty %{customdata:.0f} min<extra></extra>",
            )
        )
        styled(fig, look, 34 * len(top) + 50)
        fig.update_layout(bargap=0.35, margin={"l": 0, "r": 8, "t": 8, "b": 40}, showlegend=False)
        fig.update_yaxes(showgrid=False, color=look.ink, automargin=True)
        fig.update_xaxes(title={"text": "estimated lost trips", "font": {"size": 11}})
        show_chart(fig)
        with st.expander("Table view", icon=":material/table:"):
            st.dataframe(
                ranked[
                    ["name", "estimated_unmet_departures", "scored_empty_seconds", "estimate_status"]
                ].assign(scored_empty_seconds=lambda d: (d.scored_empty_seconds / 60).round(0)),
                hide_index=True,
                width="stretch",
                column_config={
                    "name": "Station",
                    "estimated_unmet_departures": st.column_config.NumberColumn("Lost trips", format="%.1f"),
                    "scored_empty_seconds": st.column_config.NumberColumn("Empty (min)", format="%d"),
                    "estimate_status": "Estimate",
                },
            )

    with right:
        st.subheader("How one station's estimate is computed", anchor=False)
        candidates = lost_day[(lost_day.scored_empty_seconds + lost_day.unscored_empty_seconds) > 0]
        candidates = candidates.sort_values("estimated_unmet_departures", ascending=False, na_position="last")
        if not len(candidates):
            st.info("No empty time observed today yet.")
            return
        pick = st.selectbox(
            "Station",
            candidates.station_id,
            format_func=dict(zip(candidates.station_id, candidates.name, strict=True)).get,
            key="station_pick",
        )
        row = candidates.set_index("station_id").loc[pick]
        s = st.columns(3)
        if pd.notna(row.estimated_unmet_departures):
            s[0].metric("Lost trips today", f"{row.estimated_unmet_departures:.1f}", border=True)
            s[0].caption(f"Estimate: {row.estimate_status}")
        else:
            s[0].metric("Lost trips today", "n/a", border=True)
            s[0].caption("Estimate unavailable: no usable demand baseline for these hours.")
        s[1].metric(
            "Empty time",
            f"{(row.scored_empty_seconds + row.unscored_empty_seconds) / 60:.0f} min",
            border=True,
        )
        s[2].metric(
            "Observed",
            f"{row.covered_seconds / 3600:.1f} of {row.expected_seconds / 3600:.1f} h",
            help=f"Unknown (no fresh report): {row.unknown_seconds / 60:.0f} min.",
            border=True,
        )
        if len(intervals):
            tl = intervals[(intervals.station_id == pick) & (intervals.condition == "rental")].copy()
            if len(tl):
                tl["end"] = tl.period_end_utc.fillna(
                    pd.Timestamp(meta["calculated_at_utc"]).tz_localize(None)
                )
                tl["start_ny"] = tl.period_start_utc.dt.tz_localize("UTC").dt.tz_convert(
                    settings.business_timezone
                )
                tl["end_ny"] = tl.end.dt.tz_localize("UTC").dt.tz_convert(settings.business_timezone)
                tl["row"] = "bikes"
                fig = px.timeline(
                    tl,
                    x_start="start_ny",
                    x_end="end_ny",
                    y="row",
                    color="state",
                    color_discrete_map=look.timeline,
                    category_orders={"state": list(look.timeline)},
                )
                styled(fig, look, 160)
                fig.update_traces(marker_line_width=0, width=0.5)
                # no fresh report: texture, so it never reads as a state color
                fig.for_each_trace(
                    lambda t: (
                        t.update(marker_pattern={"shape": "/", "fgcolor": look.ink2, "size": 6})
                        if t.name == "UNKNOWN"
                        else None
                    )
                )
                fig.update_layout(margin={"l": 0, "r": 8, "t": 28, "b": 28})
                fig.update_yaxes(visible=False)
                fig.update_xaxes(tickformat="%H:%M")
                show_chart(fig)
        seg = segments[segments.station_id == pick].sort_values("piece_start_utc")
        if len(seg):
            st.caption("Hour by hour: lost trips = usual departures per hour × empty minutes / 60")
            st.dataframe(
                pd.DataFrame(
                    {
                        "from": seg.piece_start_utc.map(ny_time),
                        "to": seg.piece_end_utc.map(ny_time),
                        "empty (min)": (seg.empty_seconds / 60).round(1),
                        "usual dep./h": seg.expected_departures_per_hour,
                        "lost trips": seg.estimated_unmet_departures,
                    }
                ),
                hide_index=True,
                width="stretch",
                column_config={
                    "from": "From (NY)",
                    "to": "To (NY)",
                    "empty (min)": st.column_config.NumberColumn("Empty (min)", format="%.1f"),
                    "usual dep./h": st.column_config.NumberColumn("Usual dep./h", format="%.2f"),
                    "lost trips": st.column_config.NumberColumn("Lost trips", format="%.2f"),
                },
            )


def health_view(board: pd.DataFrame, health: pd.DataFrame, meta: dict) -> None:
    left, right = st.columns([2, 1], gap="large")
    with left:
        st.subheader("Data health", anchor=False)
        if len(health):
            table = health.assign(
                status=health.apply(health_status, axis=1),
                shown=health.apply(health_value, axis=1),
                as_of=health.source_time_utc.map(ny_stamp),
            )
            st.dataframe(
                table[["status", "measure_id", "label", "shown", "as_of"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "status": st.column_config.TextColumn("Status", width="small"),
                    "measure_id": st.column_config.TextColumn("Measure", width="medium"),
                    "label": st.column_config.TextColumn("What it measures", width="large"),
                    "shown": "Value",
                    "as_of": "As of (NY)",
                },
            )
            st.caption(
                "Status is shown where a limit is documented: live feed ≤ 300 s, collector ≤ 120 s, "
                "weather ≤ 2 h, trip months all landed, DQ-03 ≥ 97%. Other measures are informational."
            )
    with right:
        st.subheader("This publication", anchor=False)
        st.markdown(
            f"- **Publication:** `{meta['run_id']}`\n"
            f"- **Collection start (live window):** {meta.get('collection_start_utc') or 'n/a'}\n"
            f"- **Trip months landed:** {', '.join(meta.get('trip_months_loaded') or []) or 'none yet'} "
            f"(requested {', '.join(meta.get('trip_months_requested') or [])})\n"
            f"- **Weather landed:** {'yes' if meta.get('sources', {}).get('has_weather') else 'not yet'}\n"
            f"- **Demand baseline:** {meta.get('baseline_version') or 'not built yet'} (cold months, D8; "
            "the data has no December)\n"
            f"- **NYC stations on the board:** {len(board):,}"
        )
        st.caption(
            "Durations are accurate to the stations' reporting interval (2–4 min). A shortage already present "
            'at the first snapshot shows "observed since".'
        )


page()
