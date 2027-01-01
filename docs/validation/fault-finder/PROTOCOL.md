# Test of the fault finder: rules fixed before the run

Written and committed on 1 January 2027, before any of the plants below was simulated. The code is
`src/turbineiq/validation/fault_finder_check.py`; the finder is `src/turbineiq/twin/fault_finder.py`, with its fitted
values in `fault_finder_model.json` and all alarm levels in [levels.json](levels.json).

**Question.** Can the twin find a fault that hides behind normal fouling, name it, and do so more often than the usual
alarm on weather-corrected output?

* **Plants:** seeds 9001 to 9030, used nowhere else. Each differs from the twin's model and fouls at its own rate.
* **Plant-years:** ten per plant, 300 in all: 90 healthy, 60 with the vanes 1 to 4° more closed than they read, 60 with an
  exhaust temperature reading 3 to 10 K off, and 90 with an error in discharge temperature, discharge pressure, fuel flow
  or output. Each fault starts at once on a day between 60 and 270, and stays. Half the years are at base load, half drop
  to 32 MW every night.
* **Simulation:** TESPy solved at every sample, every four hours. Training used a linearised plant. A sample
  the solver gives up on is taken from the linearised plant; above 1 % of a year, the year counts as crashed.
* **Scatter:** besides instrument noise, readings carry the scatter a real turbine shows around a good model. Its size
  for output, discharge pressure and exhaust temperature was measured on UCI 551; for discharge temperature and fuel it
  is assumed. Each one is multiplied by its own factor between 0.6 and 1.7, drawn for each plant-year and unknown to the
  finder, which measures it over the first 60 days.
* **Found** means the first alarm of the year comes within 90 days after the fault starts. An alarm before the start
  means the fault is not found. The fault is named seven days after the alarm.

**The finder passes if all four hold:**

1. an alarm in at most 15 % of the healthy years;
2. at least 60 % of the vane faults found;
3. of the vane and exhaust temperature faults found, at least 80 % named right;
4. it finds more vane and exhaust temperature faults than the power alarm: the 95 % interval of the difference, drawing
   whole plants again, lies above zero.

**Also decided by the test.** The finder names faults with a linear classifier on the physics patterns. Two others run on the
same plant-years:

* a neural network in its place ([network.json](network.json)). It replaces the linear one only if it finds and names more
  faults over all six kinds, with the 95 % interval above zero. In development the two were about equal;
* the largest likelihood ratio alone, with no learning (`patterns`). If the linear classifier does not beat it in the same
  way, the learned step is not worth having, and that is reported.

* A crashed year counts as a fault not found, or as a false alarm if healthy.
* **Once.** The result is reported whichever way it goes, and nothing is changed after it.

**Known before the run.** A first version assumed one size of scatter, and raised an alarm in 92 % of healthy development
years when the scatter was half as large again. The finder now measures it. Every alarm level was set for an alarm in 5 %
of healthy years on plants 8001 to 8024; the result on 8025 to 8040 is in [development.json](development.json). The test
plants share the twin's equations, their scatter behaves as in training, and how often such faults occur in real plants is
not known. So a pass is not evidence about a real turbine.
