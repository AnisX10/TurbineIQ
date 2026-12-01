using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UIElements;

namespace TurbineIQ
{
    /// <summary>
    /// The worksite HUD, built in code with UI Toolkit: status bar, KPI tiles, asset list, selected-asset card,
    /// health, sensor alarm, recommendations with approve/reject, world-pinned labels, toasts and settings.
    /// Runs after the camera each frame so labels never lag the view.
    /// </summary>
    [DefaultExecutionOrder(50)]
    [RequireComponent(typeof(UIDocument))]
    public sealed class WorksiteHud : MonoBehaviour
    {
        public event Action<string> AssetChosen;          // null = deselect
        public event Action FrameAll;
        public event Action<int, bool, string> Decision;  // id, approve, decided by
        public event Action<string> ApiChanged;
        public event Action<LinkMode> ModeChanged;
        public event Action<bool, float> SunChanged;      // follow twin clock, fixed hour
        public event Action<bool> TourChanged;
        public event Action<bool> QualityChanged;         // true = high

        UIDocument document;
        VisualElement root, labels, toasts, scrim;
        Label linkChip, unitChip, timeChip, sunChip, assetIdLabel, perfLabel;
        VisualElement linkDot, unitDot;
        readonly Dictionary<string, (Label value, Label unit, Sparkline spark)> kpis = new Dictionary<string, (Label, Label, Sparkline)>();
        readonly Dictionary<string, double> shownKpi = new Dictionary<string, double>();
        readonly Dictionary<string, double> targetKpi = new Dictionary<string, double>();
        readonly Dictionary<string, (VisualElement row, VisualElement dot, Label status)> rows = new Dictionary<string, (VisualElement, VisualElement, Label)>();
        readonly Dictionary<string, (VisualElement pin, VisualElement dot, Label value)> pins = new Dictionary<string, (VisualElement, VisualElement, Label)>();
        VisualElement detail, detailBody, healthPanel, alarmPanel, recsPanel, recsList;
        Label detailTitle, detailRole, detailStatus, alarmText;
        VisualElement detailDot;
        TextField nameField, apiField;
        Button modeLive, modeReplay, sunFixed, sunTwin, qualityHigh, qualityBalanced;
        Slider hourSlider;
        readonly Dictionary<string, (Label value, VisualElement band, VisualElement marker, VisualElement zero, Sparkline spark, Label note)> healthRows =
            new Dictionary<string, (Label, VisualElement, VisualElement, VisualElement, Sparkline, Label)>();

        string selected;
        Dictionary<string, SiteAssetView> views = new Dictionary<string, SiteAssetView>();
        readonly HashSet<int> pending = new HashSet<int>();
        bool replay;
        float fps = 60f, frameMs = 16f;
        string renderedRecs = "";

        public bool SettingsOpen => scrim != null && !scrim.ClassListContains("closed");

        void Start() => EnsureBuilt();

        /// <summary>Builds the HUD once the UIDocument's root exists. Safe to call more than once.</summary>
        public void EnsureBuilt()
        {
            if (root != null && root.panel != null) return;
            document = GetComponent<UIDocument>();
            if (document.rootVisualElement == null) return;
            Build();
        }

        // ------------------------------------------------------------------ build

        static T Add<T>(VisualElement parent, T child, params string[] classes) where T : VisualElement
        {
            foreach (var c in classes) child.AddToClassList(c);
            parent.Add(child);
            return child;
        }

        static VisualElement Box(VisualElement parent, params string[] classes) => Add(parent, new VisualElement(), classes);
        static Label Text(VisualElement parent, string text, params string[] classes) => Add(parent, new Label(text), classes);

        static Button MakeButton(VisualElement parent, string text, Action onClick, params string[] classes)
        {
            var button = new Button(onClick) { text = text };
            return Add(parent, button, classes);
        }

