"""Maintenance advisor: when to wash the compressor and change the inlet filter.

The advisor turns the twin's estimated health into money and decides with a
standard rule from maintenance economics (the "marginal" or average-cost
rule). Let L(t) be the margin lost per hour to recoverable degradation, t the
time since the last action, and C the full cost of the action (direct cost
plus margin lost while the unit is down). Acting now minimises the long-run
average cost rate when

    L(t) * t - integral_0^t L dt  >=  C

For a loss that grows linearly this is the familiar "act when the area of
the loss triangle equals the action cost".

Losses are priced at the current operating point. At base load, fouling
costs output (and some fuel). At part load the output is held by the
control system, so fouling costs fuel: the heat rate rises. The part-load
case is recognised from the inlet guide vanes, which close first when the
load is reduced.

Independently of cost, the advisor recommends a filter change once the
measured filter pressure drop reaches a limit set below the unit's
protection trip.

All prices and costs are placeholders until the site supplies real ones;
every recommendation says which numbers it used.

The advisor only *recommends*. A person approves a recommendation, and only
then is a command sent, to the plant simulator only.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime

import numpy as np

from turbineiq.engineering.offdesign import Ge6b03OffDesign, HealthState
from turbineiq.plant.degradation import DegradationRates

from .estimator import UPDATED, HealthEstimate

WASH = "offline_wash"
FILTER = "filter_change"


@dataclass(frozen=True)
class Economics:
    """Placeholder economics. Replace with site values; all in USD."""

    power_price_per_mwh: float = 50.0
    fuel_price_per_gj: float = 2.85  # about 3 USD/MMBtu
    fuel_lhv_mj_per_kg: float = 50.0  # methane, consistent with the model
    wash_direct_cost: float = 15_000.0
    wash_downtime_h: float = 8.0
    filter_direct_cost: float = 40_000.0
    filter_downtime_h: float = 4.0
    placeholder: bool = True

    @property
    def fuel_price_per_kg(self) -> float:
        return self.fuel_price_per_gj * self.fuel_lhv_mj_per_kg / 1000.0

    def margin_per_h(self, net_mw: float, fuel_kg_s: float) -> float:
        return net_mw * self.power_price_per_mwh - fuel_kg_s * 3600 * self.fuel_price_per_kg


@dataclass(frozen=True)
class AdvisorConfig:
    # Hours of estimates averaged for the current loss rate (noise control).
    loss_smoothing_h: float = 24.0
    # Initial guess of the fraction of loss since the last wash that a wash
    # recovers; updated from observed recoveries.
    wash_effectiveness: float = 0.9
    effectiveness_learning_rate: float = 0.5
    # Hours after a wash before the post-wash health level is recorded.
    post_wash_settle_h: float = 12.0
    # Ambient bin width for cached loss sensitivities.
    ambient_bin_k: float = 5.0
    clean_filter_dp_mbar: float = 5.0
    # IGV closure above which the unit is taken to be at part load.
    part_load_igv_deg: float = 0.5
    # Load bin width for cached part-load sensitivities.
    load_bin_mw: float = 2.0
    # Recommend a filter change at this measured pressure drop whatever the
    # cost rule says (site setting, below the high-dP protection trip).
    filter_dp_limit_mbar: float = 30.0
    # Hours of filter pressure-drop readings averaged before the limit check.
    # 0 compares single readings (the original behaviour). With a narrow real
    # band (UCI 551: 4.0 to 5.6 mbar) and 0.3 mbar sensor noise, single
    # readings cross the limit halfway through the filter's life; site
    # profiles fitted from real data use a week (168 h).
    filter_dp_smoothing_h: float = 0.0
    # Price losses at the measured compressor inlet temperature (CTIM) rather
    # than ambient. Set it for a unit with inlet cooling, where the two differ
    # by up to the cooler's temperature drop (see twin/site.py).
    price_at_compressor_inlet: bool = False
    # A unit that has run at part load within this many hours is taken to
    # cycle; a wash that falls due at base load then waits (at most this
    # long) for the next part-load period, when 8 h offline forgo less
    # margin, if the downtime saved outweighs half a day of fouling loss.
    # 0 turns this off. Base-load units never wait.
    wash_low_load_window_h: float = 24.0
    # Price the compressor fouling a filter change brings (Phase 11b, step 1; see
    # docs/physics/FILTER_PENETRATION.md). A fresh filter lets more dust through, so the
    # compressor fouls faster until the next wash. The advisor's assumed filter: its
    # pressure-drop curve and efficiencies. None, or efficiencies at 0, = off (as before).
    filter_penetration: DegradationRates | None = None


@dataclass(frozen=True)
class Sensitivity:
    """Margin change per unit health change, at one ambient and load."""

    margin_per_h: float  # clean-machine margin, USD/h
    d_margin_d_health: np.ndarray  # USD/h per unit delta (flow, eta_c, eta_t)
    d_margin_d_filter: float  # USD/h per mbar
    load_mw: float | None = None  # None = base load


class LossModel:
    """Linearised losses from the twin's own model, at base or part load."""

    def __init__(
        self,
        model: Ge6b03OffDesign,
        economics: Economics,
        bin_k: float = 5.0,
        load_bin_mw: float = 2.0,
    ):
        self.model = model
        self.economics = economics
        self.bin_k = bin_k
        self.load_bin_mw = load_bin_mw
        self._cache: dict[tuple[int, int, int | None], Sensitivity] = {}

    def sensitivity(
        self, ambient_c: float, ambient_bar: float, load_mw: float | None = None
    ) -> Sensitivity:
        load_key = None if load_mw is None else round(load_mw / self.load_bin_mw)
        key = (round(ambient_c / self.bin_k), round(ambient_bar * 100), load_key)
        if key not in self._cache:
            load = None if load_key is None else load_key * self.load_bin_mw
            self._cache[key] = self._compute(key[0] * self.bin_k, key[1] / 100, load)
        return self._cache[key]

    def _margin(
        self, health: HealthState, ambient_c: float, ambient_bar: float, load_mw: float | None
    ) -> float:
        self.model.apply_health(health)
        if load_mw is None:
            p = self.model.base_load(ambient_c, ambient_bar).point
        else:
            # The control system holds the demand while it can; a degraded
            # unit that cannot meet it runs at base load (output lost).
            p = self.model.dispatch(load_mw, ambient_c, ambient_bar).point
        return self.economics.margin_per_h(p.net_output_mw, p.fuel_mass_flow_kg_s)

    def _compute(self, ambient_c: float, ambient_bar: float, load_mw: float | None) -> Sensitivity:
        step = 0.01
        base = self._margin(HealthState(), ambient_c, ambient_bar, load_mw)
        grads = []
        for name in (
            "compressor_flow_delta",
            "compressor_efficiency_delta",
            "turbine_efficiency_delta",
        ):
            perturbed = self._margin(HealthState(**{name: -step}), ambient_c, ambient_bar, load_mw)
            grads.append((base - perturbed) / step)  # margin lost per unit of loss
        dirty = self._margin(
            HealthState(inlet_pressure_loss_mbar=10.0), ambient_c, ambient_bar, load_mw
        )
        self.model.apply_health(HealthState())
        return Sensitivity(base, np.array(grads), (base - dirty) / 10.0, load_mw)

    def downtime_cost(
        self, hours: float, ambient_c: float, ambient_bar: float, load_mw: float | None = None
    ) -> float:
        return max(self.sensitivity(ambient_c, ambient_bar, load_mw).margin_per_h, 0.0) * hours


