# Gate 4 on ten simulated plants

What: `src/turbineiq/validation/gate4_plants.py`, whose docstring was written before the run. Ten plants (seeds 501 to
510), each with its own fouling and wash quality, run twice: once with the twin's own turbine model, once with a model
of its own (compressor efficiency, map shape, combustor losses). Band 0.3 / 0.3 / 0.2 points, as in gate 4.

**Result: 6 of 10 plants stay inside the band, the same six in both arms.** The largest error is 0.43 points.

Errors in points, as compressor flow / compressor efficiency / turbine efficiency:

| Plant | True loss at the end, flow / comp. eff. | Largest error, twin's model | Largest error, own model | Inside the band |
|---|---|---|---|---|
| 501 | 1.68 / 0.68 | 0.28 / 0.23 / 0.07 | 0.29 / 0.23 / 0.07 | yes |
| 502 | 0.99 / 0.88 | 0.29 / 0.27 / 0.11 | 0.29 / 0.27 / 0.11 | yes |
| 503 | 1.31 / 2.10 | 0.29 / 0.23 / 0.04 | 0.29 / 0.24 / 0.05 | yes |
| 504 | 0.60 / 0.70 | 0.19 / 0.15 / 0.09 | 0.18 / 0.15 / 0.09 | yes |
| 505 | 2.55 / 1.69 | 0.42 / 0.38 / 0.07 | 0.43 / 0.38 / 0.08 | **no** |
| 506 | 1.80 / 1.07 | 0.34 / 0.28 / 0.07 | 0.33 / 0.28 / 0.07 | **no** |
| 507 | 1.18 / 1.09 | 0.31 / 0.14 / 0.10 | 0.31 / 0.15 / 0.10 | **no** |
| 508 | 2.66 / 1.81 | 0.37 / 0.28 / 0.05 | 0.36 / 0.28 / 0.05 | **no** |
| 509 | 0.66 / 1.31 | 0.15 / 0.24 / 0.04 | 0.14 / 0.25 / 0.03 | yes |
| 510 | 1.77 / 0.90 | 0.23 / 0.14 / 0.03 | 0.24 / 0.14 / 0.03 | yes |

* **Model error is not the cause.** Giving the plant its own model changes the largest error by at most 0.012 points: the
  baseline removes it. The four failures fail with a matching model too.
* **The twin reports too little fouling.** At the end, it underestimates the flow loss on all ten plants (by 2 to 16 %)
  and the compressor efficiency loss on nine (by 3 to 24 %; the tenth is 10 % too high).
* A likely cause is lag: the filter allows only slow changes, and this test speeds fouling up. That was not tested.
* No false sensor alarm in the 20 runs.
* Gate 4's single plant (seed 41) passes only just, so its pass did not show that the band holds in general.

Limits: the ranges are assumptions, and the plant and the twin share the same equations. Only an 80 h trial of plant 501
was made before the full run. The same runs also finished on GitHub Actions (run 52566422533), but its files could not
be downloaded here, so these come from a second, local run and were not compared with that one.
