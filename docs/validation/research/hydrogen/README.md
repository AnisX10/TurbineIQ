# Hydrogen blend in the turbine model

A calculation with [hydrogen_blend.py](hydrogen_blend.py), not a test and not validated. Output:
[hydrogen_blend.txt](hydrogen_blend.txt). Methane with 0 to 30 % hydrogen by volume at base load, clean and with an
example of fouling (−3.5 % air flow, −2.5 % compressor efficiency).

* Output and efficiency hardly change. At 15 °C, 30 % by volume lowers CO2 per MWh by 12 %. A
  [2023 study](https://cdn.catf.us/wp-content/uploads/2023/07/13144950/emissions-performance-implications-hydrogen-fuel-heavy-duty-gas-turbines.pdf)
  gives about 9 to 12 %.
* Cleaning the example compressor lowers CO2 per MWh by 2.6 %. The same cut on the fouled unit takes about 8 % hydrogen
  by volume.
* 30 % needs 463 kg of hydrogen an hour, about 24 MW of electricity at 51.2 kWh/kg
  ([IRENA, 2020](https://fgvenergia.fgv.br/sites/fgvenergia.fgv.br/files/irena_green_hydrogen_cost_2020.pdf)).

The compressor, turbine and firing temperature are those of the methane calibration. Flame stability, flashback, NOx,
blade cooling and the fuel system are left out. GE gives about
[33 % by volume](https://www.gevernova.com/content/dam/gepower-new/global/en_US/downloads/gas-new-site/future-of-energy/hydrogen-for-power-gen-gea34805.pdf)
as the limit of the DLN1 combustor used on the 6B.
