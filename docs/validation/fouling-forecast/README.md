# Fouling and fuel forecast

`src/turbineiq/twin/fouling_forecast.py` takes the fouling and fouling rate the estimator reports and says how much
fuel per MWh the fouling will cost in 7 and 30 days if nobody washes. Checked with
`python -m turbineiq.validation.fouling_forecast_check`. Full numbers: [summary.json](summary.json).

**All simulated and exploratory.** Settings were chosen on plants 301-330 and scored on 401-430, both used for
development before. The choice of one damping time per horizon was made after a first version, with one time for both,
had been scored on the same plants. The filter ran on the model's linear response, not the full twin.

Mean error of the extra fuel, in % of fuel per MWh:

| | 7 days, steady dust | 7 days, dust season | 30 days, steady dust | 30 days, dust season |
|---|---|---|---|---|
| Forecast | **0.11** | **0.12** | **0.29** | **0.53** |
| If today's loss simply stayed | 0.22 | 0.23 | 0.95 | 0.98 |
| If the plant fouled like the average plant | 0.09 | 0.14 | 0.28 | 0.42 |
| 90 % range holds the truth | 92 % | 89 % | 98 % | 80 % |

* **Much better than assuming nothing changes,** on 28 to 30 of 30 plants.
* **No better overall than knowing how the average plant fouls.** That curve comes from the simulator. A real site would
  need its own wash history to know it; the forecast needs none.
* **The 30-day range fails its target (85 to 95 %) in a dust season,** at 80 %, because a change in dust cannot be
  foreseen. In steady dust it is too wide, at 98 %.
