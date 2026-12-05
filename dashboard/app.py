"""BikeOps dashboard (Streamlit) — Mission 1, live board.

Reads only data/published/current.json and the Parquet files of the run it points to (interface I4):
never DuckDB, never raw files. Layout: docs/PRODUCT.md §4. Refreshes every 60 s; data age is computed from
the current clock, outside any cache, so a stopped collector visibly degrades freshness.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pandas as pd
import plotly.express as px
import streamlit as st

from common.settings import load_settings

settings = load_settings()
st.set_page_config(page_title="BikeOps — live board", layout="wide")

STATUS_COLORS = {
    "Empty": "#d62728",
    "Full": "#7b3fbf",
    "Empty and full": "#ff7f0e",
    "Service restricted": "#3a3a3a",
    "Unknown / stale": "#a0a0a0",
    "OK": "#2ca02c",
}


@st.cache_data(show_spinner=False)
def load_run(run_id: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    run_dir = settings.published_dir / run_id
    board = pd.read_parquet(run_dir / "live_board.parquet")
    health = pd.read_parquet(run_dir / "pipeline_health.parquet")
    meta = json.loads((run_dir / "run_metadata.json").read_text())
    return board, health, meta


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


st.title("BikeOps — Citi Bike live board")
st.caption(
    "Which station problems should we address first to help the most riders? · Mission 1: empty and full "
    "stations, and for how long."
)


@st.fragment(run_every=60)
def page() -> None:
    current = settings.published_dir / "current.json"
    if not current.exists():
        st.info(
            "No publication yet. The collector lands the live feed, then the scheduler publishes gold tables "
            "(interface I4): about 2 minutes after `docker compose up`."
        )
        return
    pointer = json.loads(current.read_text())
    board, health, meta = load_run(pointer["run_id"])
    now = datetime.now(UTC)
    latest = pd.Timestamp(meta["latest_snapshot_utc"]) if meta.get("latest_snapshot_utc") else None
    data_age = (now - latest.to_pydatetime()).total_seconds() if latest is not None else None
    stale = data_age is None or data_age > 300

    board = board.assign(status=board.apply(status_of, axis=1))
    nyc = len(board)
    empty = board[board.rental_state == "EMPTY"]
    full = board[board.return_state == "FULL"]
    usable = int((board.rental_state != "UNKNOWN").sum())

    if stale:
        st.error(
            f"Live data is {age_text(data_age)} old: the collector or the scheduler may be stopped. "
            "The counts below describe the last publication, not now."
        )

    # 1. KPI row (PRODUCT.md §4)
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(
        "Empty stations (LB-01)",
        f"{len(empty):,}",
        help="Fresh report, installed, renting, 0 bikes available.",
    )
    k2.metric(
        "Full stations (LB-02)",
        f"{len(full):,}",
        help="Fresh report, installed, returning, 0 docks available.",
    )
    longest = empty.empty_minutes.max() if len(empty) else None
    k3.metric(
        "Longest current empty (LB-03)",
        age_text(longest * 60) if longest is not None and pd.notna(longest) else "none",
    )
    k4.metric(
        "Fresh station coverage (DQ-01)",
        f"{usable / nyc:.1%}" if nyc else "n/a",
        help=f"{usable:,} of {nyc:,} NYC stations have a usable report under 300 s old.",
    )
    k5.metric("Data age", age_text(data_age), help=f"Latest snapshot {meta.get('latest_snapshot_utc')}")
    st.caption(
        "Estimated lost trips today (LT-01) arrive with Mission 3 (milestone M7): estimate unavailable for now."
    )

    # 2. Map and 3. action queue
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Map")
        show = st.multiselect(
            "Show", list(STATUS_COLORS), default=[s for s in STATUS_COLORS if s != "OK"], key="map_filter"
        )
        pts = board[board.status.isin(show)].copy()
        pts["size"] = pts.status.map(lambda s: 5 if s == "OK" else 9)
        hover = {
            "bikes_available": True,
            "docks_available": True,
            "empty_minutes": True,
            "full_minutes": True,
            "lat": False,
            "lon": False,
            "size": False,
            "status": False,
        }
        if st.toggle("Street map (needs WebGL)", value=True, key="street_map"):
            fig = px.scatter_map(
                pts,
                lat="lat",
                lon="lon",
                color="status",
                color_discrete_map=STATUS_COLORS,
                size="size",
                size_max=9,
                hover_name="name",
                hover_data=hover,
                zoom=10.6,
                center={"lat": 40.735, "lon": -73.95},
                height=560,
                map_style="carto-positron",
            )
        else:  # no basemap tiles, no WebGL: works in any browser
            fig = px.scatter_geo(
                pts,
                lat="lat",
                lon="lon",
                color="status",
                color_discrete_map=STATUS_COLORS,
                size="size",
                size_max=9,
                hover_name="name",
                hover_data=hover,
                height=560,
            )
            fig.update_geos(
                fitbounds="locations",
                showland=True,
                landcolor="#f2f2f2",
                showocean=True,
                oceancolor="#dbe9f6",
                showlakes=True,
                lakecolor="#dbe9f6",
                resolution=50,
            )
        fig.update_layout(
            margin={"l": 0, "r": 0, "t": 0, "b": 0}, legend={"orientation": "h", "y": 1.02, "x": 0}
        )
        st.plotly_chart(fig, use_container_width=True)

    with right:
        st.subheader("Action queue")
        st.caption(
            "Current incidents, longest first. Ranking by expected departures (LT-02) comes with Mission 3."
        )
        queue = board[board.action_label.isin(["review replenishment", "review bike removal"])].copy()
        queue["minutes"] = queue.empty_minutes.fillna(queue.full_minutes)
        queue["since"] = [
            since_text(e if pd.notna(e) else f, u)
            for e, f, u in zip(queue.empty_since_utc, queue.full_since_utc, queue.start_unknown, strict=True)
        ]
        queue = queue.sort_values("minutes", ascending=False)
        st.dataframe(
            queue[
                [
                    "action_label",
                    "name",
                    "bikes_available",
                    "docks_available",
                    "minutes",
                    "since",
                    "report_age_s",
                ]
            ].rename(
                columns={
                    "action_label": "action",
                    "bikes_available": "bikes",
                    "docks_available": "docks",
                    "minutes": "for (min)",
                    "report_age_s": "report age (s)",
                }
            ),
            hide_index=True,
            height=520,
            use_container_width=True,
        )

    # 4. Other labels
    with st.expander("Stations needing other attention (maintenance, restricted service, unverifiable data)"):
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
            use_container_width=True,
        )

    # 5. Data health panel
    st.subheader("Data health")
    h1, h2 = st.columns([2, 1])
    with h1:
        st.dataframe(
            health[["measure_id", "label", "numerator", "denominator", "value", "source_time_utc"]],
            hide_index=True,
            use_container_width=True,
        )
    with h2:
        st.markdown(
            f"- **Publication:** `{meta['run_id']}`\n"
            f"- **Collection start (live window):** {meta.get('collection_start_utc') or 'n/a'}\n"
            f"- **Trip months landed:** {', '.join(meta.get('trip_months_loaded') or []) or 'none yet'} "
            f"(requested {', '.join(meta.get('trip_months_requested') or [])})\n"
            f"- **Weather landed:** {'yes' if meta.get('sources', {}).get('has_weather') else 'not yet'}\n"
            "- Durations are accurate to the stations' reporting interval (2–4 min). A shortage already "
            'present at the first snapshot shows "observed since".'
        )


page()
