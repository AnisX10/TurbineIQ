# Filter penetration: the filter decides how much dust fouls the compressor (Phase 11a, optional)

[`plant.dust`](SITE_CLIMATE.md) makes one dust record drive both the inlet filters and compressor fouling: on a dust
day the simulator's environment multiplier rises by the dust-day factor, and filter loading and fouling speed up
together. What it does not model is that **the filter decides how much of that dust reaches the compressor**. A clean
filter and a caked filter let the same dust through, so a filter change never costs the compressor anything.

`DegradationRates` in `src/turbineiq/plant/degradation.py` adds an optional penetration factor. It is **off by
default**: with the two efficiencies at 0 the factor is exactly 1 and the fouling update is the one on the base
branch, with or without a dust calendar.

## How it combines with dust days

In each running step the simulator builds one multiplier, as before:
`season x environment (training dust storm) x plant.dust dust-day multiplier`. Then:

| Part | Rate multiplied by |
|---|---|
| Filter loading | the multiplier (unchanged) |
| Compressor fouling | the multiplier **x penetration factor** |

So a dust day still brings `dust_day_factor` times the dust of a clear day, and the filter's state then decides how
much of that dust fouls the compressor. The yearly dust total that `plant.dust` keeps fixed is untouched.

## Relations

| Part | Relation | Values when switched on (assumed) |
|---|---|---|
| Filter efficiency | `eff(m) = caked - (caked - clean) * exp(-m / filter_cake_h)`, with `m` the dust held in clean-equivalent fired hours (the same state that sets the pressure drop) | `filter_efficiency_clean` 0.97, `filter_efficiency_caked` 0.995, same `filter_cake_h` (2000 h) as the pressure-drop curve |
| Penetration factor | `(1 - eff(m)) / (1 - reference)` | `filter_efficiency_reference` 0.99 |

The efficiencies are orders of magnitude for a static filter house whose efficiency rises as the dust cake forms, not
a vendor curve or a measured filter class. The reference fixes what "normal" fouling means: the existing fouling rates
are read as the rates behind a filter that catches 99 % of the dust.

With these values a freshly changed filter lets about 3 % of the dust through, three times the reference, so the
compressor fouls about three times faster for the first few hundred hours, more so if that period has dust days. A
filter near the end of its life lets about 0.5 % through. An early filter change now has a compressor cost, so filter
change and compressor wash become one decision, not two.

## How to use it

Pass the efficiencies in the rates, in Python or in a training scenario's `[rates]` table:

```toml
[rates]
filter_efficiency_clean = 0.97
filter_efficiency_caked = 0.995
```

`tests/test_dust_coupling.py` covers: the default is the old update exactly, the factor multiplies the `plant.dust`
dust-day multiplier (fouling) while filter loading takes the multiplier alone, efficiency rises with loading, a fresh
filter fouls the compressor faster, an early filter change costs compressor fouling, and bad efficiencies are refused.

## The advisor prices it (Phase 11b, step 1, optional)

`AdvisorConfig.filter_penetration` takes the advisor's assumed filter (a `DegradationRates` with the efficiencies
set). It is `None` by default, and then the advisor, its figures and its recommendations are exactly as before.

When it is set, the cost of a filter change in the average-cost rule gains the extra compressor fouling the change
brings before the next wash. This is a first-order estimate:

| Step | How |
|---|---|
| Fouling growth | `g = wash loss rate / hours since the last wash` (USD/h per hour), taking the loss to grow linearly behind the current filter |
| Next wash | The average-cost rule for a linear loss puts the wash cycle at `T = sqrt(2 C_wash / g)`, so the next wash is about `R = T - t` away (at most a year) |
| Current filter | Dust held from the measured pressure drop, moved onto the assumed curve's clean value; penetration `p_now` |
| Extra fouling | `E(s) = integral_0^s (p(u) / p_now - 1) du`, with `u` hours since the change, from a clean filter |
| Cost | `integral_0^R g * E(s) ds`, in 24 h steps |

Fouling after the next wash is not counted, because the wash removes it. So changing a filter just before a wash costs
the compressor almost nothing, and changing a filter that is still nearly clean costs little because the new one lets
through about what the old one did. The cost rule then holds back filter changes in the middle of a wash cycle and
tends to put them next to a wash. The pressure-drop limit still forces a change whatever the cost. The recommendation
text and the figure `filter_compressor_cost_usd` say how much of the filter cost is compressor fouling.

With the test numbers in `tests/test_filter_change_pricing.py` (stub losses, wash due after about 890 h, filter at
20 mbar), the compressor share of a filter change is about 20,600 USD just after a wash, 8,500 USD 400 h in and 0 when
the wash is due. On a filter ramp that would be changed by the cost rule at 2,688 h, the priced advisor waits until
2,996 h. Those are stub numbers for the tests, not a result.

Limits of the estimate: it takes the loss as linear in time and the dust as steady (no dust days in the forecast),
counts the time in clean-equivalent hours, and ignores the part of the fouling a wash leaves behind. The advisor does
not yet book the filter change *with* the wash: it only prices the change, and the wash planner (Phase 10) still
plans washes alone. Booking both in one outage is the joint planner of Phase 11b, step 4.

## Limits

* **One lumped dust signal.** No particle size, no concentration in mg/m³ and no humidity. Real filters catch coarse
  sand far better than fine dust, and fine dust is what fouls a compressor.
* **Efficiency is taken at the start of each step.** Steps are 15 to 30 minutes against a filter time scale of
  thousands of hours.
* **The dust the filter lets through is not taken off its loading.** At 97 to 99.5 % efficiency the difference is
  below 3 %.
* **The twin does not model it; the advisor can price it (optional).** The twin still estimates fouling from the
  gas-path sensors, so it sees the faster fouling after a filter change. The advisor prices that cost only when
  `AdvisorConfig.filter_penetration` is set (see below).
* **Not used by the RQ2/RQ3 protocol or gate 5.** They run with it off. Switching it on would be a stated
  sensitivity case.