        void Build()
        {
            var shell = document.rootVisualElement;
            shell.Clear();
            var sheet = Resources.Load<StyleSheet>("TurbineIQHud");
            if (sheet != null) shell.styleSheets.Add(sheet);
            shell.pickingMode = PickingMode.Ignore;

            root = Box(shell, "hud-root");
            root.pickingMode = PickingMode.Ignore;

            labels = Box(root, "labels");
            labels.pickingMode = PickingMode.Ignore;

            // Top bar
            var top = Box(root, "panel", "topbar");
            var brand = Box(top, "brand");
            Box(brand, "brand-mark");
            Text(brand, "TurbineIQ", "brand-name");
            assetIdLabel = Text(brand, "Worksite twin", "brand-sub");
            var chips = Box(top, "chips");
            (linkChip, linkDot) = Chip(chips, "Connecting…");
            (unitChip, unitDot) = Chip(chips, "No sample yet");
            (timeChip, _) = Chip(chips, "—");
            (sunChip, _) = Chip(chips, "—");
            var boundary = Chip(chips, "Plant simulator only");
            boundary.label.parent.AddToClassList("boundary");
            boundary.label.parent.AddToClassList("info");
            boundary.label.parent.tooltip = "Twin commands reach the plant simulator only. On real data the twin is advisory.";
            var tour = MakeButton(chips, "Tour", () => TourChanged?.Invoke(true), "icon-button");
            tour.tooltip = "Tour the site (T)";
            var frame = MakeButton(chips, "Frame", () => FrameAll?.Invoke(), "icon-button");
            frame.tooltip = "Frame the whole site (F)";
            var gear = MakeButton(chips, "Settings", ToggleSettings, "icon-button");
            gear.tooltip = "Settings";

            // KPI tiles
            var kpiRow = Box(root, "kpis");
            foreach (var (tag, label, unit, _) in SiteModel.Kpis)
            {
                var tile = Box(kpiRow, "panel", "kpi");
                Text(tile, label, "kpi-label");
                var valueRow = Box(tile, "kpi-value-row");
                var value = Text(valueRow, "—", "kpi-value");
                var unitLabel = Text(valueRow, unit, "kpi-unit");
                var spark = Add(tile, new Sparkline(), "spark");
                kpis[tag] = (value, unitLabel, spark);
            }

            // Asset list
            var list = Box(root, "panel", "assets");
            Text(list, "WORKSITE", "panel-title");
            foreach (var id in SiteModel.Order)
            {
                var row = Box(list, "asset-row");
                var dot = Box(row, "asset-dot");
                Text(row, id, "asset-name").name = "name";
                var status = Text(row, "", "asset-status");
                string captured = id;
                row.RegisterCallback<ClickEvent>(_ => AssetChosen?.Invoke(selected == captured ? null : captured));
                rows[id] = (row, dot, status);
            }

            // Right column
            var side = Box(root, "side");
            var scroll = Add(side, new ScrollView(ScrollViewMode.Vertical), "side-scroll");
            scroll.verticalScrollerVisibility = ScrollerVisibility.Hidden;
            var column = scroll.contentContainer;

            alarmPanel = Box(column, "panel", "alarm");
            Text(alarmPanel, "Sensor check failed", "alarm-title");
            alarmText = Text(alarmPanel, "", "alarm-text");
            alarmPanel.style.display = DisplayStyle.None;

            detail = Box(column, "panel", "detail");
            var head = Box(detail, "detail-head");
            detailTitle = Text(head, "Worksite", "detail-title");
            var close = MakeButton(head, "×", () => AssetChosen?.Invoke(null), "icon-button", "detail-close");
            close.name = "close";
            detailRole = Text(detail, "", "detail-role");
            var pill = Box(detail, "status-pill");
            detailDot = Box(pill, "asset-dot");
            detailStatus = Text(pill, "");
            detailBody = Box(detail);

            healthPanel = Box(column, "panel");
            Text(healthPanel, "MACHINE HEALTH (UKF ESTIMATE, ±2σ)", "panel-title");
            foreach (var kv in SiteModel.HealthLabels)
            {
                var row = Box(healthPanel, "health-row");
                var rowHead = Box(row, "health-head");
                Text(rowHead, kv.Value);
                var value = Text(rowHead, "—", "health-value");
                var track = Box(row, "health-track");
                var band = Box(track, "health-band");
                var zero = Box(track, "health-zero");
                var marker = Box(track, "health-marker", "tone-ok");
                var spark = Add(row, new Sparkline(), "health-spark");
                spark.SetRange(null, null, 0f);
                var note = Text(row, "", "health-note");
                healthRows[kv.Key] = (value, band, marker, zero, spark, note);
            }

            recsPanel = Box(column, "panel");
            Text(recsPanel, "MAINTENANCE RECOMMENDATIONS", "panel-title");
            Text(recsPanel, "Decided by", "field-label");
            nameField = Add(recsPanel, new TextField { value = PlayerPrefs.GetString("turbineiq.decidedBy", "") }, "name-field");
            nameField.RegisterValueChangedCallback(e => PlayerPrefs.SetString("turbineiq.decidedBy", e.newValue.Trim()));
            recsList = Box(recsPanel);

            // Bottom
            var bottom = Box(root, "bottom");
            bottom.pickingMode = PickingMode.Ignore;
            Text(bottom, "Drag to orbit · Right-drag to pan · Scroll to zoom · Click equipment to inspect · F frame · T tour", "panel", "hint");
            Text(bottom, "Generic, simplified onshore layout. Proportions are class estimates from public photos, not a site or OEM drawing. Commands reach the plant simulator only.", "panel", "note");

            toasts = Box(root, "toasts");
            toasts.pickingMode = PickingMode.Ignore;

            BuildPins();
            BuildSettings();
            RenderDetail();
        }

