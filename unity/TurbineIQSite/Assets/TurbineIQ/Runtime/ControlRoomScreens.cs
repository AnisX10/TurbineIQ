using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UIElements;

namespace TurbineIQ
{
    /// <summary>
    /// The control room's screens, live: one UI Toolkit panel draws every page into a render texture and each screen
    /// face in control_room.glb shows its own region of it. Video wall: unit overview, trends, alarms and advice.
    /// Desk: machine health and the unit command log. Console: load and dispatch.
    /// </summary>
    [RequireComponent(typeof(UIDocument))]
    public sealed class ControlRoomScreens : MonoBehaviour
    {
        [Tooltip("The instantiated control_room.glb.")]
        public Transform building;
        [Tooltip("Unlit material that samples the panel's render texture (_BaseMap).")]
        public Material screenMaterial;

        public const int Width = 2048, Height = 1536;

        /// <summary>The work order board on the wall behind the desk (added by the scene builder, 2:1).</summary>
        public const string OrdersNode = "cr_screen_orders";

        // Page regions in panel pixels (top-left origin), sized to each screen's aspect.
        static readonly (string node, RectInt rect)[] Layout =
        {
            ("cr_screen_wall_0", new RectInt(0, 0, 680, 384)),
            ("cr_screen_wall_1", new RectInt(684, 0, 680, 384)),
            ("cr_screen_wall_2", new RectInt(1368, 0, 680, 384)),
            ("cr_screen_desk_0", new RectInt(0, 392, 640, 380)),
            ("cr_screen_desk_1", new RectInt(648, 392, 640, 380)),
            ("cr_screen_console", new RectInt(1296, 392, 720, 256)),
            (OrdersNode, new RectInt(0, 780, 1480, 740)),
        };

        static readonly Color Ink = new Color(0.86f, 0.9f, 0.94f);
        static readonly Color Dim = new Color(0.55f, 0.62f, 0.7f);
        static readonly Color Page = new Color(0.035f, 0.05f, 0.07f);
        static readonly Color Line = new Color(1f, 1f, 1f, 0.08f);
        static readonly Color Accent = new Color(0.2f, 0.55f, 0.93f);

        readonly Dictionary<string, VisualElement> pages = new Dictionary<string, VisualElement>();
        Label unitStatus, unitLoad, unitDispatch, unitClock, consoleLoad, consoleDispatch, consoleStatus;
        readonly Dictionary<string, Label> unitValues = new Dictionary<string, Label>();
        readonly Dictionary<string, (Label value, Sparkline spark)> trends = new Dictionary<string, (Label, Sparkline)>();
        readonly Dictionary<string, (Label value, Label band, Sparkline spark)> health = new Dictionary<string, (Label, Label, Sparkline)>();
        VisualElement alarms, commandLog, orderCrews, orderRows;
        string ordersSignature = "";
        string alarmsSignature = "", logSignature = "";
        bool built;

        public bool Bound { get; private set; }
        public Transform OrdersBoard { get; private set; }

        public void Bind()
        {
            if (building == null)
            {
                var found = GameObject.Find("control_room_building");
                if (found != null) building = found.transform;
            }
            var document = GetComponent<UIDocument>();
            if (building == null || document.panelSettings == null || document.rootVisualElement == null) return;
            // The pages are only pictures on the screens: the panel never takes the pointer from the HUD.
            document.panelSettings.SetScreenToPanelSpaceFunction(_ => new Vector2(float.NaN, float.NaN));

            var block = new MaterialPropertyBlock();
            foreach (var (node, rect) in Layout)
            {
                var screen = Find(building, node);
                if (screen == null) continue;
                if (node == OrdersNode) OrdersBoard = screen;
                // Render textures put v = 1 at the top row of the panel.
                var st = new Vector4((float)rect.width / Width, (float)rect.height / Height, (float)rect.x / Width, 1f - (float)(rect.y + rect.height) / Height);
                foreach (var renderer in screen.GetComponentsInChildren<Renderer>())
                {
                    if (screenMaterial != null) renderer.sharedMaterial = screenMaterial;
                    renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                    renderer.GetPropertyBlock(block);
                    block.SetVector("_BaseMap_ST", st);
                    renderer.SetPropertyBlock(block);
                }
            }
            Build(document.rootVisualElement);
            Bound = true;
        }

