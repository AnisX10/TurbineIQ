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

## Limits

* **One lumped dust signal.** No particle size, no concentration in mg/m³ and no humidity. Real filters catch coarse
  sand far better than fine dust, and fine dust is what fouls a compressor.
* **Efficiency is taken at the start of each step.** Steps are 15 to 30 minutes against a filter time scale of
  thousands of hours.
* **The dust the filter lets through is not taken off its loading.** At 97 to 99.5 % efficiency the difference is
  below 3 %.
* **The twin and the advisor do not know about it.** The twin still estimates fouling from the gas-path sensors, so it
  sees the faster fouling after a filter change. The advisor does not yet price that cost when it advises a filter
  change: that is the first step of Phase 11b in the [research roadmap](../project/RESEARCH_ROADMAP.md).
* **Not used by the RQ2/RQ3 protocol or gate 5.** They run with it off. Switching it on would be a stated
  sensitivity case.
