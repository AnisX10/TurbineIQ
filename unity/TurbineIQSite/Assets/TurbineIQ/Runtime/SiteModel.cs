using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>Unknown: this stream has no reading for it, or its readings are no longer live.</summary>
    public enum Tone { Nominal, Watch, Alert, Unknown }

    public readonly struct SiteValue
    {
        public readonly string Label;
        public readonly string Value;
        public SiteValue(string label, string value) { Label = label; Value = value; }
    }

    public sealed class SiteAssetView
    {
        public string Id;
        public string Label;
        public string Role;
        public Tone Tone;
        public string Status;
        public readonly List<SiteValue> Values = new List<SiteValue>();
    }

    /// <summary>
    /// Same rules as the web Live twin page (frontend/src/features/site/siteLayout.ts): which live values
    /// and which display-band colour each worksite asset shows. Display bands only; the advisor decides on cost.
    /// </summary>
    public static class SiteModel
    {
        public const double WatchDelta = -0.01;
        public const double AlertDelta = -0.03;
        public const double FilterWatchMbar = 12;
        public const double FilterAlertMbar = 20;

        /// <summary>Asset ids, in list order. They are the object names in worksite.glb.</summary>
        public static readonly string[] Order =
        {
            "filter_house", "gas_turbine", "generator", "exhaust_stack", "gen_breaker",
            "transformer", "switchyard", "fuel_gas_skid", "lube_oil_coolers", "pipe_rack", "control_room", "met_mast",
        };

        /// <summary>
        /// Sections of the machine inside the gas turbine package (gas_turbine_internals.glb). They can be inspected
        /// once the enclosure is opened, by walking up to it or selecting it. Not in the asset list.
        /// </summary>
        public static readonly string[] Sections = { "gt_inlet", "gt_compressor", "gt_combustor", "gt_turbine" };

        public const string Package = "gas_turbine";
        public const string FilterHouse = "filter_house";
        public const string ControlRoom = "control_room";
        public const string Switchyard = "switchyard";
        public const string GeneratorBreaker = "gen_breaker";

        // Display bands for the grid readings. The frequency band is the governor deadband in plant/grid.py; both
        // match the event detection in the API (api/grid.py).
        public const double NominalHz = 50.0, GridBandHz = 0.05;
        public const double NominalHvKv = 132.0, VoltageBandPu = 0.02;

        public static bool IsSection(string id) => id != null && id.StartsWith("gt_");

        /// <summary>The advisor command that acts on an asset, if any: a wash cleans the compressor, a filter change the inlet.</summary>
        public static string CommandFor(string id) =>
            id == "gt_compressor" ? "offline_wash" : id == "gt_inlet" || id == "filter_house" ? "filter_change" : null;

        public static readonly Dictionary<string, string> HealthLabels = new Dictionary<string, string>
        {
            { "compressor_efficiency_delta", "Compressor efficiency" },
            { "compressor_flow_delta", "Compressor flow" },
            { "turbine_efficiency_delta", "Turbine efficiency" },
        };

        public static readonly (string tag, string label, string unit, int digits)[] Kpis =
        {
            ("DWATT", "Generator output", "MW", 2),
            ("TTXM", "Exhaust temperature", "°C", 1),
            ("CPD", "Compressor discharge", "bar a", 2),
            ("FILTER_DP", "Inlet filter ΔP", "mbar", 1),
        };

        public static Tone HealthTone(double delta) => delta <= AlertDelta ? Tone.Alert : delta <= WatchDelta ? Tone.Watch : Tone.Nominal;

        public static Tone FilterTone(double? dp) =>
            dp == null ? Tone.Nominal : dp >= FilterAlertMbar ? Tone.Alert : dp >= FilterWatchMbar ? Tone.Watch : Tone.Nominal;

        public static string ToneLabel(Tone tone) => tone == Tone.Alert ? "Strongly degraded" : tone == Tone.Watch ? "Degrading" : "Within display band";

        public static string ToneClass(Tone tone) => tone == Tone.Alert ? "tone-alert" : tone == Tone.Watch ? "tone-watch" : tone == Tone.Unknown ? "tone-unknown" : "tone-ok";

        public static Color ToneColor(Tone tone) =>
            tone == Tone.Alert ? new Color(0.94f, 0.33f, 0.31f) : tone == Tone.Watch ? new Color(0.96f, 0.69f, 0.20f)
            : tone == Tone.Unknown ? new Color(0.50f, 0.55f, 0.61f) : new Color(0.16f, 0.78f, 0.55f);

        public static string Percent(double value, int digits = 2)
        {
            string shown = Math.Abs(value * 100).ToString("F" + digits, CultureInfo.InvariantCulture);
            if (double.Parse(shown, CultureInfo.InvariantCulture) == 0) return shown + " %";
            return (value > 0 ? "+" : "−") + shown + " %";
        }

        public static string Number(double value, int digits) => value.ToString("F" + digits, CultureInfo.InvariantCulture);

        static Tone Worst(params Tone[] tones)
        {
            var worst = Tone.Nominal;
            foreach (var tone in tones) if (tone > worst) worst = tone;
            return worst;
        }

        static void AddTag(SiteAssetView view, Telemetry latest, string key, int digits, string unit)
        {
            var value = latest?.Tag(key);
            if (value != null) view.Values.Add(new SiteValue(key, $"{Number(value.Value, digits)} {unit}"));
        }

        /// <summary>A synthetic reading (plant.auxiliary): derived from the operating point, labelled as such.</summary>
        static void AddSynthetic(SiteAssetView view, Telemetry latest, string key, string label, int digits, string unit)
        {
            var value = latest?.Tag(key);
            if (value != null) view.Values.Add(new SiteValue($"{label} (synthetic)", $"{Number(value.Value, digits)} {unit}".TrimEnd()));
        }

        /// <summary>A breaker's position from its tag (GEN_BKR, LINE_BKR): true closed, false open, null when not reported.</summary>
        public static bool? BreakerClosed(Telemetry latest, string tag)
        {
            var value = latest?.Tag(tag);
            return value == null ? (bool?)null : value.Value >= 0.5;
        }

        public static string BreakerText(bool? closed) => closed == null ? "not reported" : closed.Value ? "Closed" : "Open";

        /// <summary>
        /// What the grid is doing in one sample, from its measured tags: a line outage, a frequency excursion or a voltage
        /// sag, or null. An open line outranks the rest (its bus readings mean nothing).
        /// </summary>
        public static string GridCondition(Telemetry t)
        {
            if (BreakerClosed(t, "LINE_BKR") == false) return "line_trip";
            var hz = t?.Tag("GRID_FREQ");
            if (hz != null && Math.Abs(hz.Value - NominalHz) > GridBandHz) return hz < NominalHz ? "frequency_dip" : "high_frequency";
            var kv = t?.Tag("HV_BUS_KV");
            return kv != null && kv < NominalHvKv * (1 - VoltageBandPu) ? "voltage_sag" : null;
        }

        public static string GridTitle(string kind)
        {
            switch (kind)
            {
                case "line_trip": return "Line out"; // a trip and a planned outage look the same from here
                case "frequency_dip": return "Low grid frequency";
                case "high_frequency": return "High grid frequency";
                case "voltage_sag": return "Voltage sag";
                default: return Pretty(kind);
            }
        }

        /// <summary>One line on what a grid event means for the unit now, from the latest readings.</summary>
        public static string GridDetail(string kind, Telemetry latest)
        {
            switch (kind)
            {
                case "line_trip":
                    return BreakerClosed(latest, "LINE_BKR") == false
                        ? "The line breaker is open. The generator breaker opened with it, so the unit is off line until the line is back and it has restarted."
                        : "The line breaker is closed again.";
                case "frequency_dip":
                case "high_frequency":
                    var hz = latest?.Tag("GRID_FREQ");
                    return (hz != null ? $"{Number(hz.Value, 2)} Hz. " : "") + (kind == "high_frequency"
                        ? "The governor lowers output." : "The governor asks for more output. At base load there is none to give.");
                case "voltage_sag":
                    var kv = latest?.Tag("HV_BUS_KV");
                    return (kv != null ? $"HV bus at {Number(kv.Value, 1)} kV. " : "") + "The voltage regulator raises reactive power.";
                default: return "";
            }
        }

        public static bool IsRunning(Telemetry latest) => latest != null && latest.Status == "running";

        public static string Pretty(string text) => string.IsNullOrEmpty(text) ? "" : text.Replace('_', ' ');

        /// <summary>Each worksite asset with the live values and display-band tone the twin has for it.</summary>
        public static Dictionary<string, SiteAssetView> Evaluate(TwinState state, bool streamOpen)
        {
            var latest = state.Latest;
            var health = state.LatestHealth;
            var compressorTone = HealthTone(Math.Min(health?.MeanOf("compressor_flow_delta") ?? 0, health?.MeanOf("compressor_efficiency_delta") ?? 0));
            var turbineTone = HealthTone(health?.MeanOf("turbine_efficiency_delta") ?? 0);
            var inletTone = FilterTone(latest?.Tag("FILTER_DP"));
            bool running = IsRunning(latest);
            string unitState = latest == null ? "No sample yet" : running ? "Running" : $"Not running ({Pretty(latest.Status)})";
            bool alarm = health?.Alarm != null;

            var views = new Dictionary<string, SiteAssetView>();
            SiteAssetView Make(string id, string label, string role, Tone tone, string status)
            {
                var view = new SiteAssetView { Id = id, Label = label, Role = role, Tone = tone, Status = status };
                views[id] = view;
                return view;
            }

            var filter = Make("filter_house", "Inlet filter house", "Filters desert air before the compressor. Dust raises the pressure drop; the filters inside darken with it (illustrative). Climb the stair tower to walk in.", inletTone, ToneLabel(inletTone));
            AddTag(filter, latest, "FILTER_DP", 1, "mbar");
            filter.Values.Add(new SiteValue("Bands", $"watch {Number(FilterWatchMbar, 0)} · alert {Number(FilterAlertMbar, 0)} mbar"));
            AddTag(filter, latest, "CTIM", 1, "°C");

            var machineTone = Worst(compressorTone, turbineTone);
            var turbine = Make("gas_turbine", "Gas turbine package", "6B.03-class single-shaft unit in an acoustic enclosure. Walk up to it or select it to see the machine inside.", machineTone, health != null ? ToneLabel(machineTone) : unitState);
            if (health != null)
                foreach (var kv in HealthLabels) turbine.Values.Add(new SiteValue(kv.Value, Percent(health.MeanOf(kv.Key))));
            AddTag(turbine, latest, "CPD", 2, "bar a");
            AddTag(turbine, latest, "CTD", 1, "°C");

            // Sections inside the package. Conceptual 6B.03-class reference geometry, not OEM drawings.
            var inlet = Make("gt_inlet", "Inlet and guide vanes", "Bellmouth and variable inlet guide vanes. The IGVs set the airflow into the compressor.", inletTone, ToneLabel(inletTone));
            AddTag(inlet, latest, "CTIM", 1, "°C");
            AddTag(inlet, latest, "IGV", 1, "° closed");
            AddTag(inlet, latest, "FILTER_DP", 1, "mbar");

            var compressor = Make("gt_compressor", "Axial compressor", "17-stage axial compressor. Fouling lowers its efficiency and flow; an offline wash restores most of it.",
                compressorTone, health != null ? ToneLabel(compressorTone) : unitState);
            if (health != null)
            {
                compressor.Values.Add(new SiteValue("Compressor efficiency", Percent(health.MeanOf("compressor_efficiency_delta"))));
                compressor.Values.Add(new SiteValue("Compressor flow", Percent(health.MeanOf("compressor_flow_delta"))));
            }
            AddTag(compressor, latest, "CTIM", 1, "°C");
            AddTag(compressor, latest, "CTD", 1, "°C");
            AddTag(compressor, latest, "CPD", 2, "bar a");
            AddTag(compressor, latest, "IGV", 1, "° closed");

            var combustor = Make("gt_combustor", "Combustion system", "Reverse-flow can combustors burn the fuel gas in compressor discharge air.", Tone.Nominal, running ? "Firing" : "Not firing");
            AddTag(combustor, latest, "FUEL_FLOW", 3, "kg/s");
            AddTag(combustor, latest, "CPD", 2, "bar a");

            var hot = Make("gt_turbine", "Turbine section", "Three-stage axial turbine that drives the compressor and the generator. Wear shows as lost efficiency and hotter exhaust.",
                turbineTone, health != null ? ToneLabel(turbineTone) : unitState);
            if (health != null) hot.Values.Add(new SiteValue("Turbine efficiency", Percent(health.MeanOf("turbine_efficiency_delta"))));
            AddTag(hot, latest, "TTXM", 1, "°C");
            AddTag(hot, latest, "DWATT", 2, "MW");

            var generator = Make("generator", "Generator", "Air-cooled two-pole generator, driven through the load gear at the cold end. Readings other than output are synthetic, derived from the operating point.", Tone.Nominal, unitState);
            AddTag(generator, latest, "DWATT", 2, "MW");
            AddSynthetic(generator, latest, "GEN_KV", "Terminal voltage", 2, "kV");
            AddSynthetic(generator, latest, "GEN_AMPS", "Stator current", 0, "A");
            AddSynthetic(generator, latest, "GEN_PF", "Power factor", 2, "");
            AddSynthetic(generator, latest, "GEN_WINDING_T", "Stator winding", 1, "°C");
            AddSynthetic(generator, latest, "GEN_BRG_T", "Bearing metal", 1, "°C");

            var stack = Make("exhaust_stack", "Exhaust stack", "Simple-cycle exhaust with a silencer. Exhaust temperature rises as the hot section and compressor degrade; the heat haze over the outlet follows it.", turbineTone, running ? "Exhausting" : "No flow");
            AddTag(stack, latest, "TTXM", 1, "°C");
            AddTag(stack, latest, "AMB_T", 1, "°C");
            var ttxm = latest?.Tag("TTXM");
            var ambient = latest?.Tag("AMB_T");
            if (running && ttxm != null && ambient != null)
                stack.Values.Add(new SiteValue("Rise over ambient", $"{Number(ttxm.Value - ambient.Value, 0)} K"));

            var lineClosed = BreakerClosed(latest, "LINE_BKR");
            var genClosed = BreakerClosed(latest, "GEN_BKR");
            bool gridTags = lineClosed != null;

            var gcb = Make(GeneratorBreaker, "Generator breaker", "Connects the generator to the step-up transformer. With it open and the line in, the transformer stays energised from the grid. Its position is synthetic.",
                genClosed == null ? Tone.Unknown : genClosed.Value ? Tone.Nominal : Tone.Watch,
                genClosed == null ? "Position not reported" : genClosed.Value ? "Closed, unit on the grid" : "Open, unit off the grid");
            gcb.Values.Add(new SiteValue("Position", BreakerText(genClosed)));
            AddTag(gcb, latest, "DWATT", 2, "MW");
            AddSynthetic(gcb, latest, "GEN_KV", "Terminal voltage", 2, "kV");
            AddSynthetic(gcb, latest, "GEN_AMPS", "Current", 0, "A");

            var transformer = Make("transformer", "Step-up transformer", "Raises the generator voltage to 132 kV and exports to the grid.", Tone.Nominal,
                !gridTags ? (running ? "Exporting" : "Not exporting")
                : genClosed == true ? "Exporting" : lineClosed == true ? "Energised from the grid" : "De-energised");
            AddTag(transformer, latest, "DWATT", 2, "MW");
            AddSynthetic(transformer, latest, "XFMR_OIL_T", "Top oil", 1, "°C");
            AddSynthetic(transformer, latest, "GEN_KV", "Low-voltage side", 2, "kV");
            AddSynthetic(transformer, latest, "GEN_AMPS", "Low-voltage current", 0, "A");

            // The switchyard's own condition, from the same tags as the event banner.
            var condition = GridCondition(latest);
            var yard = Make(Switchyard, "Switchyard", "132 kV bus, disconnectors, line breaker and the outgoing line. Readings are synthetic. The disconnectors have no position signal and are drawn closed.",
                condition == "line_trip" ? Tone.Alert : condition != null ? Tone.Watch : gridTags ? Tone.Nominal : Tone.Unknown,
                !gridTags ? "No grid readings" : condition != null ? GridTitle(condition) : "Line in service");
            yard.Values.Add(new SiteValue("Line breaker", BreakerText(lineClosed)));
            if (gridTags)
            {
                yard.Values.Add(new SiteValue("Generator breaker", BreakerText(genClosed)));
                var hz = latest.Tag("GRID_FREQ");
                yard.Values.Add(new SiteValue("Grid frequency (synthetic)", hz != null ? $"{Number(hz.Value, 2)} Hz" : "none, bus is dead"));
                AddSynthetic(yard, latest, "HV_BUS_KV", "HV bus", 1, "kV");
                AddSynthetic(yard, latest, "EXPORT_MW", "Export", 2, "MW");
                AddSynthetic(yard, latest, "EXPORT_MVAR", "Reactive export", 2, "MVAr");
            }

            var fuel = Make("fuel_gas_skid", "Fuel gas skid", "Filters, heats and meters the pipeline gas, then the control valve sets the flow to the combustors. Readings other than flow are synthetic, derived from the operating point.", Tone.Nominal, running ? "Supplying" : "Isolated");
            AddTag(fuel, latest, "FUEL_FLOW", 3, "kg/s");
            AddSynthetic(fuel, latest, "FUEL_P", "Supply pressure", 2, "bar g");
            AddSynthetic(fuel, latest, "FUEL_T", "Gas after heater", 1, "°C");
            AddSynthetic(fuel, latest, "FUEL_VALVE", "Control valve", 1, "% open");

            var coolers = Make("lube_oil_coolers", "Lube oil coolers", "Air-cooled coolers for the oil that feeds the turbine, load gear and generator bearings. The fans hold the oil at its set point until the afternoon heat leaves them no margin. Readings are synthetic, derived from the operating point and the ambient.",
                Tone.Nominal, running ? "Fans running" : "Fans stopped");
            AddSynthetic(coolers, latest, "LUBE_OIL_T", "Oil header", 1, "°C");
            AddTag(coolers, latest, "AMB_T", 1, "°C");
            AddSynthetic(coolers, latest, "GEN_BRG_T", "Generator bearing metal", 1, "°C");

            var rack = Make("pipe_rack", "Pipe rack", "Carries the fuel gas line from the skid to the package, with the lube oil and instrument air lines (illustrative routing).",
                Tone.Nominal, running ? "Gas flowing" : "No gas flow");
            AddTag(rack, latest, "FUEL_FLOW", 3, "kg/s");
            AddSynthetic(rack, latest, "FUEL_P", "Gas line pressure", 2, "bar g");

            var control = Make("control_room", "Control room and twin", "Unit control plus the twin services. Twin commands reach the plant simulator only.",
                alarm ? Tone.Alert : Tone.Nominal, alarm ? "Sensor check failed" : streamOpen ? "Twin connected" : "No live data");
            control.Values.Add(new SiteValue("Health estimate", health != null ? Pretty(health.Status) : "none yet"));
            if (health != null) control.Values.Add(new SiteValue("Relative to", health.Reference));

            var mast = Make("met_mast", "Weather mast", "Ambient conditions at the simulated hot inland desert site.", Tone.Nominal, "Measuring");
            AddTag(mast, latest, "AMB_T", 1, "°C");
            AddTag(mast, latest, "AMB_P", 3, "bar a");

            // Green means fine now, so without a reading or a live link an asset goes grey. A watch or alert from the
            // last readings stays, and the status says that it is old.
            foreach (var view in views.Values)
            {
                bool equipment = view.Id != ControlRoom, warning = view.Tone == Tone.Watch || view.Tone == Tone.Alert;
                if (!warning && (!streamOpen || (latest == null && equipment))) view.Tone = Tone.Unknown;
                if (!equipment) continue;
                if (latest == null && !warning) view.Status = "No reading yet";
                else if (latest != null && !streamOpen) view.Status += " at the last reading";
            }
            return views;
        }
    }
}