@dataclass
class _Track:
    """Loss bookkeeping since the last action of one kind."""

    since: datetime | None = None
    integral: float = 0.0  # USD lost since `since`
    last_time: datetime | None = None
    recent: deque = field(default_factory=lambda: deque())
    # When the advisor starts on a unit already in service: the last action's
    # time, with the loss taken to have grown linearly from zero since then.
    assumed_since: datetime | None = None

    def add(self, time: datetime, loss_rate: float, smoothing_h: float) -> float:
        if self.since is None:
            self.since = time
            if self.assumed_since is not None and self.assumed_since < time:
                self.since = self.assumed_since
                self.integral = loss_rate * (time - self.since).total_seconds() / 3600 / 2
        if self.last_time is not None:
            self.integral += loss_rate * (time - self.last_time).total_seconds() / 3600
        self.last_time = time
        self.recent.append((time, loss_rate))
        while (time - self.recent[0][0]).total_seconds() / 3600 > smoothing_h:
            self.recent.popleft()
        return float(np.mean([rate for _, rate in self.recent]))

    def hours(self, time: datetime) -> float:
        return 0.0 if self.since is None else (time - self.since).total_seconds() / 3600

    def reset(self, time: datetime) -> None:
        self.since, self.integral, self.last_time = time, 0.0, None
        self.recent.clear()


