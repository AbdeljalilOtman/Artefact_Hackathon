# BikeOps: live availability and estimated lost trips

> **Product question:** With limited trucks and staff, which station problems should Citi Bike address first to help the most riders?

**Status: v1, frozen for implementation (Dec 5).** Implemented on Dec 5: every P0 KPI, plus LT-03 and part of LB-04; P1 not started. Owner: C — Product. This document is the team's product contract: **what** we deliver (KPIs, user stories, formulas, acceptance checks). How the platform delivers it is in [ARCHITECTURE.md](ARCHITECTURE.md); the tables are in [DATA_MODEL.md](DATA_MODEL.md); who builds what and when is in [PLAN.md](PLAN.md).

The first release focuses on **Mission 1: Live board** and **Mission 3: Lost trips**. A historical demand baseline supports the lost-trip estimate. History and weather remain required inputs even though separate demand-pattern and monthly-trend dashboards are outside the first release.

> **M0 review — scope:** after P0 passes, the next cheapest wins are **Mission 2** and **Mission 4a**. The demand baseline P0 already builds (departures per station × weekday × hour) *is* Mission 2a, and busiest routes, the hourly rain effect and monthly ridership are single queries on the clean trips. They are listed as P1 in section 3.3 so the demo can show 3–4 missions, not 2. P0 stays as written.

### M0 review summary

This contract is adopted as the team's product definition. [ARCHITECTURE.md](ARCHITECTURE.md) and [DATA_MODEL.md](DATA_MODEL.md) follow it. The former `MISSIONS.md` was merged into section 14. Changes made during review, each marked *M0 review* in place:

| # | Change | Why |
|---|---|---|
| R1 | Missions 2 and 4a added as P1; a next-hour shortage forecast added as P2 (section 3.3). | Nearly free once the baseline exists; the brief rewards several missions done well. |
| R2 | P0 data model simplified; versioned metadata, monitoring periods, weather vintages and transactional checkpoints moved to P1 (section 7.1). | Too much to build and test in 6 hours; P0 keeps every guarantee that the acceptance checks test. |
| R3 | Today's intervals and estimates are rebuilt from all of today's clean snapshots on every cycle (section 11). | About 3.5M rows a day: seconds in DuckDB. Reruns and late snapshots are then correct by construction, with no recalculation logic. |
| R4 | State changes are timed with the station's `last_reported`; snapshot time drives freshness and coverage (section 8). | Active stations re-report every 2–4 min, so a change seen in a snapshot happened up to 4 min earlier. |
| R5 | `last_reported` values before 2020 are treated as missing (section 10). | 42 decommissioned stations report `86400` (Jan 2, 1970). |
| R6 | Freshness thresholds confirmed with measurements (section 10). | Active stations: report age p50 136 s, p99 215 s, so 300 s marks a station stale only when it misses a report. |
| R7 | Brief links fixed; GBFS reference updated from v1.1 to v2.3. | The PDF isn't in the repo; the live feed is v2.3. |

## 1. Challenge boundaries and product decisions

The source of requirements is the Artefact Data Engineering Challenge brief (PDF shared by the organizers, not stored in the repo), especially pages 1 and 4-5.

| Requirement from the brief | Our implementation decision |
| --- | --- |
| Six-hour build; a few missions done well are preferred | Complete the live board and an explainable lost-trip estimate before adding extensions. |
| Scope is New York City | Build an explicit NYC station scope using region metadata; retain raw feeds containing other regions. Do not guess region IDs. |
| Collect live data all day; preserve received data | Start the collector immediately and archive original responses with retrieval metadata. |
| Bring in historical trips and weather | Load all CSV parts of each selected monthly ZIP, plus historical and current/forecast hourly weather. Track exact loaded coverage. |
| Loads run repeatedly, including during the demo | Deduplicate with stable keys, checkpoint successful processing, and prove reruns do not inflate metrics. |
| Link trips, live stations, and weather | Use canonical station keys and explicit timezone-aware hourly joins. |
| Explain what one table row means | Define each table's grain in section 7. |
| Expose organized data | Streamlit reads published business tables. |
| Run on the jury's machine from the repository and README | Package the eventual application, pin dependencies, mount credentials externally, and verify startup on a clean environment. |

**Priority labels:** P0 is the first working release. P1 is an extension after P0 passes its acceptance checks. Numeric freshness and sample thresholds in this document are proposed team settings, not requirements imposed by the PDF.

## 2. The two missions share one decision chain

```mermaid
flowchart LR
    S["Live snapshots: what is available?"] --> I["Usable shortage intervals: when and how long?"]
    T["Historical trips: usual station departures"] --> D["Expected departures per station and hour"]
    W["Hourly weather: comparable conditions"] --> D
    I --> L["Estimated unmet departures during observed shortages"]
    D --> L
    S --> B["Live board"]
    L --> Q["Ranked impact table"]
    B --> A["Operator reviews an intervention"]
    Q --> A
```

The live board describes observed availability. Lost trips is a modeled estimate. An empty station during a busy commute can have a larger impact than a station empty for longer during a quiet period.

**Measurement language:** the UI label may say "Estimated lost trips," but its precise meaning is **estimated unmet departures at monitored stations**. Riders may use a nearby station, so the sum is not a count of unique trips permanently lost across the network. It is not lost revenue. Historical trips measure completed rides and already miss some unmet demand.

## 3. KPI catalog and user stories

Every KPI below has an owner, a calculation, and a user story. All global KPIs respect the same NYC and dashboard filters. Display source time, calculation time, and coverage with the results.

### 3.1 P0 operational KPIs

