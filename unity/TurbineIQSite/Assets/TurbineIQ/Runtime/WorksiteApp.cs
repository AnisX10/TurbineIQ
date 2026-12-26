using System.Collections.Generic;
using UnityEngine;
#if TURBINEIQ_URP
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
#endif

namespace TurbineIQ
{
    /// <summary>Wires the twin link, the worksite model, camera, sun, plume and HUD together.</summary>
    [DefaultExecutionOrder(-50)]
    public sealed class WorksiteApp : MonoBehaviour
    {
        public TwinLink link;
        public SiteBinder binder;
        public OrbitCamera orbit;
        public WorksiteHud hud;
        public SunController sun;
        public TurbineCutaway cutaway;
        public TurbineParts parts;
        public ControlRoom controlRoom;
        public PackageRoom package;
        public FilterHouseRoom filterHouse;
        public ControlRoomScreens screens;
        [Tooltip("Walking within this distance of the gas turbine package draws the machine inside (seen through the doors).")]
        public float openDistance = 4.5f;
        [Tooltip("Soft particle material for the stack haze (URP Particles/Unlit). Optional.")]
        public Material plumeMaterial;
        public bool introFlight = true;
        public float tourStep = 9f;

        Camera viewCamera;
        StackPlume plume;
        GasPathFlow gasPath;
        FuelGasFlow fuelFlow;
        GeneratorRotor generatorRotor;
        BreakerIndicator lineBreaker, generatorBreaker;
        CrewMarkers crews;
        WalkController walker;
        Dictionary<string, SiteAssetView> views = new Dictionary<string, SiteAssetView>();
        string selected;
        bool sectionsLive;        // the machine's sections can be inspected (package open in the site view, or operator inside)
        string autoSection;       // the section last selected by walking up to it
        bool inFilterHouse;       // the operator was inside the filter house last frame
        bool dirty = true;
        float lastRender = -1f, lastHover, nextTourStop;
        int tourIndex = -1;

        public bool Walking => walker != null && walker.Active;
        public WalkController Walker => walker;
        public string Selected => selected;

        void Awake()
        {
            QualitySettings.vSyncCount = 1;
            Application.targetFrameRate = -1;
            if (link == null) link = FindAnyObjectByType<TwinLink>();
            if (binder == null) binder = FindAnyObjectByType<SiteBinder>();
            if (orbit == null) orbit = FindAnyObjectByType<OrbitCamera>();
            if (hud == null) hud = FindAnyObjectByType<WorksiteHud>();
            if (sun == null) sun = FindAnyObjectByType<SunController>();
            if (cutaway == null) cutaway = FindAnyObjectByType<TurbineCutaway>();
            if (parts == null) parts = FindAnyObjectByType<TurbineParts>();
            if (controlRoom == null) controlRoom = FindAnyObjectByType<ControlRoom>();
            if (package == null) package = FindAnyObjectByType<PackageRoom>();
            if (filterHouse == null) filterHouse = FindAnyObjectByType<FilterHouseRoom>();
            if (screens == null) screens = FindAnyObjectByType<ControlRoomScreens>();
        }

        void Start()
        {
            viewCamera = orbit.GetComponent<Camera>();
            hud.EnsureBuilt();
            hud.viewCamera = viewCamera;
            hud.binder = binder;
            orbit.PointerBlocked = hud.IsOverHud;
            orbit.KeysBlocked = () => hud.Typing;
            orbit.Clicked += OnClicked;

            link.State.Changed += () => dirty = true;
            link.StatusChanged += OnLinkStatus;
            OnLinkStatus();

            hud.AssetChosen += id => Select(id, true);
            hud.FrameAll += FrameSite;
            hud.TourChanged += on => { if (Walking) SetWalk(false); orbit.SetTour(on); nextTourStop = 0f; };
            hud.Decision += (id, approve, name) => link.Decide(id, approve, name, (ok, message) => hud.DecisionDone(id, ok, message));
            hud.ApiChanged += url => { if (!string.IsNullOrEmpty(url)) link.SetApiBase(url); };
            hud.ModeChanged += mode => link.Restart(mode);
            hud.RecordingChanged += link.SetRecording;
            hud.SunChanged += (follow, hour) => sun.SetMode(follow, hour);
            hud.QualityChanged += ApplyQuality;
            hud.WalkChanged += SetWalk;
            hud.Operated += OnOperated;
            hud.ExplodeChanged += SetExploded;
            hud.GasPathChanged += SetGasPath;
            hud.UnitCommand += OnUnitCommand;
            hud.OrderAction += OnOrderAction;
            if (controlRoom != null) controlRoom.Bind();
            if (package != null) package.Bind();
            if (filterHouse != null) filterHouse.Bind();
            if (screens != null) screens.Bind();
            // Parts first: they measure the machine while it is still drawn (the cutaway hides it until opened).
            BindParts();
            if (cutaway != null) cutaway.Bind(binder);

            crews = CrewMarkers.Create(transform, binder, hud);
            walker = WalkController.Create(transform, binder, viewCamera);
            walker.PointerBlocked = hud.IsOverHud;
            walker.KeysBlocked = () => hud.Typing;
            walker.Clicked += screen => OnClicked(screen, false);
            walker.Inspect += id => Select(id, false);
            // Inside the package only the machine is in reach, not the filter house and ducting over the roof; inside the
            // filter house, only the filter house, not the package under it.
            walker.NearbyFilter = id =>
                (package == null || !package.OperatorInside || id == SiteModel.Package || SiteModel.IsSection(id)) &&
                (filterHouse == null || !filterHouse.OperatorInside || id == SiteModel.FilterHouse);

            if (sun != null)
            {
                sun.Bind(() => link.State.Latest?.Time);
                sun.SetMode(hud.SunFollow, hud.SunHour);
            }
            ApplyQuality(hud.HighQuality);
            CreatePlume();
            OpeningShot();
        }