        (Label label, VisualElement dot) Chip(VisualElement parent, string text)
        {
            var chip = Box(parent, "chip");
            var dot = Box(chip, "chip-dot");
            var label = Text(chip, text);
            return (label, dot);
        }

        void BuildPins()
        {
            foreach (var id in SiteModel.Order)
            {
                var pin = Box(labels, "pin", "hidden");
                var dot = Box(pin, "pin-dot");
                Text(pin, id, "pin-text").name = "name";
                var value = Text(pin, "", "pin-value");
                string captured = id;
                pin.RegisterCallback<ClickEvent>(_ => AssetChosen?.Invoke(captured));
                pins[id] = (pin, dot, value);
            }
        }

        void BuildSettings()
        {
            scrim = Box(root, "scrim", "closed");
            scrim.style.display = DisplayStyle.None;
            scrim.RegisterCallback<ClickEvent>(e => { if (e.target == scrim) ToggleSettings(); });
            var card = Box(scrim, "panel", "settings");
            Text(card, "Settings", "settings-title");

            var api = Box(card, "settings-row");
            Text(api, "Twin API", "field-label");
            var inline = Box(api, "settings-inline");
            apiField = Add(inline, new TextField { value = PlayerPrefs.GetString("turbineiq.apiBase", "http://127.0.0.1:8001") });
            MakeButton(inline, "Connect", () => ApiChanged?.Invoke(apiField.value.Trim()), "btn", "primary");
            Text(api, "The TurbineIQ API with the live bridge on (TURBINEIQ_LIVE=1). Without it, the HUD replays a recorded stream.", "settings-help");

            var source = Box(card, "settings-row");
            Text(source, "Data", "field-label");
            var seg = Box(source, "segmented");
            modeLive = MakeButton(seg, "Live twin", () => ModeChanged?.Invoke(LinkMode.Live), "segment", "first");
            modeReplay = MakeButton(seg, "Recorded replay", () => ModeChanged?.Invoke(LinkMode.Replay), "segment", "last");

            var sun = Box(card, "settings-row");
            Text(sun, "Sun", "field-label");
            var sunSeg = Box(sun, "segmented");
            sunFixed = MakeButton(sunSeg, "Fixed time", () => SetSun(false), "segment", "first");
            sunTwin = MakeButton(sunSeg, "Twin clock", () => SetSun(true), "segment", "last");
            hourSlider = Add(sun, new Slider(5f, 20f) { value = PlayerPrefs.GetFloat("turbineiq.sunHour", 16.6f) });
            hourSlider.RegisterValueChangedCallback(e => { PlayerPrefs.SetFloat("turbineiq.sunHour", e.newValue); SunChanged?.Invoke(false, e.newValue); });
            Text(sun, "The simulator runs faster than real time, so following its clock sweeps the shadows quickly.", "settings-help");

            var quality = Box(card, "settings-row");
            Text(quality, "Rendering", "field-label");
            var qSeg = Box(quality, "segmented");
            qualityHigh = MakeButton(qSeg, "High", () => SetQuality(true), "segment", "first");
            qualityBalanced = MakeButton(qSeg, "Balanced (laptop)", () => SetQuality(false), "segment", "last");

            var foot = Box(card, "settings-foot");
            perfLabel = Text(foot, "", "perf");
            MakeButton(foot, "Done", ToggleSettings, "btn");

            ApplySunButtons(PlayerPrefs.GetInt("turbineiq.sunFollow", 0) == 1);
            ApplyQualityButtons(PlayerPrefs.GetInt("turbineiq.quality", 1) == 1);
        }

