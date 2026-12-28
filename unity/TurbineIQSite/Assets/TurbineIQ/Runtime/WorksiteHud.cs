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
        public event Action<string> RecordingChanged;
        public event Action<bool, float> SunChanged;      // follow twin clock, fixed hour
        public event Action<bool> TourChanged;
        public event Action<bool> QualityChanged;         // true = high
        public event Action<bool> WalkChanged;            // true = walk the site as the field operator
        public event Action<string> Operated;             // asset id whose command was just approved from its inspector
        public event Action<bool> ExplodeChanged;         // exploded view of the machine inside the package
        public event Action<bool> GasPathChanged;         // gas path animation on or off
        public event Action<string, double?, string> UnitCommand; // "base_load", "load_setpoint", "offline_wash" or "filter_change", MW, decided by (after confirmation)
        public event Action<string, string, string> OrderAction;  // "create" with a job kind, "approve" or "cancel" with an order id; decided by (after confirmation)

        UIDocument document;
        VisualElement root, labels, toasts, scrim;
        VisualElement gridBanner;
        Label gridBannerTitle, gridBannerText;
        GridEvent bannerEvent;    // the grid event on the banner, so a toast marks its end
        VisualElement topbar, kpiRow, assetList, side, bottom; // panels that world labels must not cover
        Label linkChip, unitChip, timeChip, sunChip, assetIdLabel, perfLabel, hint, promptName;
        VisualElement prompt;
        Button walkButton;
        bool walking;
        VisualElement linkDot, unitDot;
        readonly Dictionary<string, (Label value, Label unit, Sparkline spark)> kpis = new Dictionary<string, (Label, Label, Sparkline)>();
        readonly Dictionary<string, double> shownKpi = new Dictionary<string, double>();
        readonly Dictionary<string, double> targetKpi = new Dictionary<string, double>();
        readonly Dictionary<string, (VisualElement row, VisualElement dot, Label status)> rows = new Dictionary<string, (VisualElement, VisualElement, Label)>();
        readonly Dictionary<string, (VisualElement pin, VisualElement dot, Label value)> pins = new Dictionary<string, (VisualElement, VisualElement, Label)>();
        VisualElement detailOps;
        VisualElement machinePanel;
        Button explodeButton, gasPathButton;
        readonly Dictionary<string, Label> gasStations = new Dictionary<string, Label>();
        bool machineOpen, exploded, gasPathOn;
        // Unit control (control room): base load or a load set point, confirmed, then sent with the person's name.
        public const string ControlRoomId = "control_room";
        public const double MinSetPointMw = 22.0, MaxSetPointMw = 60.0;
        VisualElement unitPanel, unitConfirm, unitLog;
        Label unitNow, unitDispatch, unitConfirmText;
        TextField unitName, setPointField;
        Button baseLoadButton, setLoadButton;
        // Work order board (control room), and the same order in the inspector of the equipment it is for.
        VisualElement ordersPanel, ordersCrews, ordersList;
        string renderedOrders = "";
        string orderConfirm;      // "action:target" waiting for Confirm or Back, if any
        string confirmName;       // the name in the open confirmation, so what is sent is what was shown
        bool orderPending;
        string confirmCommand, unitConfirmName;
        double? confirmMw;
        bool unitPending;
        string ownCallConfirm;   // the offline wash or filter change waiting for Confirm or Cancel, if any
        string ownCallName;      // under this name
        string renderedUnitLog = "";
        TwinState lastState;
        // Training mode (a training API): banner, notices, cost of waiting and the debrief. Hidden on the live twin.
        VisualElement trainingPanel, trainingNotices, trainingDebrief, trainingAdvice;
        Label trainingTitle, trainingMeta, trainingClock, trainingBriefing, trainingMarket, trainingPending;
        string renderedTraining = "";
        int toastedNotices = -1;
        string toastedSession;
        string renderedOps = "";
        ScrollView sideScroll;
        string revealedCostFor;  // the selection whose cost of waiting was last scrolled into view
        VisualElement detail, detailBody, healthPanel, alarmPanel, recsPanel, recsList;
        Label detailTitle, detailRole, detailStatus, alarmText;
        VisualElement detailDot;
        TextField nameField, apiField;
        Button modeLive, modeReplay, recordGrid, recordFouling, sunFixed, sunTwin, qualityHigh, qualityBalanced;
        Slider hourSlider;
        Label hourValue;
        readonly Dictionary<string, (Label value, VisualElement band, VisualElement marker, VisualElement zero, Sparkline spark, Label note)> healthRows =
            new Dictionary<string, (Label, VisualElement, VisualElement, VisualElement, Sparkline, Label)>();

        string selected;
        Dictionary<string, SiteAssetView> views = new Dictionary<string, SiteAssetView>();
        readonly HashSet<int> pending = new HashSet<int>();
        bool replay;
        LinkStatus linkStatus;
        /// <summary>The readings on screen are current, or a recording is playing.</summary>
        bool live;
        float fps = 60f, frameMs = 16f;
        string renderedRecs = "";

        public bool SettingsOpen => scrim != null && !scrim.ClassListContains("closed");

        /// <summary>True while a text field has the keyboard, so typing a name doesn't move the camera or the operator.</summary>
        public bool Typing
        {
            get
            {
                var focused = root?.panel?.focusController?.focusedElement as VisualElement;
                return focused != null && (focused is TextField || focused.GetFirstAncestorOfType<TextField>() != null);
            }
        }

        /// <summary>Gives the keyboard back to the camera or the operator.</summary>
        public void StopTyping()
        {
            if (Typing) (root.panel.focusController.focusedElement as VisualElement)?.Blur();
        }

        /// <summary>
        /// Unity also reads W, A, S, D and the arrow keys as "go to the next control", so the first step after a click on
        /// the site put the keyboard back in a name field. Here they only move the camera or the operator. Tab still goes
        /// from control to control, and the settings window keeps its arrow keys.
        /// </summary>
        void KeepMoveKeys(NavigationMoveEvent e)
        {
            bool moveKey = e.direction == NavigationMoveEvent.Direction.Left || e.direction == NavigationMoveEvent.Direction.Right
                || e.direction == NavigationMoveEvent.Direction.Up || e.direction == NavigationMoveEvent.Direction.Down;
            if (!moveKey || SettingsOpen) return;
            e.StopPropagation();
#if UNITY_2023_2_OR_NEWER
            root?.panel?.focusController.IgnoreEvent(e);
#else
            e.PreventDefault();
#endif
        }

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
            // On the panel's own root: with nothing focused, Unity sends these events there and not to the document.
            (shell.panel?.visualTree ?? shell).RegisterCallback<NavigationMoveEvent>(KeepMoveKeys, TrickleDown.TrickleDown);

            labels = Box(root, "labels");
            labels.pickingMode = PickingMode.Ignore;

            // Top bar
            var top = topbar = Box(root, "panel", "topbar");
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
            walkButton = MakeButton(chips, "Walk", () => WalkChanged?.Invoke(!walking), "icon-button", "walk-button");
            walkButton.tooltip = "Walk the site as the field operator (V)";
            var tour = MakeButton(chips, "Tour", () => TourChanged?.Invoke(true), "icon-button");
            tour.tooltip = "Tour the site (T)";
            var frame = MakeButton(chips, "Frame", () => FrameAll?.Invoke(), "icon-button");
            frame.tooltip = "Frame the whole site (F)";
            var gear = MakeButton(chips, "Settings", ToggleSettings, "icon-button");
            gear.tooltip = "Settings";

            // Grid event banner, between the KPI tiles and the right column. A click opens the switchyard.
            gridBanner = Box(root, "panel", "grid-banner");
            gridBannerTitle = Text(gridBanner, "", "grid-banner-title");
            gridBannerText = Text(gridBanner, "", "grid-banner-text");
            gridBanner.RegisterCallback<ClickEvent>(_ => AssetChosen?.Invoke(SiteModel.Switchyard));
            gridBanner.style.display = DisplayStyle.None;

            // Left column: KPI tiles, then the asset list under them (laid out together so they never overlap).
            var left = Box(root, "left");
            left.pickingMode = PickingMode.Ignore;
            kpiRow = Box(left, "kpis");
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
            var list = assetList = Box(left, "panel", "assets");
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
            side = Box(root, "side");
            side.pickingMode = PickingMode.Ignore;
            var scroll = Add(side, new ScrollView(ScrollViewMode.Vertical), "side-scroll");
            sideScroll = scroll;
            // A slim scrollbar appears only when the column is taller than the screen, so it's clear there is more below.
            scroll.verticalScrollerVisibility = ScrollerVisibility.Auto;
            scroll.horizontalScrollerVisibility = ScrollerVisibility.Hidden;
            // Empty space in the column passes clicks to the scene; wheel events over the panels still bubble to the scroll view.
            scroll.pickingMode = PickingMode.Ignore;
            scroll.contentViewport.pickingMode = PickingMode.Ignore;
            scroll.contentContainer.pickingMode = PickingMode.Ignore;
            var column = scroll.contentContainer;

            BuildTrainingPanel(column);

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
            detailOps = Box(detail, "detail-ops");

            // Inside the package: exploded view, gas path and the measurements that drive its colours.
            machinePanel = Box(column, "panel", "machine");
            Text(machinePanel, "INSIDE THE MACHINE", "panel-title");
            var toggles = Box(machinePanel, "segmented");
            explodeButton = MakeButton(toggles, "Exploded view", () => ExplodeChanged?.Invoke(!exploded), "segment", "first");
            explodeButton.tooltip = "Slide the sections apart and lift the casings off the rotor (X)";
            gasPathButton = MakeButton(toggles, "Gas path", () => GasPathChanged?.Invoke(!gasPathOn), "segment", "last");
            gasPathButton.tooltip = "Show the air and gas flowing through the machine (G)";
            var gradient = Box(machinePanel, "gas-legend");
            foreach (var (stop, label) in new[] { ("gas-cool", "Inlet air"), ("gas-warm", "Compressed"), ("gas-flame", "Burning"), ("gas-hot", "Exhaust") })
            {
                var item = Box(gradient, "gas-legend-item");
                Box(item, "gas-swatch", stop);
                Text(item, label, "gas-legend-label");
            }
            foreach (var (key, label) in new[] { ("CTIM", "Inlet air (CTIM)"), ("CTD", "Compressor discharge (CTD)"), ("CPD", "Discharge pressure (CPD)"), ("FUEL_FLOW", "Fuel flow"), ("TTXM", "Exhaust (TTXM)") })
            {
                var kv = Box(machinePanel, "kv");
                Text(kv, label, "kv-label");
                gasStations[key] = Text(kv, "—", "kv-value");
            }
            Text(machinePanel, "Colours follow the measured temperatures. Firing temperature is not measured, so the combustor glow scales with fuel flow. " +
                "Flow speed scales with discharge pressure and is slowed far below the real gas velocity; rotor spin is illustrative, not shaft speed.", "settings-help");
            machinePanel.style.display = DisplayStyle.None;

            BuildUnitPanel(column);
            BuildOrdersPanel(column);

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
            nameField = Add(recsPanel, NewNameField(), "name-field");
            nameField.RegisterValueChangedCallback(e =>
            {
                PlayerPrefs.SetString("turbineiq.decidedBy", e.newValue.Trim());
                unitName?.SetValueWithoutNotify(e.newValue);
            });
            recsList = Box(recsPanel);

            // Bottom
            // Bottom left, stacked, so the right column can run the full height without meeting it.
            bottom = Box(root, "bottom");
            bottom.pickingMode = PickingMode.Ignore;
            Text(bottom, "Generic, simplified onshore layout. Proportions are class estimates from public photos, not a site or OEM drawing. Commands reach the plant simulator only.", "panel", "note");
            hint = Text(bottom, OrbitHint, "panel", "hint");

            // Walk mode: what E does with the equipment in reach.
            prompt = Box(root, "panel", "prompt", "hidden");
            prompt.pickingMode = PickingMode.Ignore;
            Text(prompt, "E", "key");
            Text(prompt, "Inspect", "prompt-verb");
            promptName = Text(prompt, "", "prompt-name");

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
            var connect = MakeButton(inline, "Connect", () => ApiChanged?.Invoke(apiField.value.Trim()), "btn", "primary");
            connect.SetEnabled(TwinLink.LiveSupported);
            Text(api, "The TurbineIQ API with the live bridge on (TURBINEIQ_LIVE=1). Without it, the HUD replays a recorded stream.", "settings-help");

            var source = Box(card, "settings-row");
            Text(source, "Data", "field-label");
            var seg = Box(source, "segmented");
            modeLive = MakeButton(seg, "Live twin", () => ModeChanged?.Invoke(LinkMode.Live), "segment", "first");
            modeReplay = MakeButton(seg, "Recorded replay", () => ModeChanged?.Invoke(LinkMode.Replay), "segment", "last");
            if (!TwinLink.LiveSupported)
            {
                // Web build: no live link from a browser page, so the API settings are shown read-only with why.
                modeLive.SetEnabled(false);
                apiField.SetEnabled(false);
                Text(source, "The web version plays a recorded stream of the twin. Live data and approvals run in the Windows app.", "settings-help");
            }

            var recording = Box(card, "settings-row");
            Text(recording, "Recording", "field-label");
            var recordSeg = Box(recording, "segmented");
            recordGrid = MakeButton(recordSeg, "Line outage and wash", () => RecordingChanged?.Invoke(TwinLink.GridRecording), "segment", "first");
            recordFouling = MakeButton(recordSeg, "Six weeks of fouling", () => RecordingChanged?.Invoke(TwinLink.FoulingRecording), "segment", "last");
            Text(recording, "The six-week recording has no grid readings, work orders or crews.", "settings-help");

            var sun = Box(card, "settings-row");
            var sunHead = Box(sun, "settings-head");
            Text(sunHead, "Sun", "field-label");
            hourValue = Text(sunHead, "", "field-label", "field-value");
            var sunSeg = Box(sun, "segmented");
            sunFixed = MakeButton(sunSeg, "Fixed time", () => SetSun(false), "segment", "first");
            sunTwin = MakeButton(sunSeg, "Twin clock", () => SetSun(true), "segment", "last");
            hourSlider = Add(sun, new Slider(5f, 20f) { value = PlayerPrefs.GetFloat("turbineiq.sunHour", 16.6f) });
            hourSlider.RegisterValueChangedCallback(e =>
            {
                PlayerPrefs.SetFloat("turbineiq.sunHour", e.newValue);
                ShowHour(e.newValue);
                SunChanged?.Invoke(false, e.newValue);
            });
            ShowHour(hourSlider.value);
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

        void ShowHour(float hour)
        {
            int h = Mathf.FloorToInt(hour), m = Mathf.FloorToInt((hour - h) * 60f);
            hourValue.text = $"{h:00}:{m:00} solar";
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
            hourValue.style.opacity = follow ? 0.4f : 1f;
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

        public void SetLink(LinkStatus status, LinkMode mode, string recording, string error)
        {
            replay = mode == LinkMode.Replay;
            linkStatus = status;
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
            recordGrid.EnableInClassList("on", recording == TwinLink.GridRecording);
            recordFouling.EnableInClassList("on", recording == TwinLink.FoulingRecording);
            renderedRecs = ""; // decision buttons depend on the mode
        }

        static void SetTone(VisualElement chip, string tone)
        {
            foreach (var t in new[] { "ok", "watch", "alert", "info" }) chip.EnableInClassList(t, t == tone);
        }

        public void SetSunLabel(string text) => sunChip.text = text;

        const string OrbitHint = "Drag to orbit · Right-drag to pan · Scroll to zoom · Click equipment to inspect · F frame · T tour · V walk";
        const string MachineHint = " · X exploded view · G gas path";

        /// <summary>Shows the machine panel while the package is open.</summary>
        public void SetMachineOpen(bool open)
        {
            machineOpen = open;
            if (machinePanel != null) machinePanel.style.display = open ? DisplayStyle.Flex : DisplayStyle.None;
            if (hint != null) hint.text = (walking ? WalkHint : OrbitHint) + (open ? MachineHint : "");
        }

        public void SetMachineOptions(bool explodedOn, bool gasPath)
        {
            exploded = explodedOn;
            gasPathOn = gasPath;
            explodeButton?.EnableInClassList("on", explodedOn);
            gasPathButton?.EnableInClassList("on", gasPath);
        }
        const string WalkHint = "WASD move · Shift run · Drag to look · Scroll camera distance · E inspect · V back to the site view";

        public void SetWalkMode(bool on)
        {
            walking = on;
            walkButton.text = on ? "Site view" : "Walk";
            walkButton.EnableInClassList("on", on);
            hint.text = (on ? WalkHint : OrbitHint) + (machineOpen ? MachineHint : "");
            if (!on) SetPrompt(null);
        }

        string promptId;

        /// <summary>Shows "E Inspect <asset>" for the equipment in reach while walking; null hides it.</summary>
        public void SetPrompt(string id)
        {
            if (id == promptId) return;
            promptId = id;
            prompt.EnableInClassList("hidden", id == null);
            if (id != null) promptName.text = views.TryGetValue(id, out var view) ? view.Label : id;
        }

        // ------------------------------------------------------------------ render twin state

        public void Render(TwinState state, Dictionary<string, SiteAssetView> latestViews, bool streamOpen)
        {
            views = latestViews;
            var latest = state.Latest;
            live = streamOpen && latest != null;
            assetIdLabel.text = $"{state.AssetId} · onshore worksite";
            if (linkStatus == LinkStatus.Open && state.HasSnapshot)
            {
                // The stream can be open while the API has lost the plant simulator: then nothing here is live.
                linkChip.text = state.BusConnected ? "Live stream" : "No plant data";
                SetTone(linkChip.parent, state.BusConnected ? "ok" : "alert");
            }

            bool running = SiteModel.IsRunning(latest);
            unitChip.text = latest == null ? "No sample yet" : running ? "Unit running" : $"Unit {SiteModel.Pretty(latest.Status)}";
            SetTone(unitChip.parent, !live ? "" : running ? "ok" : "watch");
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
                else if (targetKpi.Remove(tag))
                {
                    // Not measured now (the unit is off line): a dash, not the last value.
                    shownKpi.Remove(tag);
                    kpis[tag].value.text = "—";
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
                // Before the first reading the values are only bands and placeholders.
                bool hasValue = latest != null && view.Values.Count > 0;
                row.status.text = hasValue ? view.Values[0].Value : view.Status;
                SetDotTone(row.dot, view.Tone);
                var pin = pins[id];
                pin.pin.Q<Label>("name").text = view.Label;
                pin.value.text = hasValue ? view.Values[0].Value : "";
                SetDotTone(pin.dot, view.Tone);
            }

            foreach (var kv in gasStations)
            {
                var value = latest?.Tag(kv.Key);
                string unit = kv.Key == "CPD" ? "bar a" : kv.Key == "FUEL_FLOW" ? "kg/s" : "°C";
                int digits = kv.Key == "CPD" ? 2 : kv.Key == "FUEL_FLOW" ? 3 : 1;
                kv.Value.text = value != null ? $"{SiteModel.Number(value.Value, digits)} {unit}" : "—";
            }

            RenderGridBanner(state);
            RenderHealth(state);
            RenderAlarm(state.LatestHealth);
            RenderRecommendations(state);
            RenderUnit(state);
            RenderOrders(state);
            RenderTraining(state.Training);
            lastState = state;
            RenderDetail();
            RenderOps();
        }

        /// <summary>
        /// In the inspector of equipment the advisor can act on (compressor: offline wash; inlet and filter house:
        /// filter change), the open recommendation with Approve and Reject, and the same command on the operator's own
        /// call. Commands reach the plant simulator only.
        /// </summary>
        void RenderOps()
        {
            if (detailOps == null) return;
            var kind = SiteModel.CommandFor(selected);
            var recs = lastState?.Recommendations;
            Recommendation rec = null;
            if (kind != null && recs != null)
                foreach (var r in recs) if (r.Kind == kind && r.Status == "open") { rec = r; break; }
            if (kind != ownCallConfirm) ownCallConfirm = null;
            var cost = kind == null ? null : kind == "offline_wash" ? lastState?.Training?.Wash : lastState?.Training?.Filter;
            string costKey = cost == null ? "" : $"{cost.RateUsdH:0}|{cost.SinceLastUsd:0}|{cost.ActionUsd:0}";
            var order = kind == null ? null : lastState?.OpenOrder(kind);
            string signature = $"{OrderKey(order)}|{selected}|{kind}|{rec?.Id}|{(rec != null && pending.Contains(rec.Id))}|{replay}|{ownCallConfirm}|{unitPending}|{lastState?.Latest?.Status}|{SiteModel.BreakerClosed(lastState?.Latest, "LINE_BKR")}|{costKey}";
            if (signature == renderedOps) return;
            renderedOps = signature;
            detailOps.Clear();
            detailOps.style.display = kind == null ? DisplayStyle.None : DisplayStyle.Flex;
            if (kind == null) { revealedCostFor = null; return; }
            string title = kind == "offline_wash" ? "Offline compressor wash" : "Inlet filter change";
            Text(detailOps, "OPERATE", "panel-title");
            if (cost != null) RenderWaitingCost(kind, cost);
            // An open order carries the recommendation it came from: one place to approve it, not two.
            if (order != null)
                RenderOrder(detailOps, order, true);
            else if (rec == null)
                Text(detailOps, $"No {title.ToLowerInvariant()} proposed right now. The advisor proposes one when it pays.", "faint").style.whiteSpace = WhiteSpace.Normal;
            else
                RenderRecommendationOps(rec);
            if (order == null || order.Waiting) RenderOwnCall(kind);
            Text(detailOps, "Goes to the plant simulator only, recorded with your name.", "faint").style.whiteSpace = WhiteSpace.Normal;
        }

        /// <summary>Training only: what waiting costs on this track now and since the last action, against the cost of acting.</summary>
        void RenderWaitingCost(string kind, WaitingCost cost)
        {
            var box = Box(detailOps, "rec", "first", "waiting");
            Text(box, "Cost of waiting", "rec-title");
            string track = kind == "offline_wash" ? "compressor fouling" : "inlet filter pressure drop";
            Text(box, $"Lost margin from {track}: {Usd(cost.RateUsdH)}/h now, {Usd(cost.SinceLastUsd)} since the last " +
                (kind == "offline_wash" ? "wash" : "filter change") + $". Acting costs about {Usd(cost.ActionUsd)} including the outage.", "rec-why");
            Text(box, "The twin's own figures with placeholder prices. The decision is yours.", "faint").style.whiteSpace = WhiteSpace.Normal;
            // On a new selection, bring the cost into view once (the inspector above it can fill the screen);
            // later updates leave the trainee's scroll position alone.
            if (revealedCostFor != selected)
            {
                revealedCostFor = selected;
                box.schedule.Execute(() => sideScroll?.ScrollTo(box)).ExecuteLater(50);
            }
        }

        static string Usd(double value) => value.ToString("N0", System.Globalization.CultureInfo.InvariantCulture) + " USD";

        static string Hours(double value)
        {
            int whole = (int)Math.Floor(value);
            int minutes = (int)Math.Round((value - whole) * 60);
            if (minutes == 60) { whole++; minutes = 0; }
            return minutes == 0 ? $"{whole} h" : $"{whole} h {minutes:00}";
        }

        // ------------------------------------------------------------------ training

        void BuildTrainingPanel(VisualElement column)
        {
            trainingPanel = Box(column, "panel", "training");
            Text(trainingPanel, "TRAINING · SIMULATOR ONLY", "panel-title");
            trainingTitle = Text(trainingPanel, "", "training-title");
            trainingMeta = Text(trainingPanel, "", "training-meta");
            trainingClock = Text(trainingPanel, "", "training-clock");
            trainingBriefing = Text(trainingPanel, "", "rec-why");
            trainingMarket = Text(trainingPanel, "", "training-market");
            trainingNotices = Box(trainingPanel, "training-notices");
            trainingAdvice = Box(trainingPanel, "training-notices");
            trainingPending = Text(trainingPanel, "Session ended. Computing the debrief…", "faint");
            trainingPending.style.whiteSpace = WhiteSpace.Normal;
            trainingDebrief = Box(trainingPanel, "training-debrief");
            trainingPanel.style.display = DisplayStyle.None;
        }

        void RenderTraining(TrainingView t)
        {
            if (trainingPanel == null) return;
            trainingPanel.style.display = t == null ? DisplayStyle.None : DisplayStyle.Flex;
            if (t == null) return;

            // New notices also pop up as toasts (not the ones already there when the player joined).
            if (toastedSession != t.SessionId) { toastedSession = t.SessionId; toastedNotices = t.Notices.Count; }
            for (int i = Math.Max(0, toastedNotices); i < t.Notices.Count; i++) Toast(t.Notices[i].Text, t.Notices[i].Kind != "trip");
            toastedNotices = t.Notices.Count;

            trainingTitle.text = t.Title;
            string state = t.Ended ? "ended" : t.Paused ? "paused by the instructor" : "running";
            trainingMeta.text = $"Trainee {t.Trainee} · {state} · {SiteModel.Number(t.Speed, 0)}× speed";
            trainingClock.text = $"{t.SimTime:dd MMM HH:mm} sim · {Hours(t.ElapsedH)} in · {Hours(t.RemainingH)} left";
            trainingPanel.EnableInClassList("paused", t.Paused);
            trainingBriefing.text = t.Briefing;
            trainingBriefing.style.display = t.HasDebrief ? DisplayStyle.None : DisplayStyle.Flex;
            var market = new List<string>();
            if (t.DispatchMw != null) market.Add($"Dispatcher asks for {SiteModel.Number(t.DispatchMw.Value, 0)} MW");
            if (Math.Abs(t.PriceMultiplier - 1.0) > 1e-6) market.Add($"Power price {SiteModel.Number(t.PriceMultiplier, 1)}× normal");
            trainingMarket.text = string.Join(" · ", market);
            trainingMarket.style.display = market.Count > 0 ? DisplayStyle.Flex : DisplayStyle.None;
            trainingPending.text = t.DebriefFailed ? "Session ended. The debrief could not be computed; the instructor has the reason." : "Session ended. Computing the debrief…";
            trainingPending.style.display = t.DebriefPending || t.DebriefFailed ? DisplayStyle.Flex : DisplayStyle.None;

            string signature = $"{t.SessionId}|{t.Notices.Count}|{t.Advice.Count}|{t.HasDebrief}";
            if (signature == renderedTraining) return;
            renderedTraining = signature;

            trainingNotices.Clear();
            if (t.Notices.Count > 0 && !t.HasDebrief)
            {
                Text(trainingNotices, "NOTICES", "panel-title");
                for (int i = t.Notices.Count - 1, shown = 0; i >= 0 && shown < 4; i--, shown++)
                {
                    var n = t.Notices[i];
                    var row = Box(trainingNotices, "notice-row", n.Kind == "trip" ? "trip" : n.Source);
                    Text(row, Hours(n.AtH), "notice-hour");
                    Text(row, n.Text, "notice-text");
                }
            }
            trainingAdvice.Clear();
            if (t.AdvisorShown && t.Advice.Count > 0 && !t.HasDebrief)
            {
                Text(trainingAdvice, "TWIN'S ADVICE", "panel-title");
                var a = t.Advice[t.Advice.Count - 1];
                var row = Box(trainingAdvice, "notice-row", "advisor");
                Text(row, Hours(a.AtH), "notice-hour");
                Text(row, a.Text, "notice-text");
            }

            trainingDebrief.Clear();
            if (!t.HasDebrief) return;
            Text(trainingDebrief, "DEBRIEF", "panel-title");
            Text(trainingDebrief, t.Verdict, "training-verdict");
            Text(trainingDebrief, t.TeachingPoint, "rec-why");
            if (t.EndedEarlyH != null)
                Text(trainingDebrief, $"Ended early, after {Hours(t.EndedEarlyH.Value)} of {Hours(t.DurationH)}. Every run below stops at that hour.", "faint").style.whiteSpace = WhiteSpace.Normal;
            foreach (var r in t.Debrief)
            {
                var row = Box(trainingDebrief, "debrief-row", r.Key == "trainee" ? "mine" : "ref");
                var head = Box(row, "kv");
                Text(head, r.Key == "trainee" ? "You" : r.Label, "kv-label");
                Text(head, Usd(r.TotalUsd) + (r.DeltaUsd != null ? $"  ({(r.DeltaUsd.Value >= 0 ? "+" : "-")}{Usd(Math.Abs(r.DeltaUsd.Value))} you)" : ""), "kv-value");
                Text(row, $"{r.Actions} · {r.Trips} trip(s)", "faint").style.whiteSpace = WhiteSpace.Normal;
            }
            Text(trainingDebrief, $"Net margin over the session plus a common {SiteModel.Number(t.TailDays, 0)}-day tail on the simulator. {t.Limits}", "faint").style.whiteSpace = WhiteSpace.Normal;
        }

        void RenderRecommendationOps(Recommendation rec)
        {
            var item = Box(detailOps, "rec", "first");
            var head = Box(item, "rec-head");
            Text(head, rec.Title, "rec-title");
            Text(head, $"#{rec.Id} · {SiteModel.Pretty(rec.Status)}", "rec-status");
            Text(item, rec.Justification, "rec-why");
            var actions = Box(item, "rec-actions");
            bool busy = pending.Contains(rec.Id);
            string asset = selected;
            var approve = MakeButton(actions, busy ? "Sending…" : "Approve", () => { if (Decide(rec.Id, true)) Operated?.Invoke(asset); }, "btn", "primary");
            var reject = MakeButton(actions, "Reject", () => Decide(rec.Id, false), "btn");
            approve.SetEnabled(!busy && !replay);
            reject.SetEnabled(!busy && !replay);
            if (replay) approve.tooltip = reject.tooltip = "Replay mode: decisions need the live twin.";
        }

        /// <summary>
        /// At the compressor, an offline wash; at the filter house or the inlet, a filter change: on the operator's own
        /// call, with the same confirmation step and name as the control room. Offered while the unit runs or the line is
        /// out; the simulator refuses either during another job, a filter trip or a solver fault.
        /// </summary>
        void RenderOwnCall(string kind)
        {
            bool wash = kind == "offline_wash";
            string what = wash ? "a wash" : "a filter change";
            // The unit stays down for a while after the line is back. The simulator takes a job in both cases.
            bool tripped = lastState?.Latest?.Status == "grid_trip";
            bool lineOut = tripped && SiteModel.BreakerClosed(lastState.Latest, "LINE_BKR") == false;
            bool possible = tripped || SiteModel.IsRunning(lastState?.Latest);
            var box = Box(detailOps, "rec", "first", "wash");
            Text(box, wash ? "Wash now, on your call" : "Change filters now, on your call", "rec-title");
            if (ownCallConfirm != kind)
            {
                Text(box, wash
                    ? "Stops the unit for an 8 h offline wash on the simulator. Compressor efficiency and flow recover most of their loss."
                    : "Stops the unit for 4 h on the simulator while the filters are changed. The pressure drop falls back to clean.", "rec-why");
                var actions = Box(box, "rec-actions");
                var start = MakeButton(actions, unitPending ? "Sending…" : wash ? "Offline wash" : "Change filters", () => RequestOwnCall(kind), "btn");
                start.SetEnabled(possible && !unitPending && !replay);
                start.tooltip = replay ? "Replay mode: unit commands need the live twin."
                    : !possible ? $"The unit is down for another reason. The simulator takes {what} once it runs again." : "Asks for confirmation before anything is sent";
                if (tripped)
                    Text(box, (lineOut ? "The line is out and the unit is already down" : "The unit is still down after the line outage") + $", so {what} can be done now.", "faint")
                        .style.whiteSpace = WhiteSpace.Normal;
                else if (!possible && lastState?.Latest != null)
                    Text(box, $"Unit {SiteModel.Pretty(lastState.Latest.Status)}: {what} can start once it runs again.", "faint").style.whiteSpace = WhiteSpace.Normal;
            }
            else
            {
                Text(box, wash
                    ? $"Take the unit offline for an 8 h compressor wash on the plant simulator as {ownCallName}?"
                    : $"Take the unit offline for a 4 h inlet filter change on the plant simulator as {ownCallName}?", "rec-why");
                var actions = Box(box, "rec-actions");
                MakeButton(actions, "Confirm and send", () => ConfirmOwnCall(kind), "btn", "primary");
                MakeButton(actions, "Cancel", () => { ownCallConfirm = null; RenderOps(); }, "btn");
            }
        }

        void RequestOwnCall(string kind)
        {
            if (replay) { Toast("Replay mode: unit commands need the live twin.", false); return; }
            if (nameField.value.Trim().Length == 0)
            {
                Toast("Add your name under “Decided by” first.", false);
                nameField.Focus();
                return;
            }
            ownCallConfirm = kind;
            ownCallName = nameField.value.Trim();
            RenderOps();
        }

        void ConfirmOwnCall(string kind)
        {
            ownCallConfirm = null;
            if (replay) { RenderOps(); return; }
            unitPending = true;
            ApplyUnitButtons();
            RenderOps();
            UnitCommand?.Invoke(kind, null, ownCallName);
        }

        static Color ToneColor(Tone tone) => SiteModel.ToneColor(tone);

        static void SetDotTone(VisualElement dot, Tone tone)
        {
            dot.EnableInClassList("tone-ok", tone == Tone.Nominal);
            dot.EnableInClassList("tone-watch", tone == Tone.Watch);
            dot.EnableInClassList("tone-alert", tone == Tone.Alert);
            dot.EnableInClassList("tone-unknown", tone == Tone.Unknown);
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

        /// <summary>The grid event in progress, with when it began. When it clears, a toast says so.</summary>
        void RenderGridBanner(TwinState state)
        {
            var e = state.ActiveGridEvent;
            if (e == null)
            {
                // A new snapshot can simply lack the event (the API restarted), so only a recorded end counts. Without
                // events from the API, the readings that showed it have to be there and back to normal.
                bool over = bannerEvent != null && (state.GridEvents != null
                    ? state.GridEvents.Any(x => x.Id == bannerEvent.Id && !x.Active)
                    : SiteModel.BreakerClosed(state.Latest, "LINE_BKR") != null);
                if (over) Toast($"Grid event over: {bannerEvent.Label}.", true);
                bannerEvent = null;
                gridBanner.style.display = DisplayStyle.None;
                return;
            }
            bannerEvent = e;
            gridBannerTitle.text = $"GRID EVENT · {e.Label}";
            string detail = string.IsNullOrEmpty(e.Detail) ? SiteModel.GridDetail(e.Kind, state.Latest) : e.Detail;
            gridBannerText.text = $"Since {e.StartedAt:dd MMM HH:mm} sim. {detail}";
            gridBanner.EnableInClassList("trip", e.Kind == "line_trip");
            gridBanner.style.display = DisplayStyle.Flex;
        }

        void RenderAlarm(Health health)
        {
            var alarm = health?.Alarm;
            alarmPanel.style.display = alarm == null ? DisplayStyle.None : DisplayStyle.Flex;
            if (alarm == null) return;
            string bias = alarm.Bias != null ? $" Estimated bias {SiteModel.Number(alarm.Bias.Value, 2)}." : "";
            string statistic = $"(statistic {SiteModel.Number(alarm.Statistic, 1)})";
            alarmText.text = alarm.Suspect != null
                ? $"The twin's residual check points at {alarm.Suspect} {statistic}.{bias} Health is estimated without it until the sensor is checked."
                : $"The twin's residual check fails {statistic}, but the data can't name the sensor. Health may be biased until the instruments are checked.";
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

        const int MaxNameLength = 120; // the API takes no longer names

        static TextField NewNameField()
        {
            string saved = PlayerPrefs.GetString("turbineiq.decidedBy", "");
            return new TextField { maxLength = MaxNameLength, value = saved.Length > MaxNameLength ? saved.Substring(0, MaxNameLength) : saved };
        }

        bool Decide(int id, bool approve)
        {
            string name = nameField.value.Trim();
            if (name.Length == 0)
            {
                Toast("Add your name under “Decided by” first.", false);
                nameField.Focus();
                return false;
            }
            pending.Add(id);
            renderedRecs = "";
            renderedOps = "";
            Decision?.Invoke(id, approve, name);
            return true;
        }

        public void DecisionDone(int id, bool ok, string message)
        {
            pending.Remove(id);
            renderedRecs = "";
            renderedOps = "";
            Toast(message, ok);
        }

        // ------------------------------------------------------------------ unit control (control room)

        void BuildUnitPanel(VisualElement column)
        {
            unitPanel = Box(column, "panel", "unit");
            Text(unitPanel, "UNIT CONTROL", "panel-title");
            unitNow = Text(unitPanel, "No sample yet", "unit-now");
            unitDispatch = Text(unitPanel, "", "faint");
            unitDispatch.style.whiteSpace = WhiteSpace.Normal;

            Text(unitPanel, "Operator", "field-label");
            unitName = Add(unitPanel, NewNameField(), "name-field");
            unitName.RegisterValueChangedCallback(e =>
            {
                PlayerPrefs.SetString("turbineiq.decidedBy", e.newValue.Trim());
                nameField?.SetValueWithoutNotify(e.newValue);
            });

            var baseRow = Box(unitPanel, "unit-row");
            baseLoadButton = MakeButton(baseRow, "Base load", () => RequestUnit("base_load", null), "btn");
            baseLoadButton.tooltip = "Run the unit at base load (full output for today's ambient)";

            Text(unitPanel, $"Load set point (MW, {MinSetPointMw:0} to {MaxSetPointMw:0})", "field-label");
            var setRow = Box(unitPanel, "settings-inline");
            setPointField = Add(setRow, new TextField { value = PlayerPrefs.GetString("turbineiq.setPoint", "35") }, "setpoint-field");
            setPointField.RegisterValueChangedCallback(e => PlayerPrefs.SetString("turbineiq.setPoint", e.newValue.Trim()));
            setLoadButton = MakeButton(setRow, "Set load", () =>
            {
                if (!double.TryParse(setPointField.value.Trim().Replace(',', '.'), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var mw)
                    || double.IsNaN(mw) || mw < MinSetPointMw || mw > MaxSetPointMw)
                {
                    Toast($"Enter a set point between {MinSetPointMw:0} and {MaxSetPointMw:0} MW.", false);
                    setPointField.Focus();
                    return;
                }
                RequestUnit("load_setpoint", Math.Round(mw, 1));
            }, "btn");

            // Confirmation step: nothing is sent until the operator confirms what, and under which name.
            unitConfirm = Box(unitPanel, "rec", "first", "unit-confirm");
            unitConfirmText = Text(unitConfirm, "", "rec-why");
            var actions = Box(unitConfirm, "rec-actions");
            MakeButton(actions, "Confirm and send", ConfirmUnit, "btn", "primary");
            MakeButton(actions, "Cancel", CancelUnit, "btn");
            unitConfirm.style.display = DisplayStyle.None;

            unitLog = Box(unitPanel, "unit-log");
            Text(unitPanel, "Goes to the plant simulator only, recorded with the operator's name. The simulator answers on the control room screens.", "faint")
                .style.whiteSpace = WhiteSpace.Normal;
            unitPanel.style.display = DisplayStyle.None;
        }

        static string UnitTitle(string command, double? mw) =>
            command == "base_load" ? "Base load" : command == "offline_wash" ? "Offline compressor wash" : command == "filter_change" ? "Inlet filter change"
            : $"Load set point {SiteModel.Number(mw ?? 0, 1)} MW";

        void RequestUnit(string command, double? mw)
        {
            if (replay)
            {
                Toast("Replay mode: unit commands need the live twin.", false);
                return;
            }
            string name = unitName.value.Trim();
            if (name.Length == 0)
            {
                Toast("Add your name under “Operator” first.", false);
                unitName.Focus();
                return;
            }
            confirmCommand = command;
            confirmMw = mw;
            unitConfirmName = name;
            unitConfirmText.text = $"Send “{UnitTitle(command, mw)}” to the plant simulator as {name}?";
            unitConfirm.style.display = DisplayStyle.Flex;
            ApplyUnitButtons();
        }

        void ConfirmUnit()
        {
            if (confirmCommand == null) return;
            unitPending = true;
            unitConfirm.style.display = DisplayStyle.None;
            var command = confirmCommand;
            var mw = confirmMw;
            confirmCommand = null;
            ApplyUnitButtons();
            UnitCommand?.Invoke(command, mw, unitConfirmName);
        }

        void CancelUnit()
        {
            confirmCommand = null;
            unitConfirm.style.display = DisplayStyle.None;
            ApplyUnitButtons();
        }

        public void UnitCommandDone(bool ok, string message)
        {
            unitPending = false;
            ApplyUnitButtons();
            RenderOps();
            Toast(message, ok);
        }

        void ApplyUnitButtons()
        {
            if (baseLoadButton == null) return;
            bool free = !unitPending && confirmCommand == null && !replay;
            baseLoadButton.SetEnabled(free);
            setLoadButton.SetEnabled(free);
            setLoadButton.text = unitPending ? "Sending…" : "Set load";
            baseLoadButton.tooltip = replay ? "Replay mode: unit commands need the live twin." : "Run the unit at base load (full output for today's ambient)";
            setLoadButton.tooltip = replay ? "Replay mode: unit commands need the live twin." : "";
        }

        void ShowUnitPanel()
        {
            if (unitPanel == null) return;
            bool show = selected == ControlRoomId;
            unitPanel.style.display = show ? DisplayStyle.Flex : DisplayStyle.None;
            ordersPanel.style.display = show && lastState != null && lastState.HasWorkOrders ? DisplayStyle.Flex : DisplayStyle.None;
            if (!show && confirmCommand != null) CancelUnit();
        }

        void RenderUnit(TwinState state)
        {
            if (unitPanel == null) return;
            ApplyUnitButtons();
            var latest = state.Latest;
            var load = latest?.Tag("DWATT");
            unitNow.text = latest == null ? "No sample yet"
                : $"{(load != null ? SiteModel.Number(load.Value, 1) + " MW" : "—")} · {(SiteModel.IsRunning(latest) ? "running" : SiteModel.Pretty(latest.Status))}";
            var active = state.ActiveOperation;
            unitDispatch.text = active == null ? "Dispatch not set from the control room yet." : $"Dispatch: {active.Title}, set by {active.DecidedBy}.";

            var recent = state.Operations.AsEnumerable().Reverse().Take(3).ToList();
            string signature = string.Join("|", recent.Select(o => $"{o.RequestId}:{state.AckFor(o.RequestId)?.Accepted}"));
            if (signature == renderedUnitLog) return;
            renderedUnitLog = signature;
            unitLog.Clear();
            foreach (var op in recent)
            {
                var ack = state.AckFor(op.RequestId);
                string answer = ack == null ? "waiting for the simulator" : ack.Accepted ? "accepted" : "refused";
                var row = Box(unitLog, "kv");
                Text(row, $"{op.Title} · {op.DecidedBy}", "kv-label");
                var status = Text(row, answer, "kv-value");
                status.EnableInClassList("text-alert", ack != null && !ack.Accepted);
                // The simulator's reason on its own line, so a long one doesn't squeeze the command's name.
                if (ack != null && !ack.Accepted && !string.IsNullOrEmpty(ack.Reason))
                    Text(unitLog, ack.Reason, "faint").style.whiteSpace = WhiteSpace.Normal;
            }
        }

        // ------------------------------------------------------------------ work orders (control room board)

        void BuildOrdersPanel(VisualElement column)
        {
            ordersPanel = Box(column, "panel", "orders");
            Text(ordersPanel, "WORK ORDERS", "panel-title");
            ordersCrews = Box(ordersPanel);
            ordersList = Box(ordersPanel);
            ordersPanel.style.display = DisplayStyle.None;
        }

        /// <summary>Scrolls the side column to the work orders (review shots).</summary>
        public void ShowOrders() => sideScroll?.ScrollTo(ordersPanel);

        /// <summary>Hides or shows the whole HUD (review shots of a wall board).</summary>
        public void SetShown(bool on) => document.rootVisualElement.style.display = on ? DisplayStyle.Flex : DisplayStyle.None;

        string OrderKey(WorkOrder o) => o == null ? "" : $"{o.Id}:{o.State}:{o.Approved}:{o.PlannedStart}:{o.Crew}:{o.Reason}:{o.SentAt}:{orderConfirm}:{orderPending}:{replay}";

        void RenderOrders(TwinState state)
        {
            if (ordersPanel == null) return;
            ordersPanel.style.display = selected == ControlRoomId && state.HasWorkOrders ? DisplayStyle.Flex : DisplayStyle.None;
            if (!state.HasWorkOrders) return;
            DropStaleConfirm(state);
            // Open jobs first, then the latest closed ones.
            var open = state.WorkOrders.Where(o => o.Open).ToList();
            var closed = state.WorkOrders.Where(o => !o.Open).OrderByDescending(o => o.FinishedAt ?? o.CreatedAt).Take(2).ToList();
            // Only what the panel shows: a rebuild for anything else could swallow a click on its buttons.
            string signature = string.Join("|", open.Concat(closed).Select(OrderKey))
                + "/" + string.Join("|", state.Crews.Select(c => $"{c.Name}:{CrewText(c, state)}"))
                + $"/{orderConfirm}/{orderPending}/{replay}";
            if (signature == renderedOrders) return;
            renderedOrders = signature;

            ordersCrews.Clear();
            foreach (var crew in state.Crews)
            {
                var row = Box(ordersCrews, "kv");
                Text(row, SiteModel.Pretty(crew.Name), "kv-label");
                Text(row, CrewText(crew, state), "kv-value");
            }

            ordersList.Clear();
            foreach (var order in open.Concat(closed)) RenderOrder(ordersList, order, false);
            if (open.Count == 0 && closed.Count == 0) Text(ordersList, "No work orders yet.", "empty");
            foreach (var kind in new[] { "offline_wash", "filter_change" })
            {
                if (state.OpenOrder(kind) != null) continue;
                string captured = kind;
                if (orderConfirm == "create:" + kind)
                {
                    ConfirmOrder(ordersList, $"Add {JobText(kind)} to the board as {confirmName}? It still needs approval before anything is sent.");
                    continue;
                }
                var button = MakeButton(ordersList, kind == "offline_wash" ? "Plan a compressor wash" : "Plan a filter change", () => RequestOrder("create", captured), "btn", "order-new");
                button.SetEnabled(!orderPending && !replay);
                if (replay) button.tooltip = "Replay mode: work orders need the live twin.";
            }
            Text(ordersList, "Crews and shifts are synthetic. An approved job goes to the plant simulator only, at its planned start.", "faint").style.whiteSpace = WhiteSpace.Normal;
        }

        /// <summary>A question whose step is no longer possible goes away: the job started, or someone else decided it.</summary>
        void DropStaleConfirm(TwinState state)
        {
            if (orderConfirm == null) return;
            int split = orderConfirm.IndexOf(':');
            string action = orderConfirm.Substring(0, split), target = orderConfirm.Substring(split + 1);
            bool possible = action == "create" ? state.OpenOrder(target) == null
                : action == "approve" ? state.Order(target)?.CanApprove == true
                : state.Order(target)?.CanCancel == true;
            if (!possible) orderConfirm = null;
        }

        static string JobText(string kind) => kind == "offline_wash" ? "an 8 h offline compressor wash" : "a 4 h inlet filter change";

        public static string CrewText(CrewStatus crew, TwinState state)
        {
            switch (crew.State)
            {
                case "working":
                    var order = state.Order(crew.WorkOrder);
                    return order == null ? "Working" : $"On {order.Id}, {(order.Kind == "offline_wash" ? "wash" : "filter change")}";
                case "available": return "Available";
                case "absent": return "Absent today";
                case "off_shift": return crew.NextStart != null ? $"Off shift, next slot {crew.NextStart:ddd HH:mm}" : "Off shift";
                default: return SiteModel.Pretty(crew.State);
            }
        }

        /// <summary>One order: what, where it stands, who, and Approve or Cancel while it can still change.</summary>
        void RenderOrder(VisualElement parent, WorkOrder order, bool first)
        {
            var item = Box(parent, "rec");
            if (first) item.AddToClassList("first");
            var head = Box(item, "rec-head");
            Text(head, order.Title, "rec-title");
            Text(head, $"{order.Id} · {SiteModel.Pretty(order.State)}", "rec-status");
            var status = Text(item, order.Status, "order-status");
            status.EnableInClassList("text-watch", order.InProgress);
            var who = new List<string>();
            if (!string.IsNullOrEmpty(order.Crew)) who.Add(SiteModel.Pretty(order.Crew));
            if (order.RecommendationId != null) who.Add($"from advice #{order.RecommendationId}");
            if (!string.IsNullOrEmpty(order.DecidedBy)) who.Add($"by {order.DecidedBy}");
            if (who.Count > 0) Text(item, string.Join(" · ", who), "faint").style.whiteSpace = WhiteSpace.Normal;
            if (!string.IsNullOrEmpty(order.Reason)) Text(item, order.Reason, "rec-why");
            else if (order.CanApprove && !string.IsNullOrEmpty(order.Justification)) Text(item, order.Justification, "rec-why");
            if (!order.CanCancel) return;

            if (orderConfirm == "approve:" + order.Id)
            {
                ConfirmOrder(item, $"Approve {order.Id} as {confirmName}? The plant simulator takes the unit off line for {JobText(order.Kind)} at the planned start, or straight away if a crew is free now.");
                return;
            }
            if (orderConfirm == "cancel:" + order.Id)
            {
                ConfirmOrder(item, $"Cancel {order.Id} as {confirmName}?" + (order.RecommendationId != null ? " This also rejects the recommendation it came from." : ""));
                return;
            }
            var actions = Box(item, "rec-actions");
            if (order.CanApprove)
            {
                var approve = MakeButton(actions, orderPending ? "Sending…" : "Approve", () => RequestOrder("approve", order.Id), "btn", "primary");
                approve.SetEnabled(!orderPending && !replay);
                if (replay) approve.tooltip = "Replay mode: work orders need the live twin.";
            }
            var cancel = MakeButton(actions, "Cancel order", () => RequestOrder("cancel", order.Id), "btn");
            cancel.SetEnabled(!orderPending && !replay);
            if (replay) cancel.tooltip = "Replay mode: work orders need the live twin.";
        }

        void ConfirmOrder(VisualElement parent, string question)
        {
            Text(parent, question, "rec-why");
            var actions = Box(parent, "rec-actions");
            MakeButton(actions, "Confirm", SendOrder, "btn", "primary");
            MakeButton(actions, "Back", () => { orderConfirm = null; RefreshOrders(); }, "btn");
        }

        void RequestOrder(string action, string target)
        {
            if (replay) { Toast("Replay mode: work orders need the live twin.", false); return; }
            if (nameField.value.Trim().Length == 0)
            {
                Toast("Add your name under “Decided by” first.", false);
                nameField.Focus();
                return;
            }
            orderConfirm = $"{action}:{target}";
            confirmName = nameField.value.Trim();
            RefreshOrders();
        }

        void SendOrder()
        {
            if (orderConfirm == null) return;
            int split = orderConfirm.IndexOf(':');
            string action = orderConfirm.Substring(0, split), target = orderConfirm.Substring(split + 1);
            orderConfirm = null;
            if (replay) { RefreshOrders(); return; }
            orderPending = true;
            RefreshOrders();
            OrderAction?.Invoke(action, target, confirmName);
        }

        public void OrderDone(bool ok, string message)
        {
            orderPending = false;
            RefreshOrders();
            Toast(message, ok);
        }

        void RefreshOrders()
        {
            if (lastState != null) RenderOrders(lastState);
            RenderOps();
        }

        // ------------------------------------------------------------------ crew markers

        readonly Dictionary<string, (VisualElement pin, VisualElement dot, Label text, Label value)> crewPins =
            new Dictionary<string, (VisualElement, VisualElement, Label, Label)>();
        IReadOnlyList<CrewMarkers.Marker> crewMarkers;

        /// <summary>Labels over the crews in the scene, placed with the equipment labels every frame.</summary>
        public void SetCrewMarkers(IReadOnlyList<CrewMarkers.Marker> markers)
        {
            crewMarkers = markers;
            foreach (var marker in markers)
            {
                string key = "crew:" + marker.Name;
                if (!crewPins.TryGetValue(key, out var pin))
                {
                    var box = Box(labels, "pin", "crew-pin", "hidden");
                    string target = marker.Name;
                    box.RegisterCallback<ClickEvent>(_ =>
                    {
                        foreach (var m in crewMarkers) if (m.Name == target && m.AssetId != null) AssetChosen?.Invoke(m.AssetId);
                    });
                    crewPins[key] = pin = (box, Box(box, "pin-dot"), Text(box, "", "pin-text"), Text(box, "", "pin-value"));
                }
                pin.text.text = SiteModel.Pretty(marker.Name);
                pin.value.text = marker.Text;
                SetDotTone(pin.dot, marker.Working ? Tone.Watch : Tone.Nominal);
            }
        }

        void AddCrewPins(Vector3 camPos, bool settings)
        {
            if (crewMarkers == null) return;
            foreach (var marker in crewMarkers)
            {
                string key = "crew:" + marker.Name;
                if (!crewPins.TryGetValue(key, out var pin)) continue;
                var viewport = viewCamera.WorldToViewportPoint(marker.Anchor);
                bool onScreen = viewport.z > 0f && viewport.x > -0.05f && viewport.x < 1.05f && viewport.y > -0.05f && viewport.y < 1.05f;
                if (settings || !marker.Visible || !onScreen) { SetPinShown(key, pin.pin, false); continue; }
                var p = RuntimePanelUtils.CameraTransformWorldToPanel(labels.panel, marker.Anchor, viewCamera);
                pin.pin.style.left = Mathf.Round(p.x);
                pin.pin.style.top = Mathf.Round(p.y);
                float w = pin.pin.layout.width, h = pin.pin.layout.height;
                if (float.IsNaN(w) || w <= 0f) w = 190f;
                if (float.IsNaN(h) || h <= 0f) h = 26f;
                // A crew at work outranks the plain equipment labels; one standing by gives way to them.
                candidates.Add((key, pin.pin, new Rect(p.x - w * 0.5f, p.y - h, w, h), marker.Working ? 2 : 5, Vector3.Distance(camPos, marker.Anchor)));
            }
        }

        // ------------------------------------------------------------------ selection and detail

        public void Select(string id)
        {
            selected = id;
            // A section inside the package highlights the package row.
            string row = SiteModel.IsSection(id) ? SiteModel.Package : id;
            foreach (var kv in rows) kv.Value.row.EnableInClassList("selected", kv.Key == row);
            foreach (var kv in pins) kv.Value.pin.EnableInClassList("selected", kv.Key == id);
            detail.AddToClassList("enter");
            RenderDetail();
            RenderOps();
            ShowUnitPanel();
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
            string when = live ? "" : " at the last reading";
            detailStatus.text = alert > 0 ? $"{alert} asset(s) in the alert band{when}" : watch > 0 ? $"{watch} asset(s) in the watch band{when}"
                : live ? "All assets within display band" : "No live data";
            SetDotTone(detailDot, alert > 0 ? Tone.Alert : watch > 0 ? Tone.Watch : live ? Tone.Nominal : Tone.Unknown);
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

        // World labels: placed after the camera moves, then decluttered. A label is hidden when it would sit under
        // a HUD panel or on top of a label that matters more (selected, hovered, alert, watch, then nearer first).
        readonly List<(string id, VisualElement pin, Rect rect, int rank, float distance)> candidates =
            new List<(string, VisualElement, Rect, int, float)>();
        readonly List<Rect> blockers = new List<Rect>();
        readonly List<Rect> placed = new List<Rect>();
        readonly HashSet<string> shownPins = new HashSet<string>();

        void LateUpdate()
        {
            if (viewCamera == null || binder == null || labels?.panel == null) return;
            var camPos = viewCamera.transform.position;
            candidates.Clear();
            bool settings = SettingsOpen;
            foreach (var kv in pins)
            {
                var pin = kv.Value.pin;
                if (settings || !binder.Assets.TryGetValue(kv.Key, out var asset)) { SetPinShown(kv.Key, pin, false); continue; }
                var viewport = viewCamera.WorldToViewportPoint(asset.Anchor);
                bool onScreen = viewport.z > 0f && viewport.x > -0.05f && viewport.x < 1.05f && viewport.y > -0.05f && viewport.y < 1.05f;
                float distance = Vector3.Distance(camPos, asset.Anchor);
                views.TryGetValue(kv.Key, out var view);
                var tone = view?.Tone ?? Tone.Nominal;
                // From far away the assets crowd together: show only the ones that need attention, and the selection.
                bool crowded = distance > 330f && kv.Key != selected && kv.Key != binder.Hovered && (tone == Tone.Nominal || tone == Tone.Unknown);
                if (!onScreen || crowded) { SetPinShown(kv.Key, pin, false); continue; }

                var p = RuntimePanelUtils.CameraTransformWorldToPanel(labels.panel, asset.Anchor, viewCamera);
                pin.style.left = Mathf.Round(p.x);
                pin.style.top = Mathf.Round(p.y);
                bool far = distance > 220f && kv.Key != selected;
                pin.EnableInClassList("far", far);
                kv.Value.value.style.display = far ? DisplayStyle.None : DisplayStyle.Flex;

                // The pin hangs above its anchor (translate -50% -100%). Before its first layout, assume a typical size.
                float w = pin.layout.width, h = pin.layout.height;
                if (float.IsNaN(w) || w <= 0f) w = 150f;
                if (float.IsNaN(h) || h <= 0f) h = 26f;
                if (far) { w *= 0.88f; h *= 0.88f; }
                var rect = new Rect(p.x - w * 0.5f, p.y - h, w, h);
                // A label whose equipment is hidden behind other equipment is dimmed and gives way to the ones in view,
                // so it never reads as naming the thing in front.
                bool behind = kv.Key != selected && IsBehind(camPos, asset);
                pin.EnableInClassList("behind", behind);
                int rank = kv.Key == selected ? 0 : kv.Key == binder.Hovered ? 1 : tone == Tone.Alert ? 2 : tone == Tone.Watch ? 3 : 4;
                if (behind) rank += 5;
                candidates.Add((kv.Key, pin, rect, rank, distance));
            }
            AddCrewPins(camPos, settings);
            if (candidates.Count == 0) return;

            CollectBlockers();
            candidates.Sort((a, b) => a.rank != b.rank ? a.rank.CompareTo(b.rank) : a.distance.CompareTo(b.distance));
            placed.Clear();
            foreach (var c in candidates)
            {
                // A shown label gets a little slack before it hides, so labels don't flicker at the edge of an overlap.
                float pad = shownPins.Contains(c.id) ? -4f : 3f;
                var test = Inflate(c.rect, pad);
                bool free = !Overlaps(test, blockers) && !Overlaps(test, placed);
                if (free) placed.Add(c.rect);
                SetPinShown(c.id, c.pin, free);
            }
        }

        static bool IsBehind(Vector3 from, SiteAsset asset)
        {
            // Aim at the middle of the equipment, not the label anchor floating above it.
            var target = asset.Bounds.center;
            var direction = target - from;
            float distance = direction.magnitude;
            if (!Physics.Raycast(from, direction / distance, out var hit, distance - 0.5f)) return false;
            return Array.IndexOf(asset.Colliders, hit.collider) < 0 && hit.distance < distance - asset.Bounds.extents.magnitude;
        }

        void SetPinShown(string id, VisualElement pin, bool shown)
        {
            pin.EnableInClassList("hidden", !shown);
            pin.pickingMode = shown ? PickingMode.Position : PickingMode.Ignore;
            if (shown) shownPins.Add(id); else shownPins.Remove(id);
        }

        void CollectBlockers()
        {
            blockers.Clear();
            AddBlocker(topbar.worldBound);
            AddBlocker(kpiRow.worldBound);
            AddBlocker(assetList.worldBound);
            if (gridBanner.resolvedStyle.display != DisplayStyle.None) AddBlocker(gridBanner.worldBound);
            // The right column scrolls: only the part of each panel inside its viewport covers the scene.
            var viewport = side.worldBound;
            foreach (var panel in sideScroll.contentContainer.Children())
                if (panel.resolvedStyle.display != DisplayStyle.None) AddBlocker(Clip(panel.worldBound, viewport));
            foreach (var child in bottom.Children()) AddBlocker(child.worldBound);
            foreach (var child in toasts.Children()) AddBlocker(child.worldBound);
            if (!prompt.ClassListContains("hidden")) AddBlocker(prompt.worldBound);
        }

        void AddBlocker(Rect r)
        {
            if (float.IsNaN(r.x) || float.IsNaN(r.width) || r.width <= 0f || r.height <= 0f) return;
            blockers.Add(r);
        }

        static Rect Clip(Rect a, Rect b)
        {
            float xMin = Mathf.Max(a.xMin, b.xMin), yMin = Mathf.Max(a.yMin, b.yMin);
            float xMax = Mathf.Min(a.xMax, b.xMax), yMax = Mathf.Min(a.yMax, b.yMax);
            return xMax > xMin && yMax > yMin ? Rect.MinMaxRect(xMin, yMin, xMax, yMax) : Rect.zero;
        }

        static Rect Inflate(Rect r, float by) => new Rect(r.x - by, r.y - by, r.width + 2f * by, r.height + 2f * by);

        static bool Overlaps(Rect r, List<Rect> others)
        {
            foreach (var o in others) if (r.Overlaps(o)) return true;
            return false;
        }
    }
}