        // ------------------------------------------------------------------ setup

        void CreatePlume()
        {
            if (!binder.Assets.TryGetValue("exhaust_stack", out var stack)) return;
            // Find the stack outlet by sweeping rays down over the exhaust mesh: the highest hits are the rim.
            var b = stack.Bounds;
            float top = b.max.y;
            var sum = Vector3.zero;
            var rim = new List<Vector3>();
            for (float x = b.min.x; x <= b.max.x; x += 0.4f)
            for (float z = b.min.z; z <= b.max.z; z += 0.4f)
            {
                var ray = new Ray(new Vector3(x, top + 5f, z), Vector3.down);
                foreach (var collider in stack.Colliders)
                    if (collider.Raycast(ray, out var hit, 10f) && hit.point.y > top - 0.6f) { rim.Add(hit.point); sum += hit.point; }
            }
            var outlet = rim.Count > 0 ? sum / rim.Count : new Vector3(b.center.x, top, b.center.z);
            float radius = 1.5f;
            foreach (var point in rim) radius = Mathf.Max(radius, new Vector2(point.x - outlet.x, point.z - outlet.z).magnitude);
            plume = StackPlume.Create(new Vector3(outlet.x, top + 0.2f, outlet.z), radius, plumeMaterial);
            plume.transform.SetParent(transform, true);
            fuelFlow = FuelGasFlow.Create(transform, plumeMaterial);
            generatorRotor = GeneratorRotor.Create(transform);
            lineBreaker = BreakerIndicator.Create(transform, "sy_line_bkr", "LINE_BKR");
            generatorBreaker = BreakerIndicator.Create(transform, "gcb", "GEN_BKR");
        }

        void BindParts()
        {
            if (parts == null) parts = gameObject.AddComponent<TurbineParts>();
            var machine = cutaway != null && cutaway.internals != null ? cutaway.internals : GameObject.Find("gas_turbine_internals")?.transform;
            if (!parts.Bind(machine)) return;
            gasPath = GasPathFlow.Create(transform, parts, plumeMaterial);
            hud.SetMachineOptions(false, gasPath.Requested);
        }

        /// <summary>Exploded view of the machine: sections slide apart along the shaft and the casings lift off the rotor.</summary>
        public void SetExploded(bool on)
        {
            if (parts == null || !parts.Bound) return;
            parts.SetExploded(on);
            hud.SetMachineOptions(parts.Exploded, gasPath != null && gasPath.Requested);
        }

        public void SetGasPath(bool on)
        {
            if (gasPath == null) return;
            gasPath.SetRequested(on);
            hud.SetMachineOptions(parts.Exploded, on);
        }

        // Low enough that a band of sky shows above the far desert (the view is 38 degrees tall).
        const float OverviewPitch = 14f;

        void OpeningShot()
        {
            var bounds = binder.PlantBounds;
            float fit = orbit.FitDistance(bounds.extents.magnitude, 1.05f);
            var center = new Vector3(bounds.center.x, Mathf.Max(2f, bounds.min.y + 4f), bounds.center.z);
            if (introFlight)
            {
                orbit.SnapTo(center, -95f, 48f, fit * 2.6f);
                orbit.FlyTo(center, -38f, OverviewPitch, fit);
            }
            else orbit.SnapTo(center, -38f, OverviewPitch, fit);
        }

