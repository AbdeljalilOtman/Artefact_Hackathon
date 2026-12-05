"""BikeOps dashboard (Streamlit) — Mission 1 (live board) and Mission 3 (estimated lost trips).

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


st.title("BikeOps — Citi Bike operations")
st.caption(
    "Which station problems should we address first to help the most riders? · Mission 1: empty and full "
    "stations, and for how long · Mission 3: trips probably lost today, and where to act first."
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
    k1, k2, k3, k4, k5, k6 = st.columns(6)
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
    if len(lost_day):
        lost_total = lost_day.estimated_unmet_departures.sum()
        unscored_min = lost_day.unscored_empty_seconds.sum() / 60
        coverage = lost_day.covered_seconds.sum() / max(lost_day.expected_seconds.sum(), 1)
        k3.metric(
            "Est. lost trips today (LT-01)",
            f"{lost_total:,.0f}" + (" (partial)" if unscored_min > 0 else ""),
            help=(
                "Expected departures per hour x empty time, hour by hour, within today's observed window "
                f"({coverage:.0%} of station-time observed). Not extrapolated to unobserved time; a lower bound. "
                f"Empty time without a baseline: {unscored_min:,.0f} min."
            ),
        )
    else:
        k3.metric("Est. lost trips today (LT-01)", "unavailable")
    scored_now = empty[empty.baseline_available]
    k4.metric(
        "Unmet demand now (LT-02)",
        f"{scored_now.expected_departures_per_hour.sum():,.0f} / h",
        help="Usual departures per hour at the stations that are empty right now (stations with a baseline: "
        f"{len(scored_now)} of {len(empty)}).",
    )
    k5.metric(
        "Fresh station coverage (DQ-01)",
        f"{usable / nyc:.1%}" if nyc else "n/a",
        help=f"{usable:,} of {nyc:,} NYC stations have a usable report under 300 s old.",
    )
    k6.metric("Data age", age_text(data_age), help=f"Latest snapshot {meta.get('latest_snapshot_utc')}")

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
        queue = queue.sort_values(
            ["is_empty", "usual_per_hour", "minutes"], ascending=[False, False, False], na_position="last"
        )
        st.dataframe(
            queue[
                [
                    "action_label",
                    "name",
                    "usual_per_hour",
                    "minutes",
                    "since",
                    "lost_today",
                    "bikes_available",
                    "docks_available",
                ]
            ].rename(
                columns={
                    "action_label": "action",
                    "usual_per_hour": "usual dep./h",
                    "minutes": "for (min)",
                    "lost_today": "lost today",
                    "bikes_available": "bikes",
                    "docks_available": "docks",
                }
            ),
            hide_index=True,
            height=520,
            use_container_width=True,
            column_config={"usual dep./h": st.column_config.NumberColumn(format="%.1f")},
        )

    # Mission 3: where trips were lost today, and how one station's estimate is computed
    st.subheader("Estimated lost trips today, by station (LT-01)")
    if not len(lost_day):
        st.info("No lost-trips table in this publication yet.")
    else:
        m1, m2 = st.columns([2, 3])
        with m1:
            top = lost_day[lost_day.estimated_unmet_departures > 0].nlargest(15, "estimated_unmet_departures")
            st.dataframe(
                top[["name", "estimated_unmet_departures", "scored_empty_seconds", "estimate_status"]]
                .assign(scored_empty_seconds=lambda d: (d.scored_empty_seconds / 60).round(0))
                .rename(
                    columns={
                        "estimated_unmet_departures": "lost trips",
                        "scored_empty_seconds": "empty (min)",
                        "estimate_status": "estimate",
                    }
                ),
                hide_index=True,
                use_container_width=True,
                column_config={"lost trips": st.column_config.NumberColumn(format="%.1f")},
            )
            share = top.head(5).estimated_unmet_departures.sum() / max(
                lost_day.estimated_unmet_departures.sum(), 1e-9
            )
            st.caption(f"Top 5 stations: {share:.0%} of today's estimated lost trips (LT-03).")
        with m2:
            candidates = lost_day[(lost_day.scored_empty_seconds + lost_day.unscored_empty_seconds) > 0]
            candidates = candidates.sort_values(
                "estimated_unmet_departures", ascending=False, na_position="last"
            )
            if not len(candidates):
                st.info("No empty time observed today yet.")
            else:
                pick = st.selectbox(
                    "Selected station",
                    candidates.station_id,
                    format_func=dict(zip(candidates.station_id, candidates.name, strict=True)).get,
                    key="station_pick",
                )
                row = candidates.set_index("station_id").loc[pick]
                st.markdown(
                    f"**{row['name']}** · estimated lost trips today: "
                    f"**{row.estimated_unmet_departures:.2f}** ({row.estimate_status}) · observed "
                    f"{row.covered_seconds / 3600:.1f} h of {row.expected_seconds / 3600:.1f} h · unknown "
                    f"{row.unknown_seconds / 60:.0f} min"
                    if pd.notna(row.estimated_unmet_departures)
                    else f"**{row['name']}** · estimate unavailable: no usable demand baseline for these hours"
                )
                if len(intervals):
                    tl = intervals[(intervals.station_id == pick) & (intervals.condition == "rental")].copy()
                    tl["end"] = tl.period_end_utc.fillna(
                        pd.Timestamp(meta["calculated_at_utc"]).tz_localize(None)
                    )
                    tl["start_ny"] = tl.period_start_utc.dt.tz_localize("UTC").dt.tz_convert(
                        settings.business_timezone
                    )
                    tl["end_ny"] = tl.end.dt.tz_localize("UTC").dt.tz_convert(settings.business_timezone)
                    fig = px.timeline(
                        tl,
                        x_start="start_ny",
                        x_end="end_ny",
                        y="condition",
                        color="state",
                        height=170,
                        color_discrete_map={
                            "EMPTY": "#d62728",
                            "AVAILABLE": "#2ca02c",
                            "UNKNOWN": "#a0a0a0",
                            "RENTALS_DISABLED": "#3a3a3a",
                            "INACTIVE": "#3a3a3a",
                        },
                    )
                    fig.update_layout(margin={"l": 0, "r": 0, "t": 10, "b": 0}, yaxis_title=None)
                    st.plotly_chart(fig, use_container_width=True)
                seg = segments[segments.station_id == pick].sort_values("piece_start_utc")
                if len(seg):
                    calc = pd.DataFrame(
                        {
                            "from": seg.piece_start_utc.map(ny_time),
                            "to": seg.piece_end_utc.map(ny_time),
                            "empty (min)": (seg.empty_seconds / 60).round(1),
                            "usual dep./h": seg.expected_departures_per_hour,
                            "lost trips": seg.estimated_unmet_departures,
                        }
                    )
                    st.caption(
                        "Calculation, hour by hour: lost trips = usual departures per hour x empty minutes / 60"
                    )
                    st.dataframe(
                        calc,
                        hide_index=True,
                        use_container_width=True,
                        column_config={
                            "usual dep./h": st.column_config.NumberColumn(format="%.2f"),
                            "lost trips": st.column_config.NumberColumn(format="%.2f"),
                        },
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
            f"- **Demand baseline:** {meta.get('baseline_version') or 'not built yet'} (cold months, D8; "
            "the data has no December)\n"
            "- Durations are accurate to the stations' reporting interval (2–4 min). A shortage already "
            'present at the first snapshot shows "observed since".'
        )


page()
