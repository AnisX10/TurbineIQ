"""Fuel, CO2 and margin per wash policy, read from the two saved final tests. Runs no simulation.

Exploratory: chosen after both tests were known. Run from the repository root:
    python docs/validation/research/energy/energy_analysis.py
"""

import json
from pathlib import Path
from statistics import mean, stdev

ROOT = Path(__file__).resolve().parents[1]
CO2_KG_PER_GJ = 44.0095 / 16.0425 / 50.03e-3  # pure methane, the model's fuel (LHV 50.03 MJ/kg)
T95 = {30: 2.045, 60: 2.001}
ENVIRONMENTS = ("constant", "dust_season", "daily_cycle")


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def interval(values):
    centre, half = mean(values), T95[len(values)] * stdev(values) / len(values) ** 0.5
    return f"{centre:+.3f} ({centre - half:+.3f} to {centre + half:+.3f})"


def amounts(run):
    """Energy (MWh), CO2 intensity (kg/MWh), washes and margin, per year."""
    a = run.get("rolling_year_amounts") or {
        "energy_mwh": run["energy_mwh"] / 2,
        "fuel_gj": run["fuel_gj"] / 2,
        "washes": run["washes"] / 2,
    }
    return (a["energy_mwh"], a["fuel_gj"] / a["energy_mwh"] * CO2_KG_PER_GJ, a["washes"], run["rolling_year_usd"])


def compare(title, twin, other):
    pairs = [(twin[s], other[s]) for s in sorted(twin)]
    print(
        f"{title} | {interval([(t[1] / c[1] - 1) * 100 for t, c in pairs])}"
        f" | {interval([(t[1] - c[1]) * c[0] / 1000 for t, c in pairs])}"
        f" | {interval([t[0] - c[0] for t, c in pairs])}"
        f" | {interval([t[2] - c[2] for t, c in pairs])}"
        f" | {interval([(t[3] - c[3]) / 1000 for t, c in pairs])}"
    )


HEAD = (
    "twin minus calendar | fuel and CO2 per MWh, % | CO2 at equal output, t/yr"
    " | energy, MWh/yr | washes/yr | margin, kUSD/yr"
)


def main():
    print(f"CO2 factor {CO2_KG_PER_GJ:.2f} kg/GJ\n\nFIRST TEST (mean of the two years)\n{HEAD}")
    for case in ("C0", "C1", "C2"):
        table = {}
        for run in read(ROOT / "test" / case / "runs.jsonl"):
            table.setdefault((run["environment"], run["policy"]), {})[run["seed"]] = amounts(run)
        for env in ENVIRONMENTS:
            # The calendars frozen for that test: 45 days, or 60 (C0) and 90 (C1, C2) when cycling.
            tuned = "calendar_45d" if env != "daily_cycle" else "calendar_60d" if case == "C0" else "calendar_90d"
            compare(f"{case} {env} vs {tuned}", table[env, "twin"], table[env, tuned])

    print(f"\nSECOND TEST (rolling year)\n{HEAD}")
    table = {}
    for run in read(ROOT / "adaptivity-test" / "runs.jsonl"):
        table.setdefault((run["stress"], run["environment"], run["policy"]), {})[run["seed"]] = amounts(run)
    used = json.loads((ROOT / "adaptivity-test" / "decisions.json").read_text())["details"]
    for env in ENVIRONMENTS:
        nominal = "calendar_75d" if env == "daily_cycle" else "calendar_40d"
        compare(f"usual {env} vs {nominal}", table[None, env, "twin"], table[None, env, nominal])
        for name, choice in used[env]["calendar_used"].items():
            if len(choice) == 60:
                other = {int(s): table["drawn", env, c][int(s)] for s, c in choice.items()}
                compare(f"varied {env} vs {name}", table["drawn", env, "twin"], other)

    print("\nWASH INTERVAL TRADE-OFF, varied conditions, means of 60 plants")
    print("interval | washes/yr | CO2 kg/MWh | energy MWh/yr | margin kUSD/yr below the best interval on average")
    for env in ENVIRONMENTS:
        rows = {p: v for (s, e, p), v in table.items() if s == "drawn" and e == env}
        best = max(mean(a[3] for a in v.values()) for p, v in rows.items() if p != "twin")
        print(env)
        for policy, v in sorted(rows.items(), key=lambda kv: (kv[0] == "twin", len(kv[0]), kv[0])):
            m = [mean(a[i] for a in v.values()) for i in range(4)]
            print(f"  {policy} | {m[2]:.1f} | {m[1]:.2f} | {m[0]:.0f} | {(best - m[3]) / 1000:+.1f}")
        # Washing more often than the best average interval: margin given up per tonne of CO2 avoided.
        base = max((p for p in rows if p != "twin"), key=lambda p: mean(a[3] for a in rows[p].values()))
        for policy in ("calendar_30d", "calendar_20d"):
            cost = mean(rows[base][s][3] - rows[policy][s][3] for s in rows[base])
            tonnes = mean((rows[base][s][1] - rows[policy][s][1]) * rows[base][s][0] / 1000 for s in rows[base])
            print(f"  {base} to {policy}: {cost:.0f} USD/yr, {tonnes:.0f} t CO2/yr, {cost / tonnes:.0f} USD/t")


if __name__ == "__main__":
    main()