        static Transform Find(Transform parent, string name)
        {
            if (parent.name == name) return parent;
            foreach (Transform child in parent)
            {
                var hit = Find(child, name);
                if (hit != null) return hit;
            }
            return null;
        }

        // ------------------------------------------------------------------ build

        static Label Text(VisualElement parent, string text, float size, Color color, bool bold = false)
        {
            var label = new Label(text);
            label.style.fontSize = size;
            label.style.color = color;
            label.style.unityFontStyleAndWeight = bold ? FontStyle.Bold : FontStyle.Normal;
            label.style.marginLeft = label.style.marginRight = label.style.marginTop = label.style.marginBottom = 0;
            label.style.paddingLeft = label.style.paddingRight = label.style.paddingTop = label.style.paddingBottom = 0;
            label.style.whiteSpace = WhiteSpace.Normal;
            parent.Add(label);
            return label;
        }

        static VisualElement Row(VisualElement parent, float marginTop = 0f)
        {
            var row = new VisualElement();
            row.style.flexDirection = FlexDirection.Row;
            row.style.justifyContent = Justify.SpaceBetween;
            row.style.alignItems = Align.FlexEnd;
            row.style.marginTop = marginTop;
            parent.Add(row);
            return row;
        }

        VisualElement NewPage(VisualElement root, string node, string title)
        {
            var rect = Layout.First(l => l.node == node).rect;
            var page = new VisualElement();
            page.style.position = Position.Absolute;
            page.style.left = rect.x;
            page.style.top = rect.y;
            page.style.width = rect.width;
            page.style.height = rect.height;
            page.style.backgroundColor = Page;
            page.style.paddingLeft = page.style.paddingRight = 22;
            page.style.paddingTop = 16;
            page.style.paddingBottom = 14;
            page.style.overflow = Overflow.Hidden;
            root.Add(page);
            var head = Row(page);
            head.style.borderBottomWidth = 1;
            head.style.borderBottomColor = Line;
            head.style.paddingBottom = 8;
            head.style.marginBottom = 10;
            Text(head, title, 17, Dim, true);
            pages[node] = page;
            return page;
        }

        static Sparkline Spark(VisualElement parent, float height)
        {
            var spark = new Sparkline();
            spark.style.height = height;
            spark.style.marginTop = 4;
            parent.Add(spark);
            return spark;
        }

        void Build(VisualElement root)
        {
            if (built) return;
            built = true;
            root.Clear();
            root.style.width = Width;
            root.style.height = Height;
            root.style.backgroundColor = Color.black;

            // Wall, left: the unit at a glance.
            var unit = NewPage(root, "cr_screen_wall_0", "UNIT");
            unitStatus = Text(unit, "No sample yet", 22, Ink, true);
            var big = Row(unit, 10);
            big.style.justifyContent = Justify.FlexStart;
            unitLoad = Text(big, "—", 74, Ink, true);
            var unitMw = Text(big, " MW", 30, Dim);
            unitMw.style.marginBottom = 12;
            unitDispatch = Text(unit, "", 19, Accent);
            foreach (var (tag, label) in new[] { ("TTXM", "Exhaust"), ("CPD", "Compressor discharge"), ("CTIM", "Inlet air"), ("FUEL_FLOW", "Fuel flow") })
            {
                var row = Row(unit, 8);
                Text(row, label, 18, Dim);
                unitValues[tag] = Text(row, "—", 18, Ink, true);
            }
            unitClock = Text(unit, "", 15, Dim);
            unitClock.style.marginTop = 10;

            // Wall, middle: trends.
            var trendPage = NewPage(root, "cr_screen_wall_1", "TRENDS · LAST 120 SAMPLES");
            foreach (var (tag, label, unitText, _) in SiteModel.Kpis)
            {
                var block = new VisualElement();
                block.style.marginBottom = 6;
                trendPage.Add(block);
                var row = Row(block);
                Text(row, $"{label} ({unitText})", 16, Dim);
                var value = Text(row, "—", 16, Ink, true);
                trends[tag] = (value, Spark(block, 46));
            }

            // Wall, right: alarms and advice.
            var alarmPage = NewPage(root, "cr_screen_wall_2", "ALARMS AND ADVICE");
            alarms = new VisualElement();
            alarmPage.Add(alarms);

            // Desk, left: machine health.
            var healthPage = NewPage(root, "cr_screen_desk_0", "MACHINE HEALTH · UKF ESTIMATE ±2σ");
            foreach (var kv in SiteModel.HealthLabels)
            {
                var block = new VisualElement();
                block.style.marginBottom = 8;
                healthPage.Add(block);
                var row = Row(block);
                Text(row, kv.Value, 17, Dim);
                var value = Text(row, "—", 19, Ink, true);
                var band = Text(block, "", 13, Dim);
                var spark = Spark(block, 40);
                spark.SetRange(null, null, 0f);
                health[kv.Key] = (value, band, spark);
            }

            // Desk, right: what was sent from this room, and what the simulator said.
            var logPage = NewPage(root, "cr_screen_desk_1", "UNIT COMMANDS · PLANT SIMULATOR ONLY");
            commandLog = new VisualElement();
            logPage.Add(commandLog);

            // Console: load and dispatch, large.
            var console = NewPage(root, "cr_screen_console", "UNIT CONTROL");
            var consoleRow = Row(console);
            consoleLoad = Text(consoleRow, "— MW", 52, Ink, true);
            consoleStatus = Text(consoleRow, "", 20, Dim, true);
            consoleDispatch = Text(console, "", 20, Accent);

            // Wall behind the desk: the work order board.
            var orderPage = NewPage(root, OrdersNode, "WORK ORDERS · SIMULATED TIME · SYNTHETIC CREWS");
            orderCrews = new VisualElement();
            orderPage.Add(orderCrews);
            orderRows = new VisualElement();
            orderRows.style.marginTop = 14;
            orderPage.Add(orderRows);

            foreach (var element in root.Query<VisualElement>().ToList()) element.pickingMode = PickingMode.Ignore;
        }

