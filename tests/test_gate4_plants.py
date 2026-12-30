from turbineiq.engineering.ge6b03 import ModelAssumptions
from turbineiq.plant.degradation import DegradationRates
from turbineiq.validation.gate4_plants import MODEL_KEYS, RANGES, SEEDS, draw_plant


def test_draws_are_repeatable_distinct_and_in_range():
    plants = [draw_plant(seed) for seed in SEEDS]
    assert plants == [draw_plant(seed) for seed in SEEDS]
    assert len({tuple(p.values()) for p in plants}) == len(SEEDS)
    for plant in plants:
        for name, (low, high) in RANGES.items():
            assert low <= plant[name] <= high


def test_every_draw_reaches_the_plant():
    plant = draw_plant(SEEDS[0])
    ModelAssumptions(**{k: v for k, v in plant.items() if k in MODEL_KEYS})
    DegradationRates(**{k: v for k, v in plant.items() if k not in MODEL_KEYS})
    # The four model errors go to the plant's model, the four fouling draws to its rates.
    assert sum(k in MODEL_KEYS for k in plant) == 4
