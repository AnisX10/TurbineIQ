# Test of the estimator that tracks the fouling rate: rules fixed before the run

Written and committed on 1 January 2027, before any of the plants below was simulated. The code is
`src/turbineiq/validation/gate4_tracking.py`.

**Question.** The [ten-plant check](../gate4-plants/README.md) kept 6 of 10 plants inside the band and reported too
little fouling. Does the estimator with fouling rates as states (`tracking_config()`) do better on plants nobody has used?

* **Plants:** seeds 7001 to 7030, used nowhere else. Each draws its fouling, wash quality and turbine model as in
  `gate4_plants.py`, arm `mismatch`, so the plant's model differs from the twin's.
* **Run:** the unchanged gate 4 scenario, 336 h, hourly data. Each plant is run twice with the same noise: present
  estimator, tracking estimator.
* **Band:** 0.3 points for compressor flow, 0.3 for compressor efficiency and 0.2 for turbine efficiency, largest error,
  over the hours gate 4 scores.
* **The tracking estimator passes if both hold:**
  1. at least 24 of the 30 plants stay inside the band;
  2. it raises a false sensor alarm on no more plants than the present estimator does.
* Also reported, without a pass mark: the present estimator's count, the paired change in the largest error with its 95 %
  t-interval, the mean signed flow error at the end, and the time to flag gate 4's exhaust sensor drift (seed 41).
* A run that crashes counts as outside the band. No plant is dropped or redrawn.
* **Once.** The result is reported whichever way it goes, and the settings are not changed after it. If it fails, the
  present estimator stays and the reason is reported.

**Known before the run.** The settings were chosen on a fast linear copy of the estimator and on the ten used plants
(501 to 510), where a trial kept 9 of 10 inside the band. Plant and twin share their equations, and fouling here is several
times faster than on the simulated plants of the profit tests, so a pass is not evidence about a real turbine.