        void SetSun(bool follow)
        {
            PlayerPrefs.SetInt("turbineiq.sunFollow", follow ? 1 : 0);
            ApplySunButtons(follow);
            SunChanged?.Invoke(follow, hourSlider.value);
        }

        void ApplySunButtons(bool follow)
        {
            sunTwin.EnableInClassList("on", follow);
            sunFixed.EnableInClassList("on", !follow);
            hourSlider.SetEnabled(!follow);
        }

        void SetQuality(bool high)
        {
            PlayerPrefs.SetInt("turbineiq.quality", high ? 1 : 0);
            ApplyQualityButtons(high);
            QualityChanged?.Invoke(high);
        }

        void ApplyQualityButtons(bool high)
        {
            qualityHigh.EnableInClassList("on", high);
            qualityBalanced.EnableInClassList("on", !high);
        }

        public bool SunFollow => PlayerPrefs.GetInt("turbineiq.sunFollow", 0) == 1;
        public float SunHour => hourSlider != null ? hourSlider.value : 16.6f;
        public bool HighQuality => PlayerPrefs.GetInt("turbineiq.quality", 1) == 1;

        public void ToggleSettings()
        {
            bool open = !SettingsOpen;
            if (open)
            {
                scrim.style.display = DisplayStyle.Flex;
                scrim.schedule.Execute(() => scrim.RemoveFromClassList("closed")).StartingIn(16);
            }
            else
            {
                scrim.AddToClassList("closed");
                scrim.schedule.Execute(() => { if (scrim.ClassListContains("closed")) scrim.style.display = DisplayStyle.None; }).StartingIn(220);
            }
        }

        // ------------------------------------------------------------------ input

        /// <summary>True when the screen point (bottom-left origin) is over an interactive part of the HUD.</summary>
        public bool IsOverHud(Vector2 screen)
        {
            var panel = root?.panel;
            if (panel == null) return false;
            if (SettingsOpen) return true;
            var position = RuntimePanelUtils.ScreenToPanel(panel, new Vector2(screen.x, Screen.height - screen.y));
            var picked = panel.Pick(position);
            return picked != null && picked != root && picked != labels;
        }

        // ------------------------------------------------------------------ status

        public void SetLink(LinkStatus status, LinkMode mode, string error)
        {
            replay = mode == LinkMode.Replay;
            string text; string tone;
            switch (status)
            {
                case LinkStatus.Open: text = "Live stream"; tone = "ok"; break;
                case LinkStatus.Replaying: text = "Recorded replay"; tone = "info"; break;
                case LinkStatus.Connecting: text = "Connecting…"; tone = "watch"; break;
                default: text = "Stream closed"; tone = "alert"; break;
            }
            linkChip.text = text;
            SetTone(linkChip.parent, tone);
            linkChip.parent.tooltip = string.IsNullOrEmpty(error) ? "" : error;
            modeLive.EnableInClassList("on", !replay);
            modeReplay.EnableInClassList("on", replay);
            renderedRecs = ""; // decision buttons depend on the mode
        }

        static void SetTone(VisualElement chip, string tone)
        {
            foreach (var t in new[] { "ok", "watch", "alert", "info" }) chip.EnableInClassList(t, t == tone);
        }

        public void SetSunLabel(string text) => sunChip.text = text;

        // ------------------------------------------------------------------ render twin state