| ID / KPI | User story | Definition and calculation | Inputs and output | Operational use |
| --- | --- | --- | --- | --- |
| **LB-01: Empty rental stations** | **US-LB-01:** As a dispatcher, I want to find stations where rentals are enabled but no bike is available, so I can investigate replenishment. | Count distinct stations with a usable report, `is_installed=true`, `is_renting=true`, and `num_bikes_available=0`. Optional rate = this count / fresh, valid, installed stations with rentals enabled. Zero denominator gives N/A. | Station information + status -> `gold.live_board`. One current row per station. | Map and count of potential replenishment needs. |
| **LB-02: Full return stations** | **US-LB-02:** As a dispatcher, I want to find stations accepting returns with no usable free dock, so I can investigate removing bikes. | Count distinct stations with a usable report, `is_installed=true`, `is_returning=true`, and `num_docks_available=0`. Optional rate uses fresh, valid, installed stations with returns enabled as its denominator. | Station information + status -> `gold.live_board`. | Map and count of potential return bottlenecks. |
| **LB-03: Current shortage duration** | **US-LB-03:** As a dispatcher, I want to know how long each station has been observed empty or full, so I can identify persistent incidents. | Per station and condition, show the current episode's first observed shortage time and estimated covered seconds. Count only supported intervals; break episodes on unknown gaps, recovery, or loss of the relevant operating permission. | Ordered clean snapshots -> `gold.station_interval` -> `gold.live_board`. | No network tile: each station's duration is in the action queue ("For (min)", "Since (NY)") and the map hover; empty and full durations are separate (`empty_minutes`, `full_minutes`). |
| **LT-01: Estimated lost trips today, within observed coverage** | **US-LT-01:** As an operations manager, I want an estimate of unmet departures today and the stations contributing to it, so I can understand service impact. | Sum `expected_departures_per_hour * covered_empty_seconds / 3600`, splitting intervals at local-hour and day boundaries. Show a partial estimate with coverage and unscored time. Do not extrapolate to unobserved parts of today. | Empty intervals + demand baseline -> `gold.lost_trips_segment` -> `gold.lost_trips_station_day`. Weather selection is P1, not used yet. | Total impact card and station ranking. |
| **LT-02: Current unmet demand intensity** | **US-LT-02:** As a dispatcher, I want to know which currently empty stations usually serve the most departures at this time, so I can prioritize today's next intervention. | For each currently usable empty station, select the applicable baseline in departures/hour. Sum only scored stations for a system view. In the action queue, rank by this rate descending; use duration as a tie-breaker. | Demand profile for the current New York weekday and hour -> `gold.live_board.expected_departures_per_hour`. Current weather is P1, not used yet. | Primary action queue. Past cumulative losses remain visible as context. |

**Acceptance examples for operational KPIs:**

- LB-01: an active, fresh station with zero bikes and rentals enabled is empty; a closed or stale station is classified separately.
- LB-02: use `num_docks_available`, not `capacity - bikes_available`. Disabled equipment and metadata timing can invalidate that subtraction.
- LB-03: observations empty at 08:01 and 08:02 followed by recovery at 08:03 produce an estimated episode at polling resolution, not an exact transition timestamp.
- LT-01: a 20-minute usable empty interval at 12 expected departures/hour contributes 4 estimated lost trips. A reload produces the same result.
- LT-02: among two currently empty stations, a rate of 24 departures/hour ranks ahead of 3/hour. A recovered station leaves the current action queue even if its cumulative daily loss is high.

### 3.2 P0 trust KPIs that accompany the operational KPIs

| ID / KPI | User story | Definition and calculation | Inputs and output | Acceptance criterion |
| --- | --- | --- | --- | --- |
| **DQ-01: Fresh usable station coverage** | **US-TR-01:** As a dispatcher, I want to know how much of the network has trustworthy current data, so I can interpret the board. | `stations with usable current reports / stations in the current NYC monitoring registry`. Use the full registered monitoring set as the denominator; missing reports remain visible. Show stale, missing, inactive, and unknown-installation counts alongside it. **As built:** NYC stations whose rental state is not `UNKNOWN` / all NYC stations of the newest `station_information` file; the breakdown is not published. | Station registry + snapshots + current clock -> `gold.pipeline_health`. | Stopping the collector eventually lowers freshness coverage, even if the UI keeps refreshing. |
| **DQ-02: Observation time coverage** | **US-TR-02:** As a manager, I want the monitored window and unknown time displayed, so I do not mistake a partial day for complete coverage. | Per station, covered seconds / expected monitored seconds within the declared window. Covered time includes valid operational and known restricted-service observations. Their durations and unknown time are reported separately. Network coverage = sum of covered seconds / sum of expected seconds. Show collection start and the unobserved period before it today. | Intervals + monitoring registry -> daily table and health table. | A collection gap increases unknown time. It does not become zero demand or a confirmed long shortage. |
| **DQ-03: Historical start-station mapping coverage** | **US-TR-03:** As a data engineer, I want to see how many historical trip starts are linked to live stations, so I can assess integration quality. | `demand-eligible historical trip rows with a resolved start_station_key / all demand-eligible historical trip rows`. Missing station IDs count as unresolved. Publish unmapped IDs and ambiguous matches separately. **As built:** trips in `silver.trip` with a linked start station / all trips in `silver.trip`; unmapped IDs are in `silver.station_id_map` (`unmatched`), not published. | Clean trips + ID map -> `gold.pipeline_health`. | Joins preserve trip counts. Ambiguous identifiers are not automatically assigned to several stations. Floor: 97% (`min_trip_link_coverage`, dbt test `assert_trip_start_link_coverage`). |
| **DQ-04: Demand baseline coverage** | **US-TR-04:** As a dispatcher, I want to know which empty stations have enough history for estimation, so missing estimates cannot look like zero impact. | `currently empty stations with a usable baseline / all currently empty stations`. Also show unscored empty minutes in daily results. If there are no empty stations, display N/A with a count of zero. | Live board + baseline + intervals -> health and daily tables. | An empty station without a baseline shows "Estimate unavailable" and remains on the board. |