        // ------------------------------------------------------------------ render

        static string Value(Telemetry latest, string tag, int digits, string unit)
        {
            var v = latest?.Tag(tag);
            return v != null ? $"{SiteModel.Number(v.Value, digits)} {unit}" : "—";
        }

        static string Dispatch(TwinState state)
        {
            var active = state.ActiveOperation;
            return active == null ? "Dispatch: not set from this room" : $"Dispatch: {active.Title} · {active.DecidedBy}";
        }

        public void Render(TwinState state, bool streamOpen, bool replay)
        {
            if (!Bound) return;
            var latest = state.Latest;
            bool running = SiteModel.IsRunning(latest);
            string status = latest == null ? "No sample yet" : running ? "Unit running" : $"Unit {SiteModel.Pretty(latest.Status)}";
            if (!streamOpen) status += " · no live data";
            else if (replay) status += " · recorded replay";
            unitStatus.text = status;
            unitStatus.style.color = latest == null || !streamOpen ? Dim : running ? SiteModel.ToneColor(Tone.Nominal) : SiteModel.ToneColor(Tone.Watch);
            var load = latest?.Tag("DWATT");
            unitLoad.text = load != null ? SiteModel.Number(load.Value, 1) : "—";
            unitDispatch.text = Dispatch(state);
            unitValues["TTXM"].text = Value(latest, "TTXM", 1, "°C");
            unitValues["CPD"].text = Value(latest, "CPD", 2, "bar a");
            unitValues["CTIM"].text = Value(latest, "CTIM", 1, "°C");
            unitValues["FUEL_FLOW"].text = Value(latest, "FUEL_FLOW", 3, "kg/s");
            unitClock.text = latest == null ? "" : latest.Time.ToString("dd MMM yyyy HH:mm") + " simulated time";

            consoleLoad.text = load != null ? $"{SiteModel.Number(load.Value, 1)} MW" : "— MW";
            consoleStatus.text = latest == null ? "" : running ? "RUNNING" : SiteModel.Pretty(latest.Status).ToUpperInvariant();
            consoleStatus.style.color = !streamOpen ? Dim : running ? SiteModel.ToneColor(Tone.Nominal) : SiteModel.ToneColor(Tone.Watch);
            consoleDispatch.text = Dispatch(state);

            int from = Math.Max(0, state.Telemetry.Count - 120);
            foreach (var (tag, _, unitText, digits) in SiteModel.Kpis)
            {
                var (value, spark) = trends[tag];
                value.text = Value(latest, tag, digits, unitText);
                var series = new List<float>();
                for (int i = from; i < state.Telemetry.Count; i++)
                {
                    var v = state.Telemetry[i].Tag(tag);
                    if (v != null) series.Add((float)v.Value);
                }
                spark.SetValues(series);
                spark.SetColor(tag == "FILTER_DP" ? SiteModel.ToneColor(SiteModel.FilterTone(latest?.Tag(tag))) : Accent);
            }

            var estimate = state.LatestHealth;
            int healthFrom = Math.Max(0, state.Health.Count - 160);
            foreach (var kv in health)
            {
                double mean = estimate?.MeanOf(kv.Key) ?? 0, std = estimate?.StdOf(kv.Key) ?? 0;
                var tone = SiteModel.HealthTone(mean);
                kv.Value.value.text = estimate == null ? "—" : SiteModel.Percent(mean);
                kv.Value.value.style.color = tone == Tone.Nominal ? Ink : SiteModel.ToneColor(tone);
                kv.Value.band.text = estimate == null ? "" : $"±{SiteModel.Number(2 * std * 100, 2)} % · {SiteModel.ToneLabel(tone)}";
                var series = new List<float>();
                for (int i = healthFrom; i < state.Health.Count; i++) series.Add((float)(state.Health[i].MeanOf(kv.Key) * 100.0));
                kv.Value.spark.SetValues(series);
                kv.Value.spark.SetColor(tone == Tone.Nominal ? Accent : SiteModel.ToneColor(tone));
            }

            RenderAlarms(state, streamOpen);
            RenderLog(state);
            RenderOrders(state);
        }

