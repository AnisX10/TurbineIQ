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
        [Tooltip("Soft particle material for the stack haze (URP Particles/Unlit). Optional.")]
        public Material plumeMaterial;
        public bool introFlight = true;
        public float tourStep = 9f;

        Camera viewCamera;
        StackPlume plume;
        WalkController walker;
        Dictionary<string, SiteAssetView> views = new Dictionary<string, SiteAssetView>();
        string selected;
        bool dirty = true;
        float lastRender = -1f, lastHover, nextTourStop;
        int tourIndex = -1;

        public bool Walking => walker != null && walker.Active;
        public WalkController Walker => walker;

        void Awake()
        {
            QualitySettings.vSyncCount = 1;
            Application.targetFrameRate = -1;
            if (link == null) link = FindAnyObjectByType<TwinLink>();
            if (binder == null) binder = FindAnyObjectByType<SiteBinder>();
            if (orbit == null) orbit = FindAnyObjectByType<OrbitCamera>();
            if (hud == null) hud = FindAnyObjectByType<WorksiteHud>();
            if (sun == null) sun = FindAnyObjectByType<SunController>();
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
            hud.SunChanged += (follow, hour) => sun.SetMode(follow, hour);
            hud.QualityChanged += ApplyQuality;
            hud.WalkChanged += SetWalk;

            walker = WalkController.Create(transform, binder, viewCamera);
            walker.PointerBlocked = hud.IsOverHud;
            walker.KeysBlocked = () => hud.Typing;
            walker.Clicked += screen => OnClicked(screen, false);
            walker.Inspect += id => Select(id, false);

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
        }

        // Low enough that a band of sky shows above the far desert (the view is 38 degrees tall).
        const float OverviewPitch = 14f;

        void OpeningShot()
        {
            var bounds = binder.SiteBounds;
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
            hud.SetLink(link.Status, link.ActiveMode, link.LastError);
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
                float radius = Mathf.Max(asset.Bounds.extents.magnitude, 6f);
                var target = new Vector3(asset.Bounds.center.x, asset.GroundY + Mathf.Min(asset.Bounds.size.y * 0.45f, 12f), asset.Bounds.center.z);
                orbit.FlyTo(target, orbit.yaw, Mathf.Clamp(orbit.pitch, 14f, 32f), orbit.FitDistance(radius, 1.5f));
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
            if (!hud.SettingsOpen && !hud.Typing)
            {
                if (PointerInput.KeyDown(KeyCode.F)) FrameSite();
                if (PointerInput.KeyDown(KeyCode.V)) SetWalk(!Walking);
                if (!Walking && PointerInput.KeyDown(KeyCode.T)) { orbit.SetTour(!orbit.Touring); nextTourStop = 0f; }
            }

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
                bool open = link.Status == LinkStatus.Open || link.Status == LinkStatus.Replaying;
                views = SiteModel.Evaluate(link.State, open);
                hud.Render(link.State, views);
                binder.SetTones(views);
                var latest = link.State.Latest;
                if (plume != null) plume.Drive(SiteModel.IsRunning(latest), latest?.Tag("TTXM"));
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