### 3.3 P1 extensions

| ID / KPI | User story | Definition | Inputs and output |
| --- | --- | --- | --- |
| **LB-04: Disabled equipment count** | **US-LB-04:** As a maintenance coordinator, I want to identify stations reporting disabled bikes or docks, so I can review repair needs. | Show `num_bikes_disabled` and `num_docks_disabled` separately, with freshness. These are maintenance signals; zero available bikes alone does not prove a repair is needed. **Partly built:** `bikes_disabled` and `docks_disabled` are on `gold.live_board` and in the action queue's "other attention" table (with `review maintenance`). | Status -> `gold.live_board`. |
| **LT-03: Top-five share of estimated daily loss** | **US-LT-03:** As an operations manager, I want to know whether estimated losses are concentrated, so I can review recurring hotspots. | Estimated lost trips at the five highest-loss stations / total scored estimated lost trips under the same filters and coverage window. Zero total gives N/A. **Built:** a tile in the Lost trips view, "n/a" when today's total is 0. | `gold.lost_trips_station_day`. |
| **LB-05: Rental inventory availability over the monitored window** | **US-LB-05:** As an operations manager, I want to compare stockout burden between stations, so I can review reliability. | `1 - empty_seconds / usable_rental_enabled_seconds`. Both numerator and denominator use the same monitored intervals. Exclude unknown and rental-disabled time, and display those excluded durations. | `gold.station_interval` -> daily table. |

**Added in M0 review (R1):**

| ID / KPI | Priority | User story | Definition | Inputs and output |
| --- | --- | --- | --- | --- |
| **DP-01: Usual departures by station, weekday and hour** | P1 | **US-DP-01:** As a planner, I want each station's usual departures by weekday and hour, so I can schedule rebalancing before the peaks. | The P0 demand baseline (`gold.demand_profile`, station × weekday × hour), shown as a heat map. | Reuses P0 output. |
| **DP-02: Busiest routes** | P1 | **US-DP-02:** As a planner, I want the busiest start → end station pairs, so I can anticipate where bikes accumulate. | Trips per resolved start/end pair over the loaded months; round trips listed apart. | `silver.trip` → `gold.top_routes`. |
| **DP-03: Rain effect** | P1 | **US-DP-03:** As an operations manager, I want to know how much rain reduces trips, so I can adjust staffing on wet days. | Average system trips per hour, wet against dry (`wet_hour_threshold_mm`), compared within the same weekday type and local hour. Daily totals hide the effect, so the hourly grain is required. | `silver.trip` + weather → `gold.rain_effect`. |
| **UT-01: Monthly ridership and e-bike share** | P1 | **US-UT-01:** As a manager, I want monthly trips and the e-bike share, so I can follow fleet usage trends. | Trips, trips per day, e-bike share and member share per loaded month. | `silver.trip` → `gold.usage_monthly`. |
| **LT-04: Next-hour shortage risk** | P2 | **US-LT-04:** As a dispatcher, I want stations likely to become empty or full within the hour, so I can act before riders are affected. | `minutes_to_empty = bikes_available / (expected departures − expected arrivals per minute)` when positive; mirror for full. Needs an arrivals baseline. | Live board + demand profile. |

No numerical improvement target is promised before observing the data. P0 success means the metrics are correct under their declared assumptions, traceable, repeatable, and usable during the demo.

## 4. Dashboard composition and actions

The first screen should answer: **what needs attention, what is the likely impact, and can I trust the evidence?**

As built (`dashboard/app.py`):

1. **Header:** freshness badge (Live / Stale, icon + label) and a warning when the data is stale.
2. **KPI row, 6 tiles:** Empty · LB-01, Full · LB-02, Unmet now · LT-02, Lost today · LT-01 (tagged "partial" when some empty time has no baseline), Coverage · DQ-01, Data age. LB-03 has no tile (see its row above).
3. **Four views** (segmented control):
   - **Map** (default, full width): state filter pills (empty, full, empty and full, service restricted, unknown/stale, OK), street map with a no-WebGL fallback, per-state counts; hover shows a station's status, bikes, docks and duration.
   - **Action queue:** empty stations first, ranked by usual departures/h (LT-02) then duration, full stations after; columns action, station, usual dep./h, for (min), since (NY), lost today, bikes, docks. An expander lists the maintenance, service-restricted and verify-data stations.
   - **Lost trips:** tiles (top-5 share LT-03, stations with lost trips, station-time observed DQ-02), top-15 ranked bar chart with a table view, and one selected station: tiles, rental-state timeline with unknown gaps, hour-by-hour calculation table.
   - **Data health:** `pipeline_health` with ✓ OK / ⚠ Check where a limit is set, informational otherwise; publication metadata (collection start, trip months, baseline version).

Action labels on `gold.live_board`, first match wins:

1. **verify data:** rental or return state `UNKNOWN`;
2. **service restricted:** `INACTIVE`, `RENTALS_DISABLED` or `RETURNS_DISABLED`;
3. **review replenishment:** rental state `EMPTY`;
4. **review bike removal:** return state `FULL`;
5. **review maintenance:** disabled bikes + disabled docks ≥ `maintenance_min_disabled_share` (0.3) × capacity;
6. otherwise no label.

So a station both `EMPTY` and `FULL` gets **review replenishment**, and maintenance is never flagged at a station with a shortage. The MVP recommends review; it does not claim to execute truck dispatches or calculate optimal routes.

## 5. Ingestion ownership and handoff

### 5.1 Sources and ingestion contracts

