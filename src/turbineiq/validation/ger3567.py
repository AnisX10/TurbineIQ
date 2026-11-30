"""Gate 2 reference: GE's published ambient-temperature effect curve.

Source: F. J. Brooks, "GE Gas Turbine Performance Characteristics",
GE Power Systems GER-3567H (10/00), Figure 9, "Effect of ambient
temperature", for a single-shaft MS7001 heavy-duty unit. The curves are
plotted against *compressor inlet* temperature, as straight lines from
0 F (-17.8 C) to 120 F (48.9 C), in percent of the 15 C (59 F) design value.

The end-point values below were read by eye from the figure and are
uncertain by about +/-1 percentage point. GE notes that each turbine model
has its own curve, so this is a class-level reference for a single-shaft
heavy-duty machine, not 6B.03 data.
"""

from __future__ import annotations

from dataclasses import dataclass

COLD_C = -17.8
HOT_C = 48.9
SOURCE = "GE GER-3567H (10/00), Figure 9, MS7001 single-shaft; read from the plot (+/-1 pt)"


@dataclass(frozen=True)
class AmbientCurve:
    """Straight line in percent of design between the cold and hot end points."""

    cold_pct: float
    hot_pct: float

    def at(self, compressor_inlet_c: float) -> float:
        fraction = (compressor_inlet_c - COLD_C) / (HOT_C - COLD_C)
        return self.cold_pct + (self.hot_pct - self.cold_pct) * fraction


OUTPUT = AmbientCurve(cold_pct=119.5, hot_pct=78.5)
EXHAUST_FLOW = AmbientCurve(cold_pct=113.5, hot_pct=87.0)
HEAT_RATE = AmbientCurve(cold_pct=96.3, hot_pct=105.8)

# Gate 2 tolerances, in percentage points of design, over -10 C to 45 C.
TOLERANCE_PTS = {"output": 3.5, "exhaust_flow": 3.5, "heat_rate": 3.0}


def compare(offdesign, temperatures_c=(-10.0, 0.0, 30.0, 45.0)) -> list[dict[str, float]]:
    """Model base-load ratios vs the GE curve, in percent of the 15 C value."""

    reference = offdesign.base_load(15.0).point
    rows = []
    for ambient in temperatures_c:
        point = offdesign.base_load(float(ambient)).point
        rows.append(
            {
                "ambient_c": float(ambient),
                "output_model": point.net_output_mw / reference.net_output_mw * 100,
                "output_ge": OUTPUT.at(ambient),
                "exhaust_flow_model": point.exhaust_mass_flow_kg_s
                / reference.exhaust_mass_flow_kg_s
                * 100,
                "exhaust_flow_ge": EXHAUST_FLOW.at(ambient),
                "heat_rate_model": point.heat_rate_kj_per_kwh
                / reference.heat_rate_kj_per_kwh
                * 100,
                "heat_rate_ge": HEAT_RATE.at(ambient),
            }
        )
    return rows