        public void Render(TwinState state, Dictionary<string, SiteAssetView> latestViews)
        {
            views = latestViews;
            var latest = state.Latest;
            assetIdLabel.text = $"{state.AssetId} · onshore worksite";

            bool running = SiteModel.IsRunning(latest);
            unitChip.text = latest == null ? "No sample yet" : running ? "Unit running" : $"Unit {SiteModel.Pretty(latest.Status)}";
            SetTone(unitChip.parent, latest == null ? "" : running ? "ok" : "watch");
            timeChip.text = latest == null ? "—" : latest.Time.ToString("dd MMM yyyy HH:mm") + " sim";

            int from = Math.Max(0, state.Telemetry.Count - 120);
            foreach (var (tag, _, _, _) in SiteModel.Kpis)
            {
                var value = latest?.Tag(tag);
                if (value != null)
                {
                    targetKpi[tag] = value.Value;
                    if (!shownKpi.ContainsKey(tag)) shownKpi[tag] = value.Value;
                }
                var tile = kpis[tag];
                var series = new List<float>();
                for (int i = from; i < state.Telemetry.Count; i++)
                {
                    var v = state.Telemetry[i].Tag(tag);
                    if (v != null) series.Add((float)v.Value);
                }
                tile.spark.SetValues(series);
                tile.spark.SetColor(tag == "FILTER_DP" ? ToneColor(SiteModel.FilterTone(value)) : new Color(0.2f, 0.55f, 0.93f));
            }

            foreach (var id in SiteModel.Order)
            {
                if (!views.TryGetValue(id, out var view)) continue;
                var row = rows[id];
                row.row.Q<Label>("name").text = view.Label;
                row.status.text = view.Values.Count > 0 ? view.Values[0].Value : view.Status;
                SetDotTone(row.dot, view.Tone);
                var pin = pins[id];
                pin.pin.Q<Label>("name").text = view.Label;
                pin.value.text = view.Values.Count > 0 ? view.Values[0].Value : "";
                SetDotTone(pin.dot, view.Tone);
            }

            RenderHealth(state);
            RenderAlarm(state.LatestHealth);
            RenderRecommendations(state);
            RenderDetail();
        }

        static Color ToneColor(Tone tone) => SiteModel.ToneColor(tone);

        static void SetDotTone(VisualElement dot, Tone tone)
        {
            dot.EnableInClassList("tone-ok", tone == Tone.Nominal);
            dot.EnableInClassList("tone-watch", tone == Tone.Watch);
            dot.EnableInClassList("tone-alert", tone == Tone.Alert);
        }

        void RenderHealth(TwinState state)
        {
            var health = state.LatestHealth;
            healthPanel.style.display = health == null ? DisplayStyle.None : DisplayStyle.Flex;
            if (health == null) return;
            const float lo = -0.05f, hi = 0.01f; // track range: −5 % … +1 %
            float Pos(double v) => Mathf.Clamp01(((float)v - lo) / (hi - lo)) * 100f;
            int from = Math.Max(0, state.Health.Count - 160);
            foreach (var kv in healthRows)
            {
                double mean = health.MeanOf(kv.Key), std = health.StdOf(kv.Key);
                var tone = SiteModel.HealthTone(mean);
                var row = kv.Value;
                row.value.text = SiteModel.Percent(mean);
                row.value.EnableInClassList("text-watch", tone == Tone.Watch);
                row.value.EnableInClassList("text-alert", tone == Tone.Alert);
                row.band.style.left = Length.Percent(Pos(mean - 2 * std));
                row.band.style.width = Length.Percent(Mathf.Max(1f, Pos(mean + 2 * std) - Pos(mean - 2 * std)));
                row.zero.style.left = Length.Percent(Pos(0));
                row.marker.style.left = Length.Percent(Pos(mean));
                SetDotTone(row.marker, tone);
                var series = new List<float>();
                for (int i = from; i < state.Health.Count; i++) series.Add((float)(state.Health[i].MeanOf(kv.Key) * 100.0));
                row.spark.SetValues(series);
                row.spark.SetColor(tone == Tone.Nominal ? new Color(0.2f, 0.55f, 0.93f) : ToneColor(tone));
                string excluded = health.Excluded.Count > 0 ? $" · excluding {string.Join(", ", health.Excluded)}" : "";
                row.note.text = $"±{SiteModel.Number(2 * std * 100, 2)} % (2σ) relative to {health.Reference}{excluded}";
            }
        }

