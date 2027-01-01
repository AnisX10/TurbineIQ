# Fault finder: result

**Passed** the rules [fixed before the run](PROTOCOL.md). Run once on GitHub on 1 January 2027: 300 simulated plant-years
on 30 new plants. Raw results: [results/](results/).

| Rule | Needed | Result |
|---|---|---|
| Healthy years with an alarm | at most 15 % | 5 of 90, and 2 crashed years counted as alarms: 8 % |
| Vane faults found within 90 days | at least 60 % | 38 of 60: 63 % |
| Vane and exhaust temperature faults named right | at least 80 % of those found | 56 of 61: 92 % |
| More found than the power alarm | interval above zero | 47 points more (95 % interval 38 to 56) |

| Found within 90 days | Fault finder | Largest likelihood ratio, no learning | Neural network | Usual power alarm |
|---|---|---|---|---|
| Vanes 1 to 4° more closed than they read | 38 of 60 | 38 | 35 | 4 |
| Exhaust temperature off by 3 to 10 K | 23 of 60 | 17 | 26 | 1 |
| Discharge temperature off by 2 to 6 K | 3 of 22 | 4 | 6 | 0 |
| Discharge pressure off by 0.1 to 0.3 bar | 13 of 22 | 13 | 13 | 0 |
| Fuel flow off by 1 to 3 % | 20 of 23 | 18 | 21 | 0 |
| Output off by 0.5 to 2 % | 9 of 23 | 8 | 10 | 0 |

* **For vanes, everything depends on how the plant runs.** It found 30 of 30 on plants that drop to part load every night,
  and 8 of 30 on plants that stay at base load. At one fixed operating point a closed vane looks like fouling. This split
  was not one of the rules; it was looked at afterwards. It suggests a few hours at part load now and then as a check.
* **The learning adds nothing that can be shown.** Faults found and named, over all six kinds: the classifier is 3 points
  better than the largest likelihood ratio (-2 to +8), the neural network 1 point better than the classifier (-2 to +5).
  The gain is in the physics patterns. By the rules the neural network does not replace the classifier, and the simplest
  method would do as well.
* **Small faults are mostly missed:** 4 of 13 vane faults below 2°, 20 of 24 above 3°.
* **Exhaust temperature faults are found less than half the time,** and discharge temperature faults hardly ever.
* **The pass on vane faults is narrow:** 36 were needed.
* **Three years crashed** with a file-reading error (`EOFError`) and were counted against the finder, as the rules say.

**Limits.** All simulated. The plants share the twin's equations. Faults start at once and stay, the first 60 days are
taken as healthy, and the scatter for discharge temperature and fuel is assumed. How often such faults happen in real plants
is not known, so no yearly saving can be claimed. The finder runs on stored data and is not connected to the live service.
