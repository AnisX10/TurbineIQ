# Hybrid prediction on the real turbine

`src/turbineiq/twin/hybrid.py` adds two things to the physics model: a linear site correction fitted on the first year,
and the mean error of the last 30 days of running, known when the forecast is made. Checked on UCI 551 at base load:
fitted on 2011 (2,162 h), scored on 2012 to 2015 (6,867 h). Full numbers: [summary.json](summary.json).

**These are exploratory results.** The test years were looked at many times before this was written, so a claim needs new
data. The forecast is told the weather; weather forecast error is not included.

| Mean error | Output | Discharge pressure | Exhaust temperature |
|---|---|---|---|
| Twin with fitted inlet cooler | 1.30 % | 1.18 % | 5.3 K |
| Hybrid, 7 days ahead | **1.14 %** | **1.04 %** | **2.2 K** |
| Hybrid, 30 days ahead | 1.23 % | 1.08 % | 2.3 K |
| Regression with the same updates, 7 days ahead | 1.22 % | 1.05 % | 2.2 K |
| Regression with the same updates, 30 days ahead | 1.32 % | 1.10 % | 2.4 K |

* **Most of the gain comes from the updates, not from the physics.** Regression with the same updates is nearly as good.
* **The 90 % range holds on average:** it contains the measurement 89 to 91 % of the time over the four years. It is too narrow in
  2012, where it contains 82 to 86 %, because one year of errors is all it has then, and at 30 days it also drops to
  84 % for exhaust temperature in 2014, when that reading shifted by about 5 K.
* Fuel flow and fouling cannot be checked here: the data has neither.