        void RenderAlarm(Health health)
        {
            var alarm = health?.Alarm;
            alarmPanel.style.display = alarm == null ? DisplayStyle.None : DisplayStyle.Flex;
            if (alarm == null) return;
            string bias = alarm.Bias != null ? $" Estimated bias {SiteModel.Number(alarm.Bias.Value, 2)}." : "";
            alarmText.text = $"The twin's residual check points at {alarm.Suspect ?? "a sensor"} (statistic {SiteModel.Number(alarm.Statistic, 1)}).{bias} " +
                             "Health is estimated without it until the sensor is checked.";
        }

        void RenderRecommendations(TwinState state)
        {
            var recent = state.Recommendations.Take(4).ToList();
            string signature = string.Join("|", recent.Select(r => $"{r.Id}:{r.Status}:{pending.Contains(r.Id)}")) + (replay ? "R" : "L") + (state.LastAck?.Reason ?? "");
            if (signature == renderedRecs) return;
            renderedRecs = signature;
            recsList.Clear();
            if (recent.Count == 0)
            {
                Text(recsList, "No recommendation yet. The advisor proposes a wash or a filter change when it pays.", "empty").style.whiteSpace = WhiteSpace.Normal;
                return;
            }
            bool first = true;
            foreach (var rec in recent)
            {
                var item = Box(recsList, "rec");
                if (first) item.AddToClassList("first");
                first = false;
                var head = Box(item, "rec-head");
                Text(head, rec.Title, "rec-title");
                Text(head, $"#{rec.Id} · {SiteModel.Pretty(rec.Status)}", "rec-status");
                Text(item, rec.Justification, "rec-why");
                if (rec.Status == "open")
                {
                    var actions = Box(item, "rec-actions");
                    bool busy = pending.Contains(rec.Id);
                    var approve = MakeButton(actions, busy ? "Sending…" : "Approve", () => Decide(rec.Id, true), "btn", "primary");
                    var reject = MakeButton(actions, "Reject", () => Decide(rec.Id, false), "btn");
                    approve.SetEnabled(!busy && !replay);
                    reject.SetEnabled(!busy && !replay);
                    if (replay) approve.tooltip = reject.tooltip = "Replay mode: decisions need the live twin.";
                }
            }
            if (state.LastAck != null)
            {
                var ack = state.LastAck;
                Text(recsList, $"Simulator {(ack.Accepted ? "accepted" : "refused")} {SiteModel.Pretty(ack.Command)}{(string.IsNullOrEmpty(ack.Reason) ? "" : ": " + ack.Reason)}", "faint")
                    .style.whiteSpace = WhiteSpace.Normal;
            }
        }

        void Decide(int id, bool approve)
        {
            string name = nameField.value.Trim();
            if (name.Length == 0)
            {
                Toast("Add your name under “Decided by” first.", false);
                nameField.Focus();
                return;
            }
            pending.Add(id);
            renderedRecs = "";
            Decision?.Invoke(id, approve, name);
        }

        public void DecisionDone(int id, bool ok, string message)
        {
            pending.Remove(id);
            renderedRecs = "";
            Toast(message, ok);
        }

        // ------------------------------------------------------------------ selection and detail

        public void Select(string id)
        {
            selected = id;
            foreach (var kv in rows) kv.Value.row.EnableInClassList("selected", kv.Key == id);
            foreach (var kv in pins) kv.Value.pin.EnableInClassList("selected", kv.Key == id);
            detail.AddToClassList("enter");
            RenderDetail();
            detail.schedule.Execute(() => detail.RemoveFromClassList("enter")).StartingIn(20);
        }

