"""Rebuild the Hassi R'Mel site climate from public station reports.

    python -m turbineiq.validation.derive_site_climate [--station 604591-99999]
                                                      [--years 2015 2024] [--cache data/external/isd]

Downloads NOAA Integrated Surface Database files (public domain, served from the
``noaa-isd-pds`` open-data bucket) for one station and prints:

* the simulator's ambient model
  ``T = mean + A_s cos(2 pi (day - d0) / 365.25) + A_d cos(2 pi (hour - h0) / 24)``
  fitted two ways: to the hourly air temperatures (UTC hours, as the simulator clock),
  and to the monthly means of the daily maximum and minimum (the one the simulator uses,
  because the reports are mostly made by day);
* the monthly means of the daily maximum and minimum;
* the share of days per month with dust or sand reported in the manual present-weather
  groups (``MW1``-``MW7``, WMO codes 06-09 and 30-35).

The numbers in ``plant.site_climate.SITE_CLIMATES["hassi_rmel"]`` come from this script
with its defaults. See ``docs/physics/SITE_CLIMATE.md``.
"""

from __future__ import annotations

import argparse
import gzip
import re
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

BUCKET = "https://noaa-isd-pds.s3.amazonaws.com"
DUST_CODES = {6, 7, 8, 9, *range(30, 36)}


def fetch(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - fixed https host
            path.write_bytes(response.read())
    return path


def read_temperatures(paths: list[Path]) -> tuple[list[datetime], np.ndarray]:
    """ISD-lite: year month day hour air_temp*10 ... (-9999 = missing)."""

    times, temps = [], []
    for path in paths:
        with gzip.open(path, "rt") as handle:
            for line in handle:
                fields = line.split()
                if len(fields) < 5 or int(fields[4]) == -9999:
                    continue
                times.append(datetime(*(int(f) for f in fields[:4])))
                temps.append(int(fields[4]) / 10.0)
    return times, np.array(temps)


def fit_ambient(times: list[datetime], temps: np.ndarray) -> dict[str, float]:
    day = np.array([t.timetuple().tm_yday + t.hour / 24.0 for t in times])
    hour = np.array([t.hour for t in times], float)
    design = np.column_stack(
        [
            np.ones_like(temps),
            np.cos(2 * np.pi * day / 365.25),
            np.sin(2 * np.pi * day / 365.25),
            np.cos(2 * np.pi * hour / 24.0),
            np.sin(2 * np.pi * hour / 24.0),
        ]
    )
    coef, *_ = np.linalg.lstsq(design, temps, rcond=None)
    mean, cs, ss, cd, sd = coef
    return {
        "observations": float(len(temps)),
        "annual_mean_c": float(mean),
        "seasonal_amplitude_k": float(np.hypot(cs, ss)),
        "hottest_day_of_year": float(np.degrees(np.arctan2(ss, cs)) % 360 * 365.25 / 360),
        "diurnal_amplitude_k": float(np.hypot(cd, sd)),
        "hottest_hour_utc": float(np.degrees(np.arctan2(sd, cd)) % 360 * 24 / 360),
        "residual_sd_k": float(np.std(temps - design @ coef)),
    }


def daily_extremes(times: list[datetime], temps: np.ndarray, min_reports: int = 6):
    """Monthly means of daily max and min, over days with at least ``min_reports`` reports."""

    days: dict = defaultdict(list)
    for when, value in zip(times, temps, strict=True):
        days[when.date()].append(value)
    by_month: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for date, values in days.items():
        if len(values) >= min_reports:
            by_month[date.month].append((max(values), min(values)))
    return {
        month: (float(np.mean([v[0] for v in rows])), float(np.mean([v[1] for v in rows])))
        for month, rows in sorted(by_month.items())
    }


def fit_from_extremes(extremes: dict[int, tuple[float, float]]) -> dict[str, float]:
    """The ambient model fitted to monthly means of daily max and min.

    Most reports are made between 06 and 18 UTC, so a fit to the hourly values leans on
    daytime and extrapolates the nights. The daily extremes weigh day and night equally;
    this is the fit the simulator uses (with the hottest hour from the hourly fit).
    """

    months = sorted(extremes)
    mid = np.array([(extremes[m][0] + extremes[m][1]) / 2 for m in months])
    half_range = np.array([(extremes[m][0] - extremes[m][1]) / 2 for m in months])
    day = np.array([datetime(2001, m, 15).timetuple().tm_yday for m in months], float)
    design = np.column_stack(
        [np.ones_like(mid), np.cos(2 * np.pi * day / 365.25), np.sin(2 * np.pi * day / 365.25)]
    )
    (mean, cs, ss), *_ = np.linalg.lstsq(design, mid, rcond=None)
    return {
        "annual_mean_c": float(mean),
        "seasonal_amplitude_k": float(np.hypot(cs, ss)),
        "hottest_day_of_year": float(np.degrees(np.arctan2(ss, cs)) % 360 * 365.25 / 360),
        "diurnal_amplitude_k": float(np.mean(half_range)),
    }


def dust_day_fractions(paths: list[Path]) -> dict[int, tuple[int, int]]:
    """(days with any report, days with dust reported) per month, from full ISD records."""

    reported: dict[int, set] = defaultdict(set)
    dusty: dict[int, set] = defaultdict(set)
    for path in paths:
        with gzip.open(path, "rt", errors="replace") as handle:
            for line in handle:
                date = line[15:23]
                month = int(date[4:6])
                reported[month].add(date)
                # Additional data starts after the mandatory section (105 characters).
                codes = {int(code) for code in re.findall(r"MW\d(\d\d)\d", line[105:])}
                if codes & DUST_CODES:
                    dusty[month].add(date)
    return {m: (len(reported[m]), len(dusty[m])) for m in range(1, 13)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--station", default="604591-99999")
    parser.add_argument("--years", nargs=2, type=int, default=(2015, 2024))
    parser.add_argument("--cache", type=Path, default=Path("data/external/isd"))
    args = parser.parse_args(argv)
    years = range(args.years[0], args.years[1] + 1)
    lite = [
        fetch(f"{BUCKET}/isd-lite/data/{y}/{args.station}-{y}.gz", args.cache / f"lite-{y}.gz")
        for y in years
    ]
    full = [
        fetch(f"{BUCKET}/data/{y}/{args.station}-{y}.gz", args.cache / f"full-{y}.gz")
        for y in years
    ]
    times, temps = read_temperatures(lite)
    print("fit to hourly reports (daytime-heavy):")
    for key, value in fit_ambient(times, temps).items():
        print(f"  {key}: {value:.2f}")
    extremes = daily_extremes(times, temps)
    print("fit to monthly daily max and min (used by the simulator):")
    for key, value in fit_from_extremes(extremes).items():
        print(f"  {key}: {value:.2f}")
    print("month  mean_daily_max_c  mean_daily_min_c  days  dust_days  dust_fraction")
    for month, (days, dusty) in dust_day_fractions(full).items():
        high, low = extremes.get(month, (float("nan"), float("nan")))
        share = dusty / days if days else float("nan")
        print(f"{month:5d}  {high:16.1f}  {low:16.1f}  {days:4d}  {dusty:9d}  {share:13.3f}")


if __name__ == "__main__":
    main()
