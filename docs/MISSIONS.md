# Missions — exact definitions

Status: **M0 draft**. Tables are described in [DATA_MODEL.md](DATA_MODEL.md); decisions D1–D16 are in [ARCHITECTURE.md](ARCHITECTURE.md#7-decision-log).

KPI IDs, user stories and acceptance checks are in [PRODUCT.md](PRODUCT.md); this document gives the formulas.

| Priority | Missions | KPIs |
|---|---|---|
| **P0** — first working release | 1 Live board, 3 Lost trips, plus trust KPIs | LB-01–03, LT-01–02, DQ-01–04 |
| **P1** — after P0 passes its checks | 2 Demand patterns, 4a Monthly usage | DP-01–03, UT-01 |
| **P2** — if time is left | 4b Today vs usual, 5 Next-hour shortage risk | LT-04 |

Mission 3 is the showpiece, because it combines all three sources.

---

## Mission 1 — Live board (P0)

**Question:** which stations are empty or full right now, and for how long?
**Decision it supports:** where to send a truck now.

**Definitions**

- **State now:** two independent conditions from the station's latest snapshot (D4, D5). **Empty** (LB-01) = installed, renting, fresh report, `num_bikes_available = 0`. **Full** (LB-02) = installed, returning, fresh report, `num_docks_available = 0`, never `capacity − bikes`.
- **Duration** (LB-03): now − `period_start_utc` of the ongoing rental or return period, shown separately for empty and full. The board says "observed empty since 08:02", because stations report every 2–4 minutes.
- **"At least" durations:** if the period started before our first snapshot (`started_before_collection`), the duration is shown as "≥ X min".
- **Stale board:** if the latest snapshot is more than 10 minutes old, the whole board shows a "collection delayed" banner instead of pretending it's live.

**Output:** `gold.live_board`, with one row per NYC station:

- `state`, `minutes_in_state`
- `bikes_available`, `ebikes_available`, `docks_available`, `capacity`
- `name`, `lat`, `lon`

**Dashboard:**

- a map coloured by state
- a table sorted by `minutes_in_state` (empty first, then full)
- counts per state at the top

**Sanity checks:**

- Empty + full + out of service + ok + unknown = number of NYC stations.
- Durations are never negative.

**Done when:** the board refreshes every 5 minutes on live data, and a station's duration grows between two refreshes.

---

## Mission 2 — Demand patterns (P1)

### 2a. Departures by station, hour of day and day of week

`avg_departures(station, weekday, hour)` = trips starting at the station on that weekday and hour ÷ number of those weekdays in the period.

**Denominator:** count every date in the period, including days with zero trips. Counting only days that have trips would inflate the average. A station's period is limited to the dates it existed (first to last trip), so new stations aren't diluted.

**Two baselines:**

- **all months** (Jan–Oct), for mission 2
- **cold months** (Jan, Feb, Mar, Oct), used as the December baseline in missions 3 and 4 (D8)

**Arrivals:** computed the same way (`avg_arrivals`); mission 5 needs them.

**Output:** `gold.demand_profile`. **Dashboard:** a heat map, weekday × hour, for a chosen station, plus the top 20 stations by average daily departures.

**Sanity check:** the system-wide weekday curve peaks around 8 am and 5–6 pm NY time. This also tests the time-zone handling (D3).

### 2b. Busiest routes

`trips(start, end)` over the period, for trips with both stations matched.

- Round trips (start = end) are listed apart, because they're mostly leisure.
- Also shows `avg_duration_min`.

**Output:** `gold.top_routes`. **Dashboard:** top 20 routes, as a table and as lines on the map.

### 2c. Effect of rain

For each historical hour, count system trips and join `silver.weather_hour` on `start_hour_utc`.

**Comparison:** compare rain buckets only within the same cell, meaning the same weekday type (weekday or weekend) and the same hour of day.

**Effect:** `effect = avg_trips(rain) / avg_trips(dry) − 1`, per cell, then averaged across cells weighted by number of hours.

**Why hourly:** in April, daily totals showed no effect (rainy weekdays 140k against dry 137k), because rain at 3 am doesn't stop a 6 pm commute (D10).

**Output:** `gold.rain_effect`. **Dashboard:** one headline number ("rain cuts trips by X%"), plus the curve by hour of day for dry against rainy hours.

**Done when:** each of 2a, 2b and 2c answers its question in a single query on a gold table, and passes its sanity check.

---

## Mission 3 — Lost trips today (P0, showpiece)

**Question:** how many trips did we probably lose today because a station had no bike, and which stations cost the most?
**Decision it supports:** which stations to prioritise in rebalancing, and at which hours.

**Formula (D9, LT-01):** each second of usable empty time costs the share of an hour's demand that would have happened in it. Intervals are split at local-hour boundaries and at New York midnight, so each piece uses its own hour's rate.

```
estimated_unmet_departures(station, today)
    = Σ over hour segments h of  rate(station, weekday(h), hour(h)) × empty_seconds(h) / 3600
```

Example from PRODUCT.md: empty 08:50–09:10, at 12/h before 9 and 24/h after → 12 × 10/60 + 24 × 10/60 = **6**.

**Label:** the dashboard may say "estimated lost trips", but it means **estimated unmet departures at monitored stations**. A rider may walk to a nearby station, so it isn't a count of riders lost to the network.

**No baseline:** a station without enough history (fewer than `BASELINE_MIN_SAMPLE_HOURS`) shows "estimate unavailable" and its empty time is published as *unscored*, never as zero (DQ-04).

**Inputs:**

- `rate` = `avg_departures` from `gold.demand_profile`, cold-month baseline (D8)
- empty minutes = `gold.station_interval` where `state = 'empty'`, clipped to today in NY time

**Not counted:** `unknown` and `out_of_service` minutes. We don't claim losses we can't observe.

**Worked example (why this matches the brief):**

| Station | Empty | Rate at that time | Lost trips |
|---|---|---|---|
| A | 40 min at 8 am | 30 departures / h | 40 × 30 / 60 = **20** |
| B | 6 h overnight, 1–7 am | 0.5 departures / h | 360 × 0.5 / 60 = **3** |

Station A, empty for 40 minutes at its busiest hour, costs almost 7 times more than B, empty all night.

**Action queue (LT-02):** currently empty stations ranked by their expected departures per hour **now**, with duration as a tie-breaker. A station that recovered leaves the queue, even if its loss today was high.

**Output:** `gold.lost_trips_station_day`, one row per station and New York date, with scored, unscored and unknown seconds. **Dashboard:**

- the system total for today
- the top 10 stations, with empty minutes and lost trips
- lost trips per hour of today
- the formula on screen

**Caveats to say out loud:**

- **It's a lower bound.** The historical rate is itself lowered at stations that were often empty in the past, because riders can't take a bike that isn't there.
- **No December history.** The cold-month baseline is a proxy (D8).
- **Partial bikes aren't counted.** A station holding only e-bikes isn't empty, even if a rider wanted a classic bike.

**Sanity check:** today's total lost trips is a small share of a usual day's trips (expect a few percent at most).

**Done when:** one number, a top 10 and the formula are visible on the dashboard, computed on today's collected data.

**Possible extension:** lost returns at **full** stations, using `avg_arrivals`. Those riders go to another station rather than being lost, but it measures a bad experience.

---

## Mission 4 — Usage over time (4a P1, 4b P2)

### 4a. Month after month

`gold.usage_monthly`, one row per month:

- trips and trips per day
- e-bike share = e-bike trips ÷ trips
- member share
- average duration

**Dashboard:** trips per month, and e-bike share per month on its own axis.

### 4b. Is today busier or quieter than usual?

- **Today:** `est_departures` per hour, from `silver.station_flow_hour` (live snapshot drops, D7).
- **Usual:** the sum over NYC stations of the cold-month `avg_departures` for today's weekday and hour (D8).
- **Ratio:** `today / usual` per hour, with the weather of each hour shown alongside.

**Caveat:** the live estimate undercounts (a bike leaving and another arriving within the same minute cancel out). So read the **shape and trend** of the ratio during the day rather than its absolute value, and say so.

**Output:** `gold.today_vs_usual`.

**Done when:** monthly trends are shown for Jan–Oct, and today's curve is drawn against the usual one.

---

## Mission 5 (our own, P2) — Where to send trucks in the next hour

**Why it matters:** it extends the LT-02 action queue (P0) from stations that are empty now to stations about to be. Missions 1 and 3 say where it went wrong. This one tells the operations team where it is **about to** go wrong, while there's still time to send a truck.

**Formulas:** for each station now,

- `net_outflow_per_min` = (`avg_departures` − `avg_arrivals`) for the current weekday and hour, ÷ 60
- **Empty soon:** if `net_outflow_per_min` > 0, then `minutes_to_empty` = `bikes_available` ÷ `net_outflow_per_min`
- **Full soon:** the mirror case, `minutes_to_full` = `docks_available` ÷ net inflow per minute
- **Priority:** expected lost trips in the next hour if nothing is done

**Output:** a ranked truck list: station, minutes until empty or full, bikes to add or remove.

**Done when:** the list is on the dashboard and is consistent with the live board. Stations already empty aren't "predicted"; they are on the board.