        public void FrameSite()
        {
            if (Walking) SetWalk(false);
            var bounds = binder.SiteBounds;
            var center = new Vector3(bounds.center.x, Mathf.Max(2f, bounds.min.y + 4f), bounds.center.z);
            orbit.FlyTo(center, orbit.yaw, OverviewPitch, orbit.FitDistance(bounds.extents.magnitude, 1.05f));
        }

        void ApplyQuality(bool high)
        {
#if TURBINEIQ_URP
            if (GraphicsSettings.currentRenderPipeline is UniversalRenderPipelineAsset urp)
            {
                urp.renderScale = high ? 1f : 0.85f;
                urp.shadowDistance = high ? 320f : 200f;
                urp.msaaSampleCount = high ? 4 : 2;
            }
#endif
            QualitySettings.lodBias = high ? 2f : 1.2f;
        }

        // ------------------------------------------------------------------ events

        void OnLinkStatus()
        {
            hud.SetLink(link.Status, link.ActiveMode, link.Recording, link.LastError);
            dirty = true;
        }

        /// <summary>Walk mode on or off. Leaving it pulls the orbit camera back from where the operator stands.</summary>
        public void SetWalk(bool on)
        {
            if (on == Walking) return;
            if (on)
            {
                orbit.SetTour(false);
                orbit.enabled = false;
                hud.StopTyping();
                walker.Begin();
            }
            else
            {
                // Hand the camera back to the orbit view exactly where it is, then ease out to a site view.
                var focus = walker.FocusPoint;
                float yaw = walker.Yaw, pitch = Mathf.Clamp(walker.Pitch, orbit.minPitch, orbit.maxPitch), distance = walker.CameraDistance;
                walker.End();
                orbit.enabled = true;
                orbit.SnapTo(focus, yaw, pitch, Mathf.Max(orbit.minDistance, distance));
                orbit.FlyTo(focus, yaw, 24f, 70f);
            }
            hud.SetWalkMode(on);
        }

        /// <summary>A command was approved from an inspector: the operator, if walking, operates the equipment.</summary>
        void OnOperated(string id)
        {
            if (!Walking || id == null || !binder.Assets.TryGetValue(id, out var asset)) return;
            walker.PlayOperate(asset.Bounds.center);
        }

        /// <summary>
        /// A unit command confirmed in the control room panel, or an offline wash confirmed at the compressor. The API
        /// forwards it to the plant simulator only; if the operator is walking, they reach for the console or the
        /// compressor's local panel while it goes.
        /// </summary>
        void OnUnitCommand(string command, double? mw, string decidedBy)
        {
            link.Operate(command, mw, decidedBy, (ok, message) => hud.UnitCommandDone(ok, message));
            if (!Walking) return;
            if (command == "filter_change")
            {
                if (filterHouse != null && filterHouse.Bound && filterHouse.OperatorInside) walker.PlayOperate(filterHouse.FilterPanel);
            }
            else if (command == "offline_wash" && package != null && package.Bound && package.OperatorInside)
                walker.PlayOperate(package.WashPanel);
            else if (command == "offline_wash" && binder.Assets.TryGetValue("gt_compressor", out var compressor))
                walker.PlayOperate(compressor.Bounds.center);
            else if (controlRoom != null && controlRoom.Bound)
                walker.PlayOperate(controlRoom.Console);
        }

        /// <summary>A work order step confirmed on the board or in an inspector. The API keeps the board; the stream brings the change back.</summary>
        void OnOrderAction(string action, string target, string decidedBy)
        {
            link.WorkOrder(action, target, decidedBy, (ok, message) => hud.OrderDone(ok, message));
            if (Walking && controlRoom != null && controlRoom.Bound && selected == SiteModel.ControlRoom)
                walker.PlayOperate(screens != null && screens.OrdersBoard != null ? screens.OrdersBoard.position : controlRoom.Console);
        }