        void Item(VisualElement parent, string title, string detail, Color tone)
        {
            var item = new VisualElement();
            item.style.borderLeftWidth = 4;
            item.style.borderLeftColor = tone;
            item.style.paddingLeft = 10;
            item.style.marginBottom = 10;
            item.pickingMode = PickingMode.Ignore;
            parent.Add(item);
            Text(item, title, 18, Ink, true).pickingMode = PickingMode.Ignore;
            if (!string.IsNullOrEmpty(detail)) Text(item, detail, 14, Dim).pickingMode = PickingMode.Ignore;
        }

        void RenderAlarms(TwinState state, bool streamOpen)
        {
            var latest = state.Latest;
            var estimate = state.LatestHealth;
            var items = new List<(string title, string detail, Tone tone)>();
            var grid = state.ActiveGridEvent;
            if (grid != null)
                items.Add(($"Grid: {grid.Label}", $"Since {grid.StartedAt:dd MMM HH:mm} simulated time. Line breaker {SiteModel.BreakerText(SiteModel.BreakerClosed(latest, "LINE_BKR")).ToLowerInvariant()}.",
                    grid.Kind == "line_trip" ? Tone.Alert : Tone.Watch));
            if (estimate?.Alarm != null)
                items.Add(($"Sensor check failed: {estimate.Alarm.Suspect ?? "sensor not known"}", $"Residual statistic {SiteModel.Number(estimate.Alarm.Statistic, 1)}. Health "
                    + (estimate.Alarm.Suspect != null ? "is estimated without it." : "may be biased."), Tone.Alert));
            var filter = SiteModel.FilterTone(latest?.Tag("FILTER_DP"));
            if (filter != Tone.Nominal)
                items.Add(($"Inlet filter ΔP {Value(latest, "FILTER_DP", 1, "mbar")}", SiteModel.ToneLabel(filter), filter));
            if (estimate != null)
                foreach (var kv in SiteModel.HealthLabels)
                {
                    var tone = SiteModel.HealthTone(estimate.MeanOf(kv.Key));
                    if (tone != Tone.Nominal) items.Add(($"{kv.Value} {SiteModel.Percent(estimate.MeanOf(kv.Key))}", SiteModel.ToneLabel(tone), tone));
                }
            foreach (var rec in state.Recommendations.Where(r => r.Status == "open").Take(2))
                items.Add(($"Advice #{rec.Id}: {rec.Title}", rec.Justification, Tone.Watch));

            bool live = streamOpen && latest != null;
            string signature = $"{live}|{latest != null}|" + string.Join("|", items.Select(i => i.title + i.tone));
            if (signature == alarmsSignature) return;
            alarmsSignature = signature;
            alarms.Clear();
            if (items.Count == 0 && !live)
            {
                Item(alarms, "No live data", latest == null ? "Nothing has been received yet." : "The last readings raised no alarm.", Dim);
                return;
            }
            if (items.Count == 0)
            {
                Item(alarms, "No active alarm", "Every asset is within its display band and nothing is proposed.", SiteModel.ToneColor(Tone.Nominal));
                return;
            }
            foreach (var (title, detail, tone) in items.Take(4)) Item(alarms, title, detail, SiteModel.ToneColor(tone));
        }

