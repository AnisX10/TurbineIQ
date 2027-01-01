# Estimator that tracks the fouling rate: result

**Passed** the rules [fixed before the run](PROTOCOL.md): 25 of 30 new plants inside the band (24 needed), with no false
sensor alarms. Run once on GitHub on 1 January 2027, plants 7001 to 7030. Raw results: [results/](results/).

| | Present estimator | Tracks the fouling rate |
|---|---|---|
| Plants inside the band | 22 of 30 | **25 of 30** |
| False sensor alarms | 0 | 0 |
| Largest flow error, mean over plants (points) | 0.23 | **0.17** |
| Largest compressor efficiency error, mean | 0.24 | **0.20** |
| Largest turbine efficiency error, mean | 0.06 | 0.06 |
| Worst error on any plant | 0.42 | 0.37 |
| Mean flow error at the end (positive: too little fouling) | +0.12 | -0.03 |
| Exhaust sensor drift flagged at | 3.6 K | 3.6 K |

* **The error is smaller on average.** Largest flow error: -0.060 points (95 % interval -0.081 to -0.039). Compressor
  efficiency: -0.045 (-0.064 to -0.025).
* **The underestimate of fouling is mostly gone** at the end of the run.
* **Three more plants inside the band is a small change on 30 plants,** and the pass is by one plant. The present
  estimator also did better here (22 of 30) than on the first ten plants (6 of 10), so the earlier jump from 6 to 9 of
  10 overstated the gain.
* **Five plants in 30 still leave the band.**
* **Limits.** All simulated. Plant and twin share their equations, and fouling here is several times faster than on the
  plants of the profit tests, which use the present estimator and are not changed by this. Whether the better estimate
  earns more money was not tested.

The option stays off by default, so earlier results can be reproduced. Turn it on with
`HealthEstimator(config=tracking_config())`.