        /// <summary>
        /// From the site view, the package opens see-through while it or one of its sections is selected. Walking, it
        /// stays solid: the machine is drawn once the operator is at the package (seen through the open doors), and its
        /// sections can be inspected from inside, where walking up to one selects it. Without the walk-in model the
        /// package opens see-through beside the operator instead.
        /// </summary>
        void UpdateCutaway()
        {
            if (cutaway == null || !cutaway.Available) return;
            bool selectedHere = selected == SiteModel.Package || SiteModel.IsSection(selected);
            bool ghost, shown = false, sections;
            if (!Walking)
            {
                ghost = selectedHere;
                sections = ghost;
            }
            else if (package != null && package.Bound)
            {
                var position = walker.transform.position;
                ghost = false;
                // A little hysteresis so walking along the edge doesn't flicker it.
                shown = package.OperatorInside || package.DistanceTo(position) < openDistance + (cutaway.MachineShown ? 1.5f : 0f);
                sections = package.OperatorInside;
            }
            else
            {
                ghost = selectedHere;
                if (!ghost && binder.Assets.TryGetValue(SiteModel.Package, out var asset))
                {
                    var position = walker.transform.position;
                    var closest = asset.Bounds.ClosestPoint(position);
                    closest.y = position.y;
                    ghost = Vector3.Distance(closest, position) < openDistance + (cutaway.IsOpen ? 1.5f : 0f);
                }
                sections = ghost;
            }

            if (ghost != cutaway.IsOpen)
            {
                cutaway.SetOpen(ghost);
                // Closing reassembles the machine.
                if (!ghost && parts != null && parts.Exploded) SetExploded(false);
                hud.SetMachineOpen(ghost && parts != null && parts.Bound);
            }
            if (shown != cutaway.MachineShown) cutaway.ShowMachine(shown);
            if (sections != sectionsLive)
            {
                sectionsLive = sections;
                binder.SetPackageOpen(sections);
                // Section bounds can't be measured while the machine is hidden: take them again once it shows.
                if (sections) binder.RefreshSections();
                // Leaving the package with a section selected: fall back to nothing.
                if (!sections && SiteModel.IsSection(selected)) Select(null, false);
                autoSection = null;
            }

            // Inside, the section the operator walks up to is selected, so its readings show without pressing E.
            if (Walking && sections && package != null && package.OperatorInside)
            {
                var near = walker.Nearby;
                if (SiteModel.IsSection(near) && near != autoSection)
                {
                    autoSection = near;
                    if (near != selected) Select(near, false);
                }
            }
        }

        /// <summary>
        /// The filter house: doors and lamps follow the operator, the roof steps aside while they are inside or while it
        /// is selected from the site view, and the pre-filters show the live pressure drop. Walking in selects it, so its
        /// readings and the filter change are at hand.
        /// </summary>
        void UpdateFilterHouse()
        {
            if (filterHouse == null || !filterHouse.Bound) return;
            filterHouse.Drive(Walking ? walker.transform.position : (Vector3?)null, selected == SiteModel.FilterHouse);
            filterHouse.SetLoading(link.State.Latest?.Tag("FILTER_DP"));
            bool inside = Walking && filterHouse.OperatorInside;
            if (inside && !inFilterHouse && selected != SiteModel.FilterHouse) Select(SiteModel.FilterHouse, false);
            inFilterHouse = inside;
        }

        void OnClicked(Vector2 screen, bool isDouble)
        {
            var id = binder.Pick(viewCamera, screen);
            if (id == null)
            {
                if (!isDouble) Select(null, false);
                return;
            }
            Select(id, true);
        }

        public void Select(string id, bool fly)
        {
            selected = id;
            binder.Select(id);
            hud.Select(id);
            if (id != null && fly && !Walking && binder.Assets.TryGetValue(id, out var asset))
            {
                float radius = Mathf.Max(asset.Bounds.extents.magnitude, SiteModel.IsSection(id) ? 4f : 6f);
                var target = new Vector3(asset.Bounds.center.x, asset.GroundY + Mathf.Min(asset.Bounds.size.y * 0.45f, 12f), asset.Bounds.center.z);
                float yaw = orbit.yaw;
                // The machine's cutaway faces the walkway (+Z): view the package and its sections from that side.
                if (id == SiteModel.Package || SiteModel.IsSection(id))
                {
                    float off = Mathf.DeltaAngle(180f, yaw);
                    if (Mathf.Abs(off) > 55f) yaw = yaw - off + Mathf.Sign(off) * 35f;
                }
                // The skid's bounds run along its gas line to the package, so aim at the skid itself, from the
                // side away from the package (Blender's skid centre 6, 14 is Unity -6, -14).
                if (id == "fuel_gas_skid")
                {
                    target = new Vector3(-6f, asset.GroundY + 1.6f, -14f);
                    radius = 6.5f;
                    float off = Mathf.DeltaAngle(20f, yaw);
                    if (Mathf.Abs(off) > 50f) yaw = 20f + Mathf.Sign(off) * 40f;
                }
                // The switchyard is wide and low: come in closer than its size asks for, from the breaker cabinet's side.
                if (id == SiteModel.Switchyard)
                {
                    radius = 15f;
                    float off = Mathf.DeltaAngle(180f, yaw);
                    if (Mathf.Abs(off) > 50f) yaw = 180f + Mathf.Sign(off) * 35f;
                }
                // The generator breaker's position plate faces away from the turbine (export_switchyard_unity.py).
                if (id == SiteModel.GeneratorBreaker)
                {
                    radius = 4.5f;
                    float off = Mathf.DeltaAngle(242f, yaw);
                    if (Mathf.Abs(off) > 40f) yaw = 242f + Mathf.Sign(off) * 30f;
                }
                orbit.FlyTo(target, yaw, Mathf.Clamp(orbit.pitch, 14f, 32f), orbit.FitDistance(radius, 1.5f));
            }
        }

