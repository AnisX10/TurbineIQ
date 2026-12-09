Twin net margin minus calendar, USD per year, 8 seeds (simulator, real UCI 551 filter)

| Scenario | Pattern | vs 30-day: mean (90 % CI), won | vs 60-day: mean (90 % CI), won |
|---|---|---|---|
| base: base case (no change) | constant | +24.0k (+14.9k to +33.1k), 8/8 | +33.1k (+14.3k to +52.0k), 7/8 |
| base: base case (no change) | dust_season | +23.9k (+11.6k to +36.2k), 7/8 | +33.9k (+3.3k to +64.5k), 5/8 |
| base: base case (no change) | daily_cycle | +43.7k (+29.1k to +58.3k), 8/8 | +5.6k (-0.9k to +12.1k), 5/8 |
| slow_fouling: fouling half as fast and half as deep | constant | +95.8k (+78.0k to +113.5k), 8/8 | +18.7k (+10.2k to +27.1k), 7/8 |
| slow_fouling: fouling half as fast and half as deep | dust_season | +82.8k (+69.3k to +96.3k), 8/8 | +10.8k (+3.4k to +18.2k), 6/8 |
| slow_fouling: fouling half as fast and half as deep | daily_cycle | +115.8k (+100.4k to +131.2k), 8/8 | +31.0k (+20.8k to +41.3k), 8/8 |
| fast_fouling: fouling twice as fast and 1.5 times as deep | constant | +22.4k (+9.2k to +35.6k), 7/8 | +115.7k (+60.0k to +171.3k), 8/8 |
| fast_fouling: fouling twice as fast and 1.5 times as deep | dust_season | +30.5k (+9.1k to +52.0k), 8/8 | +107.2k (+42.5k to +171.8k), 8/8 |
| fast_fouling: fouling twice as fast and 1.5 times as deep | daily_cycle | +7.6k (-4.5k to +19.7k), 6/8 | +15.8k (-2.4k to +34.0k), 6/8 |
| poor_wash: a wash leaves 30-50 % of the fouling (base 8-25 %) | constant | +18.6k (+5.6k to +31.5k), 7/8 | +22.4k (+6.8k to +38.0k), 7/8 |
| poor_wash: a wash leaves 30-50 % of the fouling (base 8-25 %) | dust_season | +16.7k (-6.1k to +39.5k), 6/8 | +16.9k (-5.9k to +39.8k), 6/8 |
| poor_wash: a wash leaves 30-50 % of the fouling (base 8-25 %) | daily_cycle | +46.6k (+25.2k to +68.0k), 7/8 | +5.6k (-3.9k to +15.1k), 5/8 |
| cheap_power: power at 40 USD/MWh (base 50) | constant | +32.9k (+22.3k to +43.5k), 8/8 | +19.1k (+9.5k to +28.6k), 8/8 |
| cheap_power: power at 40 USD/MWh (base 50) | dust_season | +31.5k (+20.2k to +42.8k), 8/8 | +18.2k (+6.6k to +29.8k), 7/8 |
| cheap_power: power at 40 USD/MWh (base 50) | daily_cycle | +51.5k (+39.3k to +63.7k), 8/8 | +6.8k (+2.2k to +11.3k), 6/8 |
| dear_power: power at 80 USD/MWh (base 50) | constant | +27.0k (+16.2k to +37.8k), 8/8 | +105.1k (+55.8k to +154.4k), 8/8 |
| dear_power: power at 80 USD/MWh (base 50) | dust_season | +16.1k (+1.9k to +30.3k), 6/8 | +96.0k (+31.2k to +160.7k), 7/8 |
| dear_power: power at 80 USD/MWh (base 50) | daily_cycle | +23.8k (+0.4k to +47.2k), 6/8 | +5.5k (-2.2k to +13.2k), 7/8 |
| export_gas: gas at 8 USD/GJ and power at 110 USD/MWh (base 2.85 and 50) | constant | +23.8k (+11.9k to +35.7k), 7/8 | +142.4k (+85.9k to +198.8k), 8/8 |
| export_gas: gas at 8 USD/GJ and power at 110 USD/MWh (base 2.85 and 50) | dust_season | +29.2k (+9.2k to +49.1k), 7/8 | +149.3k (+77.7k to +220.8k), 8/8 |
| export_gas: gas at 8 USD/GJ and power at 110 USD/MWh (base 2.85 and 50) | daily_cycle | -16.6k (-26.9k to -6.2k), 2/8 | +19.1k (+1.7k to +36.5k), 7/8 |
| dear_wash: a wash costs 30k USD (base 15k) | constant | +108.2k (+82.8k to +133.6k), 8/8 | +27.3k (+16.7k to +37.9k), 8/8 |
| dear_wash: a wash costs 30k USD (base 15k) | dust_season | +94.9k (+64.0k to +125.8k), 8/8 | +15.0k (-5.9k to +35.8k), 5/8 |
| dear_wash: a wash costs 30k USD (base 15k) | daily_cycle | +171.6k (+147.2k to +196.1k), 8/8 | +43.6k (+29.9k to +57.2k), 8/8 |
