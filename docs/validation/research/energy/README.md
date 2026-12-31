# Fuel and CO2 of wash timing, from the two saved tests

Read from the saved runs of both final tests by [energy_analysis.py](energy_analysis.py); no simulation was run. Full
output: [energy_analysis.txt](energy_analysis.txt). **Exploratory:** this question was asked on 31 Dec 2026, after both
results were known. Everything is simulated. No figure here is a saving at a real plant.

CO2 is 54.83 kg per GJ of fuel (pure methane, as in the model). It is proportional to fuel, so the CO2 and fuel
changes per MWh are the same percentage. Fuel burned during a restart is not modelled. Intervals are 95 % t intervals
over plants, with no correction for the number of comparisons.

## The twin against the calendars, fuel and CO2 per MWh

| Test | Compared with | `constant` | `dust_season` | `daily_cycle` |
|---|---|---|---|---|
| First, no limits | Tuned calendar | +0.04 (−0.01 to +0.10) % | +0.06 (−0.00 to +0.11) % | +0.13 (+0.08 to +0.18) % |
| First, day crew | Tuned calendar | +0.06 (+0.01 to +0.11) % | +0.06 (+0.00 to +0.11) % | −0.11 (−0.17 to −0.04) % |
| First, day crew and tight grid | Tuned calendar | +0.06 (+0.01 to +0.11) % | +0.05 (−0.00 to +0.11) % | −0.13 (−0.19 to −0.07) % |
| Second, usual conditions | Tuned calendar | −0.08 (−0.12 to −0.04) % | −0.09 (−0.14 to −0.05) % | −0.07 (−0.12 to −0.02) % |
| Second, varied conditions | Calendar updated for prices | −0.06 (−0.11 to +0.00) % | −0.06 (−0.12 to +0.01) % | +0.13 (+0.09 to +0.18) % |
| Second, varied conditions | Calendar never updated | −0.14 (−0.21 to −0.06) % | −0.15 (−0.23 to −0.07) % | −0.05 (−0.12 to +0.01) % |
| Second, varied conditions | Best interval in hindsight | −0.06 (−0.08 to −0.03) % | −0.07 (−0.10 to −0.04) % | +0.11 (+0.08 to +0.14) % |

The changes are about a tenth of a percent, in both directions. The sign follows the number of washes: a policy that
washes more often burns less fuel per MWh. The twin aims at profit and does not aim at fuel.

## Profit against fuel

Second test, varied conditions, means over 60 plants. The margin column is the yearly margin given up against the
interval that earns most on average.

| Pattern | Policy | Washes a year | CO2, kg/MWh | Margin given up, kUSD a year |
|---|---|---|---|---|
| `constant` | 20 days | 18.2 | 614.12 | +60.6 |
| `constant` | 30 days | 12.2 | 615.60 | +4.1 |
| `constant` | 40 days | 9.1 | 616.73 | +0.0 |
| `constant` | 60 days | 6.1 | 618.37 | +27.0 |
| `constant` | 120 days | 3.0 | 621.02 | +113.8 |
| `constant` | twin | 11.1 | 615.87 | −21.3 |
| `daily_cycle` | 20 days | 18.2 | 639.75 | +117.1 |
| `daily_cycle` | 30 days | 12.2 | 640.99 | +36.7 |
| `daily_cycle` | 40 days | 9.1 | 641.91 | +9.6 |
| `daily_cycle` | 60 days | 6.1 | 643.22 | +0.0 |
| `daily_cycle` | 120 days | 3.0 | 645.31 | +23.5 |
| `daily_cycle` | twin | 5.1 | 643.59 | −14.3 |

| From the best average interval to | Pattern | Margin given up, USD a year | CO2 avoided, t a year | USD per tonne |
|---|---|---|---|---|
| 30 days (from 40) | `constant` | 4,118 | 389 | 11 |
| 20 days (from 40) | `constant` | 60,623 | 898 | 67 |
| 30 days (from 40) | `dust_season` | 3,856 | 391 | 10 |
| 20 days (from 40) | `dust_season` | 56,296 | 921 | 61 |
| 30 days (from 60) | `daily_cycle` | 36,678 | 663 | 55 |
| 20 days (from 60) | `daily_cycle` | 117,141 | 1,031 | 114 |

CO2 avoided is counted at equal output. The cost per tonne depends on the assumed prices, wash cost and 8 h stop, and is
a ratio of two averages. A dearer wash or a longer stop would raise it.