| Source | What the ingestion teammate stores | Cadence / completion rule | What transformation needs |
| --- | --- | --- | --- |
| GBFS discovery index | Original response and discovered feed URLs/version | At startup; refresh on endpoint/version issues | Discover actual endpoints; do not hard-code a newer GBFS schema. |
| `station_information` and `system_regions` | Original responses and retrieval metadata | At startup and periodically; archive each received version | Station names, IDs, short codes, coordinates, region scope, capacity, and changes over time. |
| `station_status` | Every received original snapshot | Start immediately and collect all day. Respect feed TTL and a configured minimum polling interval. | Full history of observed counts and operating flags. |
| Historical trips in the provided GCS bucket | Original ZIPs plus a manifest of all contained CSV parts | Once per new/changed object; repeat safely | January-October 2026 are available in the brief. Record complete months and parts actually loaded. |
| Open-Meteo historical weather | Original hourly responses with requested coordinates, variables, timezone, and date range | Backfill for loaded trip periods | Comparable historical hourly weather. |
| Open-Meteo current/forecast weather | Original responses with retrieval time and forecast provenance | At startup and periodically, for example hourly | Weather context for today's estimation hours; forecasts must remain labeled as forecasts. |

The GBFS and weather sources require no key according to the brief. The GCS access key is provided by the organizers. Mount credentials outside the repository and do not print or commit them.

For the first baseline, one documented NYC weather location is acceptable as a city-level approximation. Keep `weather_location_id` in the model so a finer spatial approach can be added later.

### 5.2 Metadata attached to each stored object

Keep original response bytes intact and store a sidecar or manifest entry containing:

```text
object_id                  Stable object/version identity
source                     station_status, trips, weather, ...
source_uri                 Public endpoint or bucket/object path
fetched_at_utc             When our collector received the response
source_updated_at_utc      Publisher timestamp, when available
payload_sha256             Content checksum
feed_version               GBFS version, when applicable
ttl_seconds                Advertised TTL, when applicable
request_parameters         Weather location/timezone/date range, when applicable
completion_status          Ready only after the complete payload is stored
```

`last_reported` stays in each station's record. It is distinct from the feed timestamp and retrieval time. A successful recent HTTP request does not prove the station data is fresh.

For local files, write to a temporary file and rename it on completion. For a bucket, publish a ready-manifest entry after the object is complete. Transformation reads only completed objects.

```mermaid
sequenceDiagram
    participant I as Ingestion teammate
    participant R as Raw storage
    participant T as Transformation worker
    participant P as Published results
    participant U as Streamlit
    I->>R: Store original payload and metadata
    I->>R: Mark object ready
    T->>R: Discover completed objects
    T->>T: Validate, deduplicate, integrate
    T->>T: Commit clean tables and processing checkpoint
    T->>T: Build metrics and validate outputs
    T->>P: Write a complete result version
    T->>P: Update current-version manifest last
    U->>P: Read manifest and that completed version
```

## 6. Transformation stack and execution

**Recommended default:** Python orchestrates SQL transformations in DuckDB; completed business tables are published as Parquet; Streamlit reads those outputs. Docker packages the eventual runtime. If ingestion already targets PostgreSQL or another agreed database, keep the same logical layers and adapt the SQL to that engine.

| Layer | Responsibility | Owner |
| --- | --- | --- |
| Raw | Collect, preserve, identify, and finalize source objects | Ingestion teammate |
| Clean | Type fields, deduplicate, map stations, normalize time, retain quality flags | Transformation owner |
| Business | Calculate states, intervals, baselines, lost-trip estimates, and health | Transformation owner |
| Presentation | Read business tables, filter, map, and explain metrics | Dashboard owner |
| Runtime integration | Shared configuration, credential mounting, startup, README verification | Whole team |

Keep two execution paths:

- **Live cycle:** approximately every 60 seconds, process newly completed snapshots, refresh affected timelines, recompute today's metrics, and publish. Refresh freshness even if no new input arrives. Prevent overlapping workers.
- **Batch cycle:** process new historical parts and weather inputs, then rebuild the versioned baseline when its inputs change. Do not scan all historical trips on every live cycle.

The transformation worker owns its writable DuckDB database. The dashboard reads completed Parquet versions, avoiding separate processes competing for the same mutable database file. Cache dashboard tables by publication `run_id`; calculate data age from the current clock outside that cache.

## 7. Data model and integration rules

### 7.1 Table grains and keys

These are logical models, not separate services. Small derived models can be SQL views. Materialize the large clean inputs, versioned baseline, and published outputs first.