        void RenderDetail()
        {
            if (detail == null) return;
            detailBody.Clear();
            var close = detail.Q<Button>("close");
            if (selected != null && views.TryGetValue(selected, out var view))
            {
                close.style.display = DisplayStyle.Flex;
                detailTitle.text = view.Label;
                detailRole.text = view.Role;
                detailStatus.text = view.Status;
                SetDotTone(detailDot, view.Tone);
                foreach (var value in view.Values)
                {
                    var kv = Box(detailBody, "kv");
                    Text(kv, value.Label, "kv-label");
                    Text(kv, value.Value, "kv-value");
                }
                return;
            }
            close.style.display = DisplayStyle.None;
            detailTitle.text = "Onshore worksite";
            detailRole.text = "Single-shaft gas turbine plant in a hot inland desert (simulated). Click any equipment, a label or a row on the left to inspect it.";
            int watch = views.Values.Count(v => v.Tone == Tone.Watch), alert = views.Values.Count(v => v.Tone == Tone.Alert);
            detailStatus.text = alert > 0 ? $"{alert} asset(s) strongly degraded" : watch > 0 ? $"{watch} asset(s) degrading" : "All assets within display band";
            SetDotTone(detailDot, alert > 0 ? Tone.Alert : watch > 0 ? Tone.Watch : Tone.Nominal);
        }

        // ------------------------------------------------------------------ toasts

        public void Toast(string message, bool ok)
        {
            var toast = Text(toasts, message, "toast", ok ? "ok" : "bad", "enter");
            toast.schedule.Execute(() => toast.RemoveFromClassList("enter")).StartingIn(20);
            toast.schedule.Execute(() => toast.AddToClassList("enter")).StartingIn(4200);
            toast.schedule.Execute(() => toast.RemoveFromHierarchy()).StartingIn(4600);
            while (toasts.childCount > 3) toasts.RemoveAt(0);
        }

        // ------------------------------------------------------------------ per frame

        public Camera viewCamera;
        public SiteBinder binder;

        void Update()
        {
            float dt = Time.unscaledDeltaTime;
            fps = Mathf.Lerp(fps, 1f / Mathf.Max(dt, 1e-4f), 0.05f);
            frameMs = Mathf.Lerp(frameMs, dt * 1000f, 0.05f);
            if (perfLabel != null && SettingsOpen) perfLabel.text = $"{fps:0} fps · {frameMs:0.0} ms per frame";

            // Numbers glide to new values instead of jumping.
            float k = 1f - Mathf.Exp(-dt * 6f);
            foreach (var (tag, _, _, digits) in SiteModel.Kpis)
            {
                if (!targetKpi.TryGetValue(tag, out var target)) continue;
                double shown = shownKpi[tag] + (target - shownKpi[tag]) * k;
                if (Math.Abs(shown - target) < Math.Pow(10, -digits - 1)) shown = target;
                shownKpi[tag] = shown;
                kpis[tag].value.text = SiteModel.Number(shown, digits);
                kpis[tag].value.EnableInClassList("text-watch", tag == "FILTER_DP" && SiteModel.FilterTone(target) == Tone.Watch);
                kpis[tag].value.EnableInClassList("text-alert", tag == "FILTER_DP" && SiteModel.FilterTone(target) == Tone.Alert);
            }
        }

        void LateUpdate()
        {
            if (viewCamera == null || binder == null || labels?.panel == null) return;
            var camPos = viewCamera.transform.position;
            foreach (var kv in pins)
            {
                var pin = kv.Value.pin;
                if (!binder.Assets.TryGetValue(kv.Key, out var asset)) { pin.AddToClassList("hidden"); continue; }
                var viewport = viewCamera.WorldToViewportPoint(asset.Anchor);
                bool visible = viewport.z > 0f && viewport.x > -0.05f && viewport.x < 1.05f && viewport.y > -0.05f && viewport.y < 1.05f;
                pin.EnableInClassList("hidden", !visible);
                if (!visible) continue;
                var p = RuntimePanelUtils.CameraTransformWorldToPanel(labels.panel, asset.Anchor, viewCamera);
                pin.style.left = Mathf.Round(p.x);
                pin.style.top = Mathf.Round(p.y);
                float distance = Vector3.Distance(camPos, asset.Anchor);
                bool far = distance > 220f && kv.Key != selected;
                // From far away the assets crowd together: show only the ones that need attention, and the selection.
                bool crowded = distance > 330f && kv.Key != selected && views.TryGetValue(kv.Key, out var v) && v.Tone == Tone.Nominal;
                pin.EnableInClassList("hidden", crowded);
                pin.EnableInClassList("far", far);
                kv.Value.value.style.display = far ? DisplayStyle.None : DisplayStyle.Flex;
            }
        }
    }
}