@dataclass(frozen=True)
class Recommendation:
    time: datetime
    kind: str
    command: dict
    justification: str
    figures: dict

    def payload(self) -> dict:
        return {"command": self.command, "figures": self.figures}


@dataclass(frozen=True)
class WashOutcome:
    time: datetime
    predicted_recovery_usd_per_h: float
    observed_recovery_usd_per_h: float
    effectiveness: float


class MaintenanceAdvisor:
    def __init__(
        self,
        loss_model: LossModel,
        config: AdvisorConfig | None = None,
    ) -> None:
        self.loss_model = loss_model
        self.economics = loss_model.economics
        self.config = config or AdvisorConfig()
        self.effectiveness = self.config.wash_effectiveness
        self.reference = np.zeros(2)  # compressor (flow, eta) after the last wash
        self.clean_filter_dp = self.config.clean_filter_dp_mbar
        self._wash = _Track()
        self._filter = _Track()
        self._pending: set[str] = set()
        self._wash_done_at: datetime | None = None
        self._pre_wash_rate: float | None = None
        self._pre_wash_health: np.ndarray | None = None
        self._last_health = np.zeros(2)
        self._filter_done_at: datetime | None = None
        self._filter_dp_readings: deque = deque()
        self._last_part_load: tuple[datetime, float] | None = None
        self._wash_waiting_since: datetime | None = None
        self.outcomes: list[WashOutcome] = []
        self.last_figures: dict = {}

    # -- events ------------------------------------------------------------

    def on_maintenance(self, kind: str, time: datetime) -> None:
        """An approved command was accepted by the plant."""

        self._pending.discard(kind)
        if kind == WASH:
            self._wash_waiting_since = None
            self._pre_wash_rate = self.last_figures.get("wash_loss_rate_usd_h")
            self._pre_wash_health = self._last_health.copy()
            self._wash_done_at = time
            self._wash.reset(time)
        elif kind == FILTER:
            self._filter_done_at = time
            self._filter.reset(time)
            self._filter_dp_readings.clear()

    def assume_history(self, kind: str, since: datetime) -> None:
        """The unit was last washed (or its filter changed) at ``since``, before the advisor started.

        Without this, an advisor started on a fouled unit counts the losses from its first
        estimate only, and the average-cost rule waits as if the unit had just been washed.
        """

        if kind not in (WASH, FILTER):
            raise ValueError(f"unknown maintenance kind {kind!r}")
        track = self._wash if kind == WASH else self._filter
        track.assumed_since = since

    def load_history(self, entries) -> None:
        """Start from a maintenance log (``plant.field_service.LogEntry`` items, oldest first).

        The last wash and filter change set where the loss bookkeeping starts (as
        ``assume_history``), and the wash effectiveness the advisor saw after earlier washes
        is learned again in order, so a restarted advisor does not fall back to its first guess.
        """

        for kind in (WASH, FILTER):
            done = [entry.started_at for entry in entries if entry.kind == kind]
            if done:
                self.assume_history(kind, max(done))
        rate = self.config.effectiveness_learning_rate
        for entry in entries:
            if entry.kind == WASH and entry.effectiveness is not None:
                self.effectiveness = (1 - rate) * self.effectiveness + rate * entry.effectiveness

    def wash_state(self, time: datetime) -> tuple[float, float, float]:
        """For a wash planner: the smoothed loss rate (USD/h), hours since the last wash, and
        the loss since then (USD), as of the last update."""

        return (
            float(self.last_figures.get("wash_loss_rate_usd_h", 0.0)),
            self._wash.hours(time),
            self._wash.integral,
        )

    def on_decision(self, kind: str, approved: bool) -> None:
        if not approved:
            self._pending.discard(kind)

    # -- main entry ----------------------------------------------------------

    def update(self, estimate: HealthEstimate, tags: dict[str, float]) -> list[Recommendation]:
        if estimate.status != UPDATED:
            return []
        time = estimate.time
        load = self._part_load_mw(tags)
        inlet_c = tags["CTIM"] if self.config.price_at_compressor_inlet else tags["AMB_T"]
        sens = self.loss_model.sensitivity(inlet_c, tags["AMB_P"], load)
        health = np.array(
            [
                estimate.mean["compressor_flow_delta"],
                estimate.mean["compressor_efficiency_delta"],
                estimate.mean["turbine_efficiency_delta"],
            ]
        )
        self._settle_after_wash(time, health, sens)
        self._last_health = health[:2].copy()
        self._settle_after_filter(time, tags["FILTER_DP"])

        fouling = np.minimum(health[:2] - self.reference, 0.0)
        wash_rate = max(float(-fouling @ sens.d_margin_d_health[:2]), 0.0) * self.effectiveness
        filter_rate = max((tags["FILTER_DP"] - self.clean_filter_dp) * sens.d_margin_d_filter, 0.0)
        wash_smooth = self._wash.add(time, wash_rate, self.config.loss_smoothing_h)
        filter_smooth = self._filter.add(time, filter_rate, self.config.loss_smoothing_h)

        e = self.economics
        wash_cost = e.wash_direct_cost + self.loss_model.downtime_cost(
            e.wash_downtime_h, inlet_c, tags["AMB_P"], load
        )
        filter_cost = e.filter_direct_cost + self.loss_model.downtime_cost(
            e.filter_downtime_h, inlet_c, tags["AMB_P"], load
        )
        compressor_cost = self._filter_compressor_cost(
            time, tags["FILTER_DP"], wash_smooth, wash_cost
        )
        filter_cost += compressor_cost
        wash_score = wash_smooth * self._wash.hours(time) - self._wash.integral
        filter_score = filter_smooth * self._filter.hours(time) - self._filter.integral
        self.last_figures = {
            "wash_loss_rate_usd_h": round(wash_smooth, 2),
            "wash_loss_since_last_usd": round(self._wash.integral, 0),
            "wash_score_usd": round(wash_score, 0),
            "wash_cost_usd": round(wash_cost, 0),
            "filter_loss_rate_usd_h": round(filter_smooth, 2),
            "filter_loss_since_last_usd": round(self._filter.integral, 0),
            "filter_score_usd": round(filter_score, 0),
            "filter_cost_usd": round(filter_cost, 0),
            "filter_dp_mbar": round(tags["FILTER_DP"], 1),
            "operating_point": "base load" if load is None else f"part load {load:.0f} MW",
            "wash_effectiveness": round(self.effectiveness, 3),
            "economics": asdict(e),
        }
        if self._prices_filter_penetration:
            self.last_figures["filter_compressor_cost_usd"] = round(compressor_cost, 0)

        if load is not None:
            self._last_part_load = (time, load)
        out = []
        # A wash held for low load is released when part load comes, even if
        # the lower part-load loss rate has dipped the score below the cost.
        released = self._wash_waiting_since is not None and load is not None
        due = (wash_score >= wash_cost and wash_smooth > 0) or released
        if WASH not in self._pending and due:
            if self._wait_for_low_load(time, load, inlet_c, tags["AMB_P"], wash_smooth):
                self.last_figures["wash_waiting_for_low_load"] = True
            else:
                timed = self._wash_waiting_since is not None
                self._wash_waiting_since = None
                rec = self._recommend(time, WASH, wash_smooth, wash_score, wash_cost)
                if timed:
                    rec = replace(
                        rec,
                        justification=rec.justification
                        + " It was held for this part-load period, when the downtime forgoes less margin.",
                    )
                out.append(rec)
        at_limit = self._filter_dp_for_limit(time, tags["FILTER_DP"]) >= (
            self.config.filter_dp_limit_mbar
        )
        if FILTER not in self._pending and (
            at_limit or (filter_score >= filter_cost and filter_smooth > 0)
        ):
            out.append(
                self._recommend(
                    time, FILTER, filter_smooth, filter_score, filter_cost, limit=at_limit
                )
            )
        return out

    def _wait_for_low_load(
        self, time: datetime, load: float | None, ambient_c: float, ambient_bar: float, loss_rate: float
    ) -> bool:
        """Hold a due wash at base load until the cycling unit next runs at part load."""

        window = self.config.wash_low_load_window_h
        if window <= 0 or load is not None or self._last_part_load is None:
            return False
        seen_at, part_mw = self._last_part_load
        if (time - seen_at).total_seconds() / 3600 > window:
            return False  # not cycling any more
        if self._wash_waiting_since is None:
            self._wash_waiting_since = time
        elif (time - self._wash_waiting_since).total_seconds() / 3600 >= window:
            return False  # waited long enough
        hours = self.economics.wash_downtime_h
        saved = self.loss_model.downtime_cost(hours, ambient_c, ambient_bar) - self.loss_model.downtime_cost(
            hours, ambient_c, ambient_bar, part_mw
        )
        if saved <= loss_rate * 12.0:
            self._wash_waiting_since = None
            return False
        return True

    @property
    def _prices_filter_penetration(self) -> bool:
        rates = self.config.filter_penetration
        return rates is not None and rates.filter_coupling

    def _filter_compressor_cost(
        self, time: datetime, filter_dp: float, wash_rate: float, wash_cost: float
    ) -> float:
        """Extra compressor fouling, in USD, that changing the filter now brings before the next wash.

        First-order estimate. The fouling loss is taken to grow linearly since the last wash,
        at g = rate / hours (USD/h per hour), behind the current filter's penetration p_now.
        The average-cost rule for a linear loss puts the wash cycle at T = sqrt(2 C / g), so
        the next wash is about R = T - t away. A fresh filter lets p(u) / p_now times the
        dust through u hours after the change (u in clean-equivalent hours, from clean), so
        the loss rate rises by g * E(s), E(s) = integral_0^s (p(u) / p_now - 1) du, and the
        cost is the integral of that up to R. Fouling after the wash is not counted: the wash
        removes it, which is why a change just before a wash costs the compressor little.
        """

        rates = self.config.filter_penetration
        if not self._prices_filter_penetration or wash_rate <= 0:
            return 0.0
        since = self._wash.hours(time)
        if since <= 0:
            return 0.0
        growth = wash_rate / since
        cycle_h = float(np.sqrt(2.0 * wash_cost / growth))
        remaining_h = min(max(cycle_h - since, 0.0), 8760.0)
        if remaining_h <= 0:
            return 0.0
        # The measured drop, moved onto the assumed curve's clean value.
        loading = rates.filter_loading(
            filter_dp - self.clean_filter_dp + rates.filter_clean_dp_mbar
        )
        p_now = rates.penetration_factor(loading)
        step = min(24.0, remaining_h)
        extra_dust_h = 0.0  # E(s)
        cost = 0.0
        u = 0.0
        while u < remaining_h:
            du = min(step, remaining_h - u)
            excess = rates.penetration_factor(u + du / 2) / p_now - 1.0
            cost += growth * (extra_dust_h + excess * du / 2) * du
            extra_dust_h += excess * du
            u += du
        return max(cost, 0.0)

    def _filter_dp_for_limit(self, time: datetime, filter_dp: float) -> float:
        """The reading compared with the limit: averaged over the smoothing window."""

        window = self.config.filter_dp_smoothing_h
        if window <= 0:
            return filter_dp
        readings = self._filter_dp_readings
        readings.append((time, filter_dp))
        while (time - readings[0][0]).total_seconds() / 3600 > window:
            readings.popleft()
        return float(np.mean([value for _, value in readings]))

    def _part_load_mw(self, tags: dict[str, float]) -> float | None:
        """The load when the unit runs below base load (IGVs closing), else None."""

        igv, mw = tags.get("IGV"), tags.get("DWATT")
        if igv is None or mw is None or igv <= self.config.part_load_igv_deg:
            return None
        return mw

    # -- internals -------------------------------------------------------------

    def _recommend(
        self,
        time: datetime,
        kind: str,
        rate: float,
        score: float,
        cost: float,
        limit: bool = False,
    ) -> Recommendation:
        self._pending.add(kind)
        e = self.economics
        if kind == WASH:
            what = "an offline compressor wash"
            cause = "recoverable compressor fouling"
            downtime = e.wash_downtime_h
            track = self._wash
        else:
            what = "an inlet filter change"
            cause = "inlet filter pressure loss"
            downtime = e.filter_downtime_h
            track = self._filter
        days = track.hours(time) / 24
        note = " Prices and costs are placeholders, not site data." if e.placeholder else ""
        point = self.last_figures.get("operating_point", "base load")
        justification = (
            f"The twin estimates {cause} now costs {rate:.0f} USD/h "
            f"({rate * 24:,.0f} USD/day) at {point}. Over the {days:.0f} days since the "
            f"last action the losses total {track.integral:,.0f} USD. {what.capitalize()} "
            f"costs about {cost:,.0f} USD including {downtime:g} h of lost margin. "
        )
        compressor = self.last_figures.get("filter_compressor_cost_usd", 0)
        if kind == FILTER and compressor > 0:
            justification += (
                f"That includes about {compressor:,.0f} USD of extra compressor fouling before the "
                "next wash, because a fresh filter lets more dust through; changing the filter "
                "together with the next wash would avoid most of it. "
            )
        if limit:
            justification += (
                f"The filter pressure drop ({self.last_figures.get('filter_dp_mbar')} mbar) "
                f"has reached the {self.config.filter_dp_limit_mbar:g} mbar limit set below "
                "the high-dP protection trip, so a change is due whatever the cost rule says."
            )
        else:
            justification += (
                f"Acting now lowers the long-run average cost (decision score {score:,.0f} "
                "USD >= action cost)."
            )
        justification += note
        return Recommendation(
            time=time,
            kind=kind,
            command={"command": kind},
            justification=justification,
            figures=dict(self.last_figures),
        )

    def _settle_after_wash(self, time: datetime, health: np.ndarray, sens: Sensitivity) -> None:
        """Once the wash has settled, check its recovery and move the reference."""

        if self._wash_done_at is None:
            return
        if (time - self._wash_done_at).total_seconds() / 3600 < self.config.post_wash_settle_h:
            return
        gradient = sens.d_margin_d_health[:2]
        before = self._pre_wash_health
        if before is not None:
            potential = float(-np.minimum(before - self.reference, 0.0) @ gradient)
            recovered = float((health[:2] - before) @ gradient)
            if potential > 0:
                observed = float(np.clip(recovered / potential, 0.0, 1.0))
                rate = self.config.effectiveness_learning_rate
                self.effectiveness = (1 - rate) * self.effectiveness + rate * observed
                self.outcomes.append(
                    WashOutcome(
                        time=time,
                        predicted_recovery_usd_per_h=float(self._pre_wash_rate or 0.0),
                        observed_recovery_usd_per_h=recovered,
                        effectiveness=observed,
                    )
                )
        # Whatever the wash did not recover is now treated as permanent.
        self.reference = health[:2].copy()
        self._wash_done_at = None
        self._pre_wash_rate = None
        self._pre_wash_health = None

    def _settle_after_filter(self, time: datetime, filter_dp: float) -> None:
        if self._filter_done_at is None:
            return
        if (time - self._filter_done_at).total_seconds() / 3600 >= 1.0:
            self.clean_filter_dp = filter_dp
            self._filter_done_at = None