> **M0 review — P0 simplification (R2):** P0 builds `dim_station` (current metadata, first and last seen), `station_id_map`, `station_snapshot`, `trip`, one selected weather row per hour, `station_hour`, `demand_profile`, `station_interval`, `live_board`, `lost_trips_station_day` and `pipeline_health`. Deferred to P1: `station_metadata_version`, `station_monitoring_period` (P0's registry = NYC stations seen installed today), weather vintages beyond the selected row, and `ops.ingested_object` with transactional checkpoints (P0 relies on file names being unique per source snapshot, plus a load log). The baseline version is the list of loaded months plus the config hash. *As built, P0 also has `trip_rejects` and `lost_trips_segment`, and the baseline version is `cold-months:` + the loaded baseline months.*

| Table | One row represents | Key / important fields |
| --- | --- | --- |
| `ops.ingested_object` | One processed source object version | `object_id`, checksum, source, status, processed time |
| `silver.dim_station` | One canonical station | `station_key`, current metadata, NYC scope, metadata provenance |
| `silver.station_metadata_version` | One observed version of a station's metadata | `station_key`, metadata version, observed-from/to, capacity, name, region |
| `silver.station_monitoring_period` | One station's membership period in the monitoring registry | `station_key`, observed start/end, membership reason |
| `silver.station_id_map` | One source identifier-to-station mapping within its known validity | Source, source ID, validity, `station_key`, method, ambiguity flag |
| `silver.station_snapshot` | One station reported in one source snapshot | `(source_snapshot_id, station_key)`, counts, flags, three timestamps, quality flags |
| `silver.trip` | One unique historical ride | `ride_id`, source IDs, resolved station keys, timestamps, quality flags |
| `silver.weather_hour_version` | One weather location/hour/source vintage | Location, UTC hour, source kind, issued/retrieved time, temperature, precipitation |
| `silver.station_hour` | One station and historical UTC hour | Departures, local date/hour/weekday, chosen weather record |
| `gold.demand_profile` | One station/calendar-context/weather-group estimate in a baseline version | Expected departures/hour, sample count, training dates, fallback level |
| `gold.station_interval` | One station and bounded observed interval | Start/end, rental/return states, covered/unknown classification, episode IDs |
| `gold.live_board` | One monitored station at one publication time | Current states, durations, current demand intensity, timestamps |
| `gold.lost_trips_station_day` | One station, New York date, and result/baseline version | Estimated loss, covered/empty/unscored/unknown seconds, provenance |
| `gold.pipeline_health` | One quality measure at a publication time | Measure ID, numerator, denominator, value, source time, run ID |

As built, `station_key` is the live `station_id` (D1). The built columns are in [DATA_MODEL.md](DATA_MODEL.md); for example `gold.station_interval` has `condition`, `state`, `period_start_utc`, `period_end_utc`, `duration_min`, `is_ongoing`, `start_unknown`, `n_snapshots`, and `gold.demand_profile` has `avg_departures_per_hour`, `avg_arrivals_per_hour`, `sample_hours`, `total_departures`, `is_usable`, `baseline_version` (no weather group or fallback level yet).

Observed metadata validity is not proof of a station's actual historical opening/closing date. Preserve older versions without inventing dates.

```mermaid
erDiagram
    DIM_STATION ||--o{ STATION_ID_MAP : resolves
    DIM_STATION ||--o{ STATION_SNAPSHOT : has
    DIM_STATION ||--o{ TRIP : departure_station
    DIM_STATION ||--o{ STATION_HOUR : aggregates
    WEATHER_HOUR_VERSION ||--o{ STATION_HOUR : selected_weather
    STATION_HOUR }o--o{ DEMAND_PROFILE : trains
    DIM_STATION ||--o{ STATION_INTERVAL : observed_at
    STATION_INTERVAL }o--o{ DEMAND_PROFILE : scored_against
    DIM_STATION ||--o{ LIVE_BOARD : current_view
    DIM_STATION ||--o{ LOST_TRIPS_STATION_DAY : daily_estimate
```

The diagram shows the principal departure-side relationships. Trips also have an independently resolved end station. Scoring splits intervals into hour segments and chooses exactly one applicable baseline per segment.

### 7.2 Station identity

1. Join live status to live station information by GBFS `station_id`.
2. Test historical start/end station IDs against live `short_name`; validate uniqueness and location agreement against the actual files.
3. Store identifiers as strings. Preserve decimal-looking codes exactly.
4. Investigate unmatched IDs using historical names and coordinates. Record the method and evidence; uncertain matches remain unresolved.
5. Preserve historical-only stations and renamed/closed stations. Do not restrict the entire historical dataset to today's active stations.
6. Enforce at most one resolved station for an identifier at a relevant time. Measure mapping coverage before and after integration.

Seed the monitoring registry from NYC stations reported installed, and retain stations with unknown installation status for review. Keep explicitly uninstalled stations in a separate inactive inventory. Registry membership changes require explicit installation evidence and an observed validity period; missing or stale reports never silently remove a previously monitored station. Use these periods to calculate reproducible expected observation seconds.

### 7.3 Time and weather

- Store unambiguous event and processing times in UTC.
- Interpret trip timestamps as New York local time, as specified by the brief. Preserve source text and flag ambiguous/nonexistent daylight-saving times for an explicit resolution policy.
- Derive business date, weekday, and hour in `America/New_York`; do not hard-code a UTC offset.
- Join hourly trip aggregates to weather by assigned location and UTC hour. A station-time aggregation must select one weather version before joining, so forecast revisions cannot multiply rows.
- Keep historical/reanalysis weather and forecast weather labeled separately, with forecast provenance. Missing weather triggers a visible broader-baseline fallback.
- "Today" means New York midnight through the calculation time. Clamp intervals to that window and separately expose the actual observed portion.

## 8. Live board transformation rules

1. Parse `data.stations` from each completed snapshot, attach source metadata, and cast fields explicitly.
2. Preserve missing counts as null; set quality flags instead of converting missing values into zero.
3. Build a deterministic `source_snapshot_id` from feed identity, publisher timestamp, and payload checksum. Repeated retrievals of the same source snapshot must not duplicate normalized rows. Keep unchanged station states in genuinely new snapshots.
4. Do not deduplicate only by `last_reported`: several snapshots can legitimately contain that same station-report timestamp.
5. Reconcile each latest feed against the monitored station registry. Missing stations become unknown in the board; an inner join must not silently remove them or promote an older report to "current."
6. Select latest observations first, then evaluate validity and freshness. Compute report, feed, and collection ages independently.
7. Derive rental and return states independently:

```text
Rental condition:
  missing/invalid/stale evidence -> UNKNOWN
  not installed                -> INACTIVE
  rentals disabled             -> RENTALS_DISABLED
  available bikes = 0          -> EMPTY
  otherwise                    -> AVAILABLE

Return condition:
  missing/invalid/stale evidence -> UNKNOWN
  not installed                -> INACTIVE
  returns disabled             -> RETURNS_DISABLED
  available docks = 0          -> FULL
  otherwise                    -> AVAILABLE
```

An installation flag that is itself unknown remains unknown. `num_bikes_available` already includes e-bikes. Disabled bikes are not rentable, and disabled docks are not returnable. Do not require all counts to sum exactly to capacity as a hard validation rule; surface discrepancies for review.

### Shortage interval policy

> **M0 review (R4):** time each state change with the station's own `last_reported`, not with the snapshot that first showed it. Active stations re-report every 2–4 minutes, so the snapshot time can be up to 4 minutes late. Snapshot and collection times still drive freshness and coverage. Durations are therefore accurate to about the reporting interval, and the board should say so.

Order snapshots by source time per station. Use a sample-and-hold approximation: the state applies until the next observation, subject to a maximum hold and freshness expiry. These are estimated intervals at polling resolution.

```text
interval_end = minimum of:
  next observation time, when known
  observation time + configured maximum hold
  station-report freshness expiry
  feed freshness expiry
  collection freshness expiry
  calculation time
```

Start an interval only with valid evidence and never create a negative duration. Evaluate historical freshness at the interval time, not against the clock when replaying it. Mark the uncovered remainder as unknown. Gaps or missing station observations break continuity; recovery and disabled service close the relevant shortage episode.

The board exposes `empty_since_utc`, `full_since_utc`, `empty_minutes`, `full_minutes`, `start_unknown` and `report_age_s`. If the first collected snapshot is already empty, the actual beginning is unknown. Display "Observed empty since ..." rather than claiming an exact transition time.

## 9. Lost-trip calculation

### 9.1 Build the expected departure rate

1. Deduplicate rides and identify demand-eligible starts: a valid start time and ride ID in the historical NYC scope. Preserve unresolved station IDs for the mapping metric. Flag impossible ride durations; do not silently delete otherwise usable departure evidence without a documented policy. *As built: trips with an unparseable time, ending before they start or lasting over 24 h are rejected into `silver.trip_rejects` with their reason (kept, not deleted) and are not used as demand evidence.*
2. Aggregate resolved starts by station and calendar hour.
3. Include zero-trip hours within complete loaded periods and each station's supported historical period. Do not manufacture zeros for missing files or months before a station existed. Where station lifetime is uncertain, document the supported-window assumption.
4. Calculate the mean departures/hour for station, New York weekday, and local hour. Publish sample count, training dates, loaded-period completeness, and baseline version.
5. *(P1, not built: today the broader station/weekday/hour baseline is used for every hour.)* Select a matching wet/dry weather group only when it has enough comparable examples. Otherwise use the broader station/weekday/hour baseline and label the fallback. Weather still joins to historical station-hour records and current estimation hours.
6. If the broader baseline has insufficient evidence, return an unavailable estimate. Do not assign a citywide average to every new station without a separately evaluated model.

The historical window in the brief ends in October while the event is in December. Show this training-to-estimation gap; weather grouping cannot establish December seasonality by itself. Rate estimates based on completed trips are also affected by historical availability constraints, because historical stockout snapshots are not supplied.

### 9.2 Score usable empty time

```text
For each station and local-hour segment:

estimated_unmet_departures
    = expected_departures_per_hour
      * usable_rental_enabled_empty_seconds
      / 3600
```

Split intervals at hour boundaries, weather-selection boundaries where applicable, and New York midnight. Sum disjoint scored segments for the station's daily result. Keep fractional estimates internally and round only in the UI.

Example: 08:50-09:10 crosses two baseline hours. At 12/hour before 09:00 and 24/hour afterward, the estimate is `12 * 10/60 + 24 * 10/60 = 6`.

Publish scored empty time, empty time without a baseline, unknown time, and the baseline version alongside the result. If nothing can be scored, display "Estimate unavailable." If only part is scored, label the sum partial. A fully observed, scored period with no empty time can legitimately have zero estimated loss.

The full-station metric answers the live-board mission. Estimating disrupted returns requires a separate arrivals-based model and is outside the P0 lost-departure calculation.

## 10. Proposed configuration

`BUSINESS_TIMEZONE` and `TRANSFORM_INTERVAL_SECONDS` are `.env` variables; every other setting is a dbt var in `dbt/dbt_project.yml` (the scheduler passes `BUSINESS_TIMEZONE` to dbt as `business_timezone`).

| Setting | Value | Purpose |
| --- | --- | --- |
| `BUSINESS_TIMEZONE` / `business_timezone` | `America/New_York` | Consistent dates, weekdays, and hours. |
| `TRANSFORM_INTERVAL_SECONDS` | 60 | Frequent business-table refresh. |
| Collector poll interval | The feed's `ttl` (60 s), at least 30 s; 15 s after an error (in `collector/gbfs.py`, not configurable) | Respect source update cadence. |
| `max_station_report_age_seconds` | 300 | Station freshness policy. *M0 review (R6): measured on 2,425 active stations, report age p50 136 s, p95 207 s, p99 215 s; only 1 above 300 s.* |
| `min_valid_last_reported` | 2020-01-01 | *M0 review (R5):* earlier values are missing data. 42 decommissioned stations report `86400`. |
| `max_feed_age_seconds` | 300 | Detect old publisher snapshots. |
| `max_collection_age_seconds` | 120 (two polls) | Detect a stopped collector. |
| `max_hold_seconds` | 120 (two polls) | Limit unsupported carry-forward time. |
| `live_window_hours` | 24 | Hours of snapshots before the calculation time that `station_snapshot` keeps. |
| `baseline_months` | 1, 2, 3, 10 | The cold months of the demand baseline (D8). |
| `baseline_min_sample_hours` | 4 | Initial evidence floor; show sample count. |
| `link_max_distance_m` | 150 | Nearest-station link limit (D2); `match_distance_m` test. |
| `min_trip_link_coverage` | 0.97 | DQ-03 floor (dbt test). |
| `max_weather_age_seconds` | 7200 | FRESH-weather limit on the dashboard. |
| `maintenance_min_disabled_share` | 0.3 | Disabled bikes + docks as a share of capacity for **review maintenance**. |
| `weather_min_sample_hours` | 8 | Require more evidence before weather segmentation. *Unused until P1.* |
| `wet_hour_threshold_mm` | 0.1 | Explicit initial wet/dry definition. *Only sets `silver.weather_hour.is_wet`, which nothing reads until P1.* |

The limits the dashboard and `make status` use (`max_station_report_age_seconds`, `max_feed_age_seconds`, `max_collection_age_seconds`, `max_weather_age_seconds`, `min_trip_link_coverage`), plus `business_timezone` and `transform_interval_seconds`, are copied into each `run_metadata.json` under `config`. They should be reviewed against observed feed behavior and available history. Coverage and estimates must use the same settings.

## 11. Repeatability, recovery, and publication

- Track object identity and checksum in `ops.ingested_object`. Mark an input successfully processed only in the same transaction that commits its clean records.
- Retrying a failed input must not duplicate snapshots or rides. Reject conflicting duplicate ride IDs for review rather than arbitrarily changing the historical count.
- Late or out-of-order snapshots trigger recalculation of the affected station/day, including the preceding boundary observation. They must not replace the latest state with an older one.
- Rebuild derived intervals and daily estimates from clean records. Do not increment a persistent lost-trip counter on each retry.
- *M0 review (R3):* in P0, each live cycle rebuilds the intervals from the clean snapshots of the live window (24 h, about 3.5M rows a day) and today's estimates for the New York date. Late or out-of-order snapshots are then handled by construction; the incremental recalculation described above is a P1 optimisation.
- A baseline update changes the baseline version and triggers an explicit daily recalculation. Show the version so changes to estimates can be explained.
- Publish all output files under a new `run_id`. Validate them, then update a small current-version manifest last. The UI reads one complete version consistently.
- Keep the last successful publication available if a run fails, while the UI's current-clock freshness calculation reveals its age. A stale old output must not appear current because the browser refreshed.

Suggested publication contract:

```text
published/<run_id>/live_board.parquet
published/<run_id>/pipeline_health.parquet
published/<run_id>/lost_trips_station_day.parquet
published/<run_id>/lost_trips_segment.parquet
published/<run_id>/station_interval.parquet
published/<run_id>/demand_profile.parquet      only once trips have landed
published/<run_id>/run_metadata.json
published/current.json
```

The last 10 runs are kept. `run_metadata.json` includes calculation time, latest snapshot time, baseline version, loaded and requested trip months, collection start, and configuration (keys in [ARCHITECTURE.md I4](ARCHITECTURE.md#i4--gold--dashboard-publication)). Station rows carry `station_id`; `live_board`, `pipeline_health`, `lost_trips_station_day` and `lost_trips_segment` rows also carry `run_id`.

## 12. Acceptance checks and delivery order

These are required implementation checks. The last column says which ones executable tests cover today: `tests/test_pipeline.py` (end to end), `dbt/tests/*.sql`, and the dbt unit tests in `dbt/models/gold/_lost_trips_unit_tests.yml`.

| Check | Expected result | Stories supported | Tested today |
| --- | --- | --- | --- |
| Active fresh station has zero bikes | Rental condition EMPTY; counted once. | US-LB-01 | Yes (`test_pipeline.py`; `live_board.station_id` unique) |
| Returns enabled and zero available docks | Return condition FULL; do not infer it from capacity subtraction. | US-LB-02 | Not yet |
| Station closed, missing, or stale | Separate condition; no ordinary replenishment alert. | US-LB-01, US-LB-02, US-TR-01 | Partly: invalid `last_reported` and missing from the newest feed (`test_pipeline.py`, `assert_empty_or_full_needs_fresh_evidence`); closed not yet |
| Station absent from newest feed | Visible as unknown; older data is not labeled current. | US-TR-01 | Yes (`test_pipeline.py`) |
| Collector stops | Freshness degrades and interval carry-forward expires. | US-LB-03, US-TR-01, US-TR-02 | Not yet |
| First observation is already empty | Actual incident start is unknown and labeled accordingly. | US-LB-03 | Yes (`test_pipeline.py`) |
| 10 empty minutes at 12 departures/hour | Estimate is 2; no double counting on rerun. | US-LT-01 | Estimate: yes (dbt unit test); rerun: not yet |
| Empty interval crosses an hour or midnight | Each segment uses its own local context and date. | US-LT-01 | Yes (dbt unit tests) |
| Long observation gap | Unsupported duration becomes unknown, not confirmed empty. | US-TR-02 | Not yet |
| Historical calendar hours have counts 10, 14, 0, 12 | Mean baseline is 9/hour when all four are eligible. | US-LT-01 | Not yet |
| Multiple weather vintages for one hour | Exactly one is selected; trip and interval totals do not multiply. | US-LT-01, US-TR-03 | Not yet |
| Station mapping is ambiguous or missing | Preserve the trip and unresolved identifier; do not duplicate a joined ride. | US-TR-03 | Not yet |
| Empty station has no baseline | Show estimate unavailable and reduce baseline coverage. | US-TR-04 | Yes (`test_pipeline.py`) |
| Identical inputs are loaded again | Row counts, intervals, and estimates remain unchanged. | All P0 stories | Not yet |
| Publication fails partway | Dashboard keeps a completed version and shows its true age. | US-TR-01 | Not yet |

Implement in this order:

1. **Immediately:** agree on the raw-object contract and keep the collector running.
2. **First vertical slice:** normalize station data, scope NYC, publish empty/full states with freshness.
3. **Observed time:** build shortage intervals, durations, and coverage indicators.
4. **Integrated estimate:** load a complete historical month and matching weather, resolve station IDs, build baselines, publish estimated losses.
5. **Broader evidence:** load further complete months, refine weather grouping, and expose fallback/sample information.
6. **Demo readiness:** prove reruns, restart recovery, clean-machine startup, and a real station's calculation lineage. Add P1 only after P0 works.

### Repository and jury handoff

The eventual repository must include the implementation, pinned dependencies, configuration example without secrets, and exact tested startup instructions. The startup commands exist: `make up` (README, Run section), with the key at `secrets/gcs-key.json`. Before submission, have a teammate run them from a clean checkout (M9).

The 10-15 minute presentation should show architecture, table grains, a live station collected today, its shortage timeline and loss calculation, a repeated load, and explicit trade-offs. Explain first production limits: local storage growth, writer throughput, weather approximation, incomplete station history, and the uncertainty of unmet-demand estimates.

## 13. Source references

- Hackathon brief (organizers' PDF, not in the repo): mission wording, available data, mandatory platform requirements, and jury deliverables.
- [Citi Bike GBFS discovery](https://gbfs.citibikenyc.com/gbfs/gbfs.json): discover source endpoints and version.
- [GBFS v2.3 reference](https://github.com/MobilityData/gbfs/blob/v2.3/gbfs.md): the collected feed reports `version: 2.3` (checked 2026-12-05). *(M0 review: was v1.1.)*
- [Citi Bike system data](https://citibikenyc.com/system-data): public trip-data origin and multi-part monthly files. The hackathon's supplied bucket is the agreed event input.
- [Open-Meteo historical weather](https://open-meteo.com/en/docs/historical-weather-api) and [forecast weather](https://open-meteo.com/en/docs): hourly weather sources and timezone controls.
- [DuckDB Parquet](https://duckdb.org/docs/stable/data/parquet/overview) and [concurrency](https://duckdb.org/docs/stable/connect/concurrency): processing and publication design references.
- [Streamlit fragments](https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment) and [caching](https://docs.streamlit.io/develop/concepts/architecture/caching): dashboard refresh and cache behavior.

## 14. P1 and P2 definitions, sanity checks and talking points

*Merged from the former `MISSIONS.md`. P0 formulas are in sections 3 and 9; this section covers what comes after P0 passes.*

### 14.1 Mission 2 — Demand patterns (P1)

**DP-01, usual departures:** `gold.demand_profile` (built in P0) shown as a heat map, weekday × local hour, for a chosen station, plus the top 20 stations by average daily departures. The P0 baseline uses the cold months (D8); for this view, the same calculation over all loaded months is acceptable if labelled.

- **Denominator:** every calendar hour in the loaded months, including zero-trip hours (`silver.station_hour`), limited to the station's supported period. Counting only busy hours would inflate the average.
- **Sanity check:** the system-wide weekday curve peaks around 8 am and 5–6 pm New York time. This also tests the time-zone handling (D3).

**DP-02, busiest routes:** trips per resolved start → end pair over the loaded months, with average duration. Round trips (start = end) are listed apart, because they're mostly leisure. Dashboard: top 20, as a table and as lines on the map.

**DP-03, rain effect:** for each historical hour, system trips joined to `silver.weather_hour` on the UTC hour.

- Compare wet and dry hours only within the same weekday type (weekday or weekend) and local hour: `effect = avg_trips(wet) / avg_trips(dry) − 1` per cell, then averaged across cells weighted by number of hours.
- **Why hourly:** in April, the daily averages for wet and dry weekdays barely differed (140k against 137k), yet the two rainiest days were the quietest (24.6 mm → 39k trips). Rain at 3 am doesn't stop a 6 pm commute.
- Dashboard: one headline ("rain cuts trips by X% in the hour") and the hourly curve, wet against dry.

**Done when:** each answers its question in a single query on a gold table and passes its sanity check.

### 14.2 Mission 4 — Usage over time (4a P1, 4b P2)

**UT-01, month after month (P1):** `gold.usage_monthly` — trips, trips per day, e-bike share (`electric_bike` trips ÷ trips), member share, average duration. Needs all 10 months loaded (D20). Dashboard: trips per month, and e-bike share on its own axis.

**Today vs usual (P2):** today's departures per hour estimated from drops in `num_bikes_available` between snapshots (D7), against the sum over NYC stations of the cold-month baseline for today's weekday and hour. The live estimate undercounts (a bike leaving and another arriving between two snapshots cancel out), so present the **shape** of `today / usual` during the day, not its absolute level, with each hour's weather alongside.

### 14.3 Mission 5, our own — next-hour shortage risk (LT-04, P2)

Extends the LT-02 action queue from stations empty **now** to stations **about to be** empty or full, while there's still time to send a truck. It needs an arrivals baseline next to the departures one.

- `net_outflow_per_min = (expected departures − expected arrivals) per hour / 60` for the current weekday and hour
- **Empty soon:** if positive, `minutes_to_empty = bikes_available / net_outflow_per_min`
- **Full soon:** the mirror case, `minutes_to_full = docks_available / net inflow per minute`
- **Ranking:** expected unmet departures in the next hour if nothing is done

Stations already empty aren't "predicted": they're on the live board.

### 14.4 P0 sanity checks (in addition to section 12)

- Every monitored NYC station appears exactly once in `live_board`, whatever its states.
- Durations are never negative.
- Today's estimated unmet departures stay a small share of a usual day's trips (a few percent at most). A larger number points to a units or time-zone bug.

### 14.5 Talking points for the jury

- **Why the formula matters** (brief: "a station empty for 40 minutes at its busiest hour matters more than one empty all night"):

| Station | Empty | Expected departures at that time | Estimated unmet departures |
|---|---|---|---|
| A | 40 min at 8 am | 30 per hour | 40 × 30 / 60 = **20** |
| B | 6 h overnight, 1–7 am | 0.5 per hour | 360 × 0.5 / 60 = **3** |

- **It's a lower bound:** the historical rate is itself lowered at stations that were often empty, because riders can't take a bike that isn't there.
- **Seasonality:** no December in the history; the cold-month baseline is a proxy (D8).
- **Bike type:** a station holding only e-bikes isn't empty, even if a rider wanted a classic bike.