        // ------------------------------------------------------------------ per frame

        void Update()
        {
            if (PointerInput.KeyDown(KeyCode.Escape))
            {
                if (hud.SettingsOpen) hud.ToggleSettings();
                else Select(null, false);
            }
            // A click on the site takes the keyboard back from a name field, or W, A, S and D would go into the name.
            if (hud.Typing && PointerInput.Pressed(0) && !hud.IsOverHud(PointerInput.Position)) hud.StopTyping();
            if (!hud.SettingsOpen && !hud.Typing)
            {
                if (PointerInput.KeyDown(KeyCode.F)) FrameSite();
                if (PointerInput.KeyDown(KeyCode.V)) SetWalk(!Walking);
                if (!Walking && PointerInput.KeyDown(KeyCode.T)) { orbit.SetTour(!orbit.Touring); nextTourStop = 0f; }
                if (cutaway != null && cutaway.IsOpen && parts != null && parts.Bound)
                {
                    if (PointerInput.KeyDown(KeyCode.X)) SetExploded(!parts.Exploded);
                    if (PointerInput.KeyDown(KeyCode.G) && gasPath != null) SetGasPath(!gasPath.Requested);
                }
            }

            // The package roof stays put in the site view: the see-through shell already shows the machine.
            if (package != null) package.Drive(Walking ? walker.transform.position : (Vector3?)null, false);
            UpdateCutaway();
            if (controlRoom != null) controlRoom.Drive(Walking ? walker.transform.position : (Vector3?)null, selected == SiteModel.ControlRoom);
            UpdateFilterHouse();
            if (parts != null && parts.Moving) binder.RefreshSections();

            // Hover highlight, a few times a second (raycasts against the asset meshes).
            if (Time.unscaledTime - lastHover > 0.06f)
            {
                lastHover = Time.unscaledTime;
                var pointer = PointerInput.Position;
                // Walking, the highlight follows the equipment in reach; otherwise whatever is under the pointer.
                if (Walking) binder.Hover(walker.Nearby);
                else binder.Hover(orbit.IsDragging || hud.IsOverHud(pointer) ? null : binder.Pick(viewCamera, pointer));
                hud.SetPrompt(Walking && walker.Nearby != null ? walker.Nearby : null);
            }

            // Apply twin state to the HUD and the scene at most 12 times a second.
            if (dirty && Time.unscaledTime - lastRender > 0.08f)
            {
                dirty = false;
                lastRender = Time.unscaledTime;
                bool open = link.Status == LinkStatus.Replaying || (link.Status == LinkStatus.Open && link.State.BusConnected);
                views = SiteModel.Evaluate(link.State, open);
                hud.Render(link.State, views, open);
                binder.SetTones(views);
                var latest = link.State.Latest;
                if (plume != null) plume.Drive(SiteModel.IsRunning(latest), latest?.Tag("TTXM"));
                if (parts != null) parts.Drive(SiteModel.IsRunning(latest));
                if (gasPath != null) gasPath.Drive(latest);
                if (fuelFlow != null) fuelFlow.Drive(latest);
                if (generatorRotor != null) generatorRotor.Drive(SiteModel.IsRunning(latest));
                if (lineBreaker != null) lineBreaker.Drive(latest);
                if (generatorBreaker != null) generatorBreaker.Drive(latest);
                if (crews != null) crews.Render(link.State);
                if (screens != null) screens.Render(link.State, open, link.ActiveMode == LinkMode.Replay);
            }

            if (sun != null) hud.SetSunLabel(sun.Label);

            if (!Walking && orbit.Touring && Time.unscaledTime >= nextTourStop)
            {
                nextTourStop = Time.unscaledTime + tourStep;
                tourIndex = (tourIndex + 1) % (SiteModel.Order.Length + 1);
                if (tourIndex == SiteModel.Order.Length) { Select(null, false); FrameSite(); }
                else Select(SiteModel.Order[tourIndex], true);
            }
        }
    }
}
