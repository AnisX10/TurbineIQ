# Site climate: Hassi R'Mel, Algeria (Phase 11a)

The simulator's original ambient is an illustrative inland North African site at about sea level, with the same
dust every day. Phase 11a adds a named climate fitted to a real place, so a gate 5 comparison can be run where a
plant like this would actually stand:

```
python -m turbineiq.validation.gate5 --climate hassi_rmel ...
```

Without `--climate` (or with `generic`) every result is exactly as before.

## Why Hassi R'Mel

Hassi R'Mel, in Laghouat province, holds Algeria's largest gas field and its first integrated solar combined cycle
plant, with gas turbines working in hot, dusty desert air. The [research roadmap](../project/RESEARCH_ROADMAP.md)
(Phase 11) explains how this site leads to a possible hybrid solar–gas extension. This page covers only the climate.

## Data

NOAA Integrated Surface Database, station **604591-99999 "HASSI R MEL"** (32.917 N, 3.300 E, 794 m), years 2015 to
2024, read from the public `noaa-isd-pds` open-data bucket. The data are US-government public domain. They are not
committed: `python -m turbineiq.validation.derive_site_climate` downloads them into `data/external/isd/` and prints
every number below.

46,495 temperature reports. Most were made between 06 and 18 UTC (about 3,400 per hour of day against about 120 at
night), so night-time values are sparse.

| Month | Mean daily max (°C) | Mean daily min (°C) | Days with reports | Days with dust reported | Share |
|---|---|---|---|---|---|
| Jan | 15.0 | 2.9 | 310 | 45 | 0.15 |
| Feb | 17.1 | 5.3 | 281 | 65 | 0.23 |
| Mar | 20.4 | 8.1 | 306 | 90 | 0.29 |
| Apr | 25.4 | 13.1 | 300 | 92 | 0.31 |
| May | 30.5 | 18.7 | 309 | 85 | 0.28 |
| Jun | 36.4 | 24.2 | 300 | 84 | 0.28 |
| Jul | 39.7 | 27.3 | 310 | 26 | 0.08 |
| Aug | 38.0 | 25.6 | 310 | 48 | 0.16 |
| Sep | 33.2 | 21.4 | 299 | 42 | 0.14 |
| Oct | 26.7 | 14.8 | 310 | 35 | 0.11 |
| Nov | 19.8 | 8.5 | 296 | 38 | 0.13 |
| Dec | 16.1 | 4.7 | 310 | 42 | 0.14 |

Daily max and min use days with at least six reports. Because night reports are sparse, the daily minimum is
probably a little too warm.

A dust day is a day with any manual present-weather report (`MW1` to `MW7`) of WMO code 06 to 09 (dust in
suspension, dust or sand raised by wind, dust whirls, duststorm in sight) or 30 to 35 (duststorm or sandstorm). Dust
is reported on about one day in five. It peaks from February to June and drops sharply in July. True duststorms
(codes 09 and 30 to 35) are rare: 19 days in ten years.

## What the simulator uses

**Ambient temperature.** The simulator's model is `T = mean + A_s cos(2π(day − d0)/365.25) + A_d cos(2π(hour − h0)/24)`.
It is fitted to the monthly means of daily max and min, which weigh day and night equally: mean 20.6 °C, seasonal
amplitude 12.0 K, hottest day 200 (19 July), daily amplitude 6.0 K. The hottest hour, 14.8 UTC (about 15:50 local),
comes from a fit to the hourly reports. The fit to hourly reports alone gives 19.7 °C, 12.6 K, day 201 and 6.6 K; it
leans on daytime data and extrapolates the nights. The model comes within about 1 K of the station's monthly means of
daily max and min in January and July (checked in `tests/test_site_climate.py`).

**Air pressure.** 0.921 bar, the standard atmosphere at 794 m (the generic site uses 0.995 bar). Most reports carry
no sea-level pressure, so weather-driven pressure swings are left out. Thinner air is the largest single effect: on
the same July morning the unit makes about 7 % less power than at the generic site (34.0 against 36.4 MW in the smoke
test).

**Dust days** (`plant.dust`). Each day of a run is drawn as a dust day with its month's share, on its own random
stream (seed, 5), so drawing it moves no other random number in the plant. On a dust day, filter loading and
compressor fouling run `dust_day_factor` = 4 times faster than on a clear day. Clear days are scaled down so that
the multiplier averages 1 over a year. The dust changes *when* filters load and compressors foul, not *how much*
over a year, so the site's measured filter loading rate (the site profile) still holds on average. One multiplier
drives both the filter and the compressor, because the same dust does both.

## Limits

- **The factor 4 is an assumption.** No public record links a dust report to a filter pressure rise or to compressor
  fouling. Calibrating it needs a site's own filter ΔP history with dates.
- **Smooth cycles, not replayed weather.** Heat waves, cold snaps and the timing of single storms are not replayed;
  only the monthly dust frequency is real. Humidity (about 37 % on average, 19 % in July) is not used by the
  simulator.
- **One station, one decade.** Climate trends and year-to-year changes are averaged out.
- **The rest of the plant is unchanged.** Fouling depth, wash recovery, prices and the 6B.03 model are the same
  assumptions as everywhere else in gate 5.

## First look

One plant, so an illustration rather than a result: development seed 101, daily cycle, one year, no crew or grid
limits, generic filter (no site profile). Run on 2026-12-15 with `gate5 --days 365 --seeds 1 --first-seed 101
--environments daily_cycle [--climate hassi_rmel]`.

| | Generic site | Hassi R'Mel |
|---|---|---|
| Energy, twin (MWh) | 296,246 | 286,097 (−3.4 %) |
| Net margin, twin (USD) | 4,738,198 | 4,675,563 |
| Net margin, 30-day calendar (USD) | 4,673,801 | 4,609,242 |
| Net margin, 60-day calendar (USD) | 4,727,877 | 4,666,470 |
| Twin − 30-day calendar (USD) | +64,397 | +66,321 |
| Twin − 60-day calendar (USD) | +10,321 | +9,093 |
| Twin wash days | 64, 139, 211, 293 | 63, 140, 219, 293 |
| Filter changes, trips (all policies) | 3, 0 | 3, 0 |

The site costs about 3 % of the year's energy, mostly through the thinner air. The twin's lead over both calendars
barely moves. With the year's dust held equal, moving it into spring shifts the twin's washes by a few days, not by
weeks. Whether that holds across plants is for the site case on test seeds 2001 to 2010 (research roadmap,
sensitivity).