        static Label Cell(VisualElement row, string text, float width, Color color, bool bold = false)
        {
            var cell = Text(row, text, 25, color, bold);
            cell.style.width = Length.Percent(width);
            cell.style.paddingRight = 12;
            cell.pickingMode = PickingMode.Ignore;
            return cell;
        }

        static Color OrderColor(WorkOrder o) =>
            o.InProgress ? SiteModel.ToneColor(Tone.Watch) : o.State == "done" ? SiteModel.ToneColor(Tone.Nominal) : o.State == "cancelled" ? Dim : Accent;

        void RenderOrders(TwinState state)
        {
            var shown = state.WorkOrders.Where(o => o.Open)
                .Concat(state.WorkOrders.Where(o => !o.Open).OrderByDescending(o => o.FinishedAt ?? o.CreatedAt)).Take(6).ToList();
            string signature = $"{state.HasWorkOrders}/" + string.Join("|", shown.Select(o => $"{o.Id}{o.State}{o.Approved}{o.PlannedStart}{o.Crew}{o.Reason}"))
                + "/" + string.Join("|", state.Crews.Select(c => $"{c.Name}{c.State}{c.WorkOrder}{c.NextStart}"));
            if (signature == ordersSignature) return;
            ordersSignature = signature;
            orderCrews.Clear();
            orderRows.Clear();
            if (!state.HasWorkOrders)
            {
                Text(orderRows, "This twin does not send work orders.", 26, Dim).pickingMode = PickingMode.Ignore;
                return;
            }
            foreach (var crew in state.Crews.Take(3))
            {
                var row = Row(orderCrews, 4);
                row.pickingMode = PickingMode.Ignore;
                Text(row, SiteModel.Pretty(crew.Name), 28, Ink, true).pickingMode = PickingMode.Ignore;
                Text(row, WorksiteHud.CrewText(crew, state), 28, crew.State == "working" ? SiteModel.ToneColor(Tone.Watch) : crew.State == "available" ? SiteModel.ToneColor(Tone.Nominal) : Dim, true)
                    .pickingMode = PickingMode.Ignore;
            }
            if (shown.Count == 0)
            {
                Text(orderRows, "No work orders. The advisor's proposals land here as drafts.", 26, Dim).pickingMode = PickingMode.Ignore;
                return;
            }
            foreach (var order in shown)
            {
                var row = Row(orderRows);
                row.pickingMode = PickingMode.Ignore;
                row.style.justifyContent = Justify.FlexStart;
                row.style.alignItems = Align.FlexStart;
                row.style.paddingTop = row.style.paddingBottom = 9;
                row.style.borderTopWidth = 1;
                row.style.borderTopColor = Line;
                Cell(row, order.Id, 13f, Dim);
                Cell(row, order.Title, 31f, Ink, true);
                Cell(row, order.Status, 40f, OrderColor(order));
                Cell(row, string.IsNullOrEmpty(order.Crew) ? "no crew" : SiteModel.Pretty(order.Crew), 16f, Dim);
            }
        }

        void RenderLog(TwinState state)
        {
            var recent = state.Operations.AsEnumerable().Reverse().Take(4).ToList();
            string signature = string.Join("|", recent.Select(o => $"{o.RequestId}:{state.AckFor(o.RequestId)?.Accepted}"));
            if (signature == logSignature) return;
            logSignature = signature;
            commandLog.Clear();
            if (recent.Count == 0)
            {
                Text(commandLog, "Nothing sent yet. Set load from the unit control panel; a wash goes from the compressor, a filter change from the filter house.", 16, Dim).pickingMode = PickingMode.Ignore;
                return;
            }
            foreach (var op in recent)
            {
                var ack = state.AckFor(op.RequestId);
                string answer = ack == null ? "sent, waiting for the simulator" : ack.Accepted ? "accepted" : $"refused: {ack.Reason}";
                var tone = ack == null ? Accent : ack.Accepted ? SiteModel.ToneColor(Tone.Nominal) : SiteModel.ToneColor(Tone.Alert);
                Item(commandLog, op.Title, $"{op.Time:HH:mm} · {op.DecidedBy} · {answer}", tone);
            }
        }
    }
}
