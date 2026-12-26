using System.Collections.Generic;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>One worksite asset from worksite.glb, found by its object name (the twin asset id).</summary>
    public sealed class SiteAsset
    {
        public string Id;
        public Transform Root;
        public Bounds Bounds;
        public Vector3 Anchor;     // where the floating label sits
        public float GroundY;
        public Collider[] Colliders;
        public RingMarker Ring;
        /// <summary>For a section inside the gas turbine package, the package id; null for worksite assets.</summary>
        public string Parent;
        /// <summary>False while it can't be picked or walked up to (sections while the package is closed, the package while open).</summary>
        public bool Enabled = true;
    }

    /// <summary>
    /// Binds the baked worksite model to twin asset ids: finds each asset by name, adds picking colliders,
    /// and draws the ground rings that show selection, hover and display-band tone.
    /// </summary>
    public sealed class SiteBinder : MonoBehaviour
    {
        [Tooltip("The instantiated worksite.glb.")]
        public Transform worksite;
        [Tooltip("Transparent, vertex-coloured material for ground rings (TurbineIQ/Ring).")]
        public Material ringMaterial;
        public Color selectColor = new Color(0.25f, 0.62f, 1f);

        public readonly Dictionary<string, SiteAsset> Assets = new Dictionary<string, SiteAsset>();
        /// <summary>Everything in the asset list, the switchyard included.</summary>
        public Bounds SiteBounds { get; private set; }
        /// <summary>The generating plant without the switchyard: what the opening view and the walking operator face.</summary>
        public Bounds PlantBounds { get; private set; }
        public string Selected { get; private set; }
        public string Hovered { get; private set; }

        Collider ground;
        readonly Dictionary<string, Tone> tones = new Dictionary<string, Tone>();

        void Awake()
        {
            if (worksite == null)
            {
                var found = GameObject.Find("worksite");
                if (found != null) worksite = found.transform;
            }
            if (worksite == null)
            {
                Debug.LogError("TurbineIQ: no worksite model in the scene. Run TurbineIQ > Build worksite scene.");
                return;
            }
            Bind();
        }

        static Transform FindDeep(Transform parent, string name)
        {
            if (parent.name == name) return parent;
            foreach (Transform child in parent)
            {
                var hit = FindDeep(child, name);
                if (hit != null) return hit;
            }
            return null;
        }

        static bool TryBounds(Transform root, out Bounds bounds)
        {
            bounds = default;
            bool any = false;
            foreach (var renderer in root.GetComponentsInChildren<Renderer>())
            {
                if (!any) { bounds = renderer.bounds; any = true; }
                else bounds.Encapsulate(renderer.bounds);
            }
            return any;
        }

        static Collider[] AddColliders(Transform root)
        {
            var colliders = new List<Collider>();
            foreach (var filter in root.GetComponentsInChildren<MeshFilter>())
            {
                var collider = filter.GetComponent<MeshCollider>();
                // The scene builder adds these at edit time so the player bakes them (imported meshes may not be readable).
                if (collider == null) collider = filter.gameObject.AddComponent<MeshCollider>();
                if (collider.sharedMesh == null) collider.sharedMesh = filter.sharedMesh;
                colliders.Add(collider);
            }
            return colliders.ToArray();
        }

        static Collider First(Collider[] colliders) => colliders.Length > 0 ? colliders[0] : null;

        void Bind()
        {
            var yard = FindDeep(worksite, "yard");
            if (yard != null) ground = First(AddColliders(yard));
            var terrain = FindDeep(worksite, "terrain");
            if (terrain != null && ground == null) ground = First(AddColliders(terrain));

            bool anyBounds = false;
            Bounds site = default, plant = default;
            foreach (var id in SiteModel.Order)
            {
                var root = FindDeep(worksite, id);
                if (root == null || !TryBounds(root, out var bounds))
                {
                    Debug.LogWarning($"TurbineIQ: asset '{id}' is not in the worksite model.");
                    continue;
                }
                var asset = new SiteAsset { Id = id, Root = root, Bounds = bounds, Colliders = AddColliders(root) };
                asset.GroundY = GroundHeight(bounds.center, bounds.min.y);
                asset.Anchor = new Vector3(bounds.center.x, bounds.max.y + Mathf.Clamp(bounds.size.y * 0.08f, 0.6f, 2.5f), bounds.center.z);
                float radius = Mathf.Max(bounds.extents.x, bounds.extents.z) * 1.12f + 1.2f;
                asset.Ring = RingMarker.Create(transform, $"{id} ring", new Vector3(bounds.center.x, asset.GroundY + 0.06f, bounds.center.z), radius, ringMaterial);
                Assets[id] = asset;
                if (!anyBounds) { site = plant = bounds; anyBounds = true; }
                else
                {
                    site.Encapsulate(bounds);
                    if (id != SiteModel.Switchyard) plant.Encapsulate(bounds);
                }
            }
            SiteBounds = anyBounds ? site : new Bounds(Vector3.zero, Vector3.one * 60f);
            PlantBounds = anyBounds ? plant : SiteBounds;
        }

        /// <summary>
        /// Registers the machine sections inside the gas turbine package (from gas_turbine_internals.glb) as assets
        /// that start disabled. Their rings sit on the enclosure floor, at most as wide as the enclosure.
        /// </summary>
        public void BindSections(Transform internals)
        {
            if (internals == null) return;
            Assets.TryGetValue(SiteModel.Package, out var package);
            foreach (var id in SiteModel.Sections)
            {
                var root = FindDeep(internals, id);
                if (root == null || !TryBounds(root, out var bounds))
                {
                    Debug.LogWarning($"TurbineIQ: section '{id}' is not in the turbine model.");
                    continue;
                }
                var asset = new SiteAsset { Id = id, Root = root, Bounds = bounds, Colliders = AddColliders(root), Parent = SiteModel.Package, Enabled = false };
                float floor = package != null ? package.Bounds.min.y + 0.08f : GroundHeight(bounds.center, bounds.min.y) + 0.06f;
                asset.GroundY = floor;
                asset.Anchor = new Vector3(bounds.center.x, bounds.max.y + 0.6f, bounds.center.z);
                float radius = Mathf.Min(Mathf.Max(bounds.extents.x, bounds.extents.z) * 1.05f + 0.4f, 2.9f);
                asset.Ring = RingMarker.Create(transform, $"{id} ring", new Vector3(bounds.center.x, floor, bounds.center.z), radius, ringMaterial);
                Assets[id] = asset;
            }
        }

        /// <summary>
        /// Recomputes where the package's sections are after they moved (exploded view), so their rings, labels and
        /// camera framing follow. The ring stays on the enclosure floor.
        /// </summary>
        public void RefreshSections()
        {
            foreach (var asset in Assets.Values)
            {
                if (asset.Parent != SiteModel.Package || !TryBounds(asset.Root, out var bounds)) continue;
                asset.Bounds = bounds;
                asset.Anchor = new Vector3(bounds.center.x, bounds.max.y + 0.6f, bounds.center.z);
                var ring = asset.Ring.transform.position;
                asset.Ring.transform.position = new Vector3(bounds.center.x, ring.y, bounds.center.z);
            }
        }

        /// <summary>Opens or closes the package for picking: sections become the targets while it is open.</summary>
        public void SetPackageOpen(bool open)
        {
            foreach (var asset in Assets.Values)
            {
                if (asset.Parent == SiteModel.Package) asset.Enabled = open;
                else if (asset.Id == SiteModel.Package) asset.Enabled = !open;
            }
            if (!open && SiteModel.IsSection(Hovered)) Hovered = null;
            Refresh();
        }

        float GroundHeight(Vector3 center, float fallback)
        {
            if (ground == null) return fallback;
            var ray = new Ray(new Vector3(center.x, 500f, center.z), Vector3.down);
            return ground.Raycast(ray, out var hit, 1000f) ? hit.point.y : fallback;
        }

        /// <summary>The asset under a screen point, or null.</summary>
        public string Pick(Camera camera, Vector2 screen)
        {
            var ray = camera.ScreenPointToRay(screen);
            string best = null;
            float bestDistance = float.MaxValue;
            foreach (var asset in Assets.Values)
            {
                if (!asset.Enabled) continue;
                foreach (var collider in asset.Colliders)
                {
                    if (collider.Raycast(ray, out var hit, 5000f) && hit.distance < bestDistance)
                    {
                        bestDistance = hit.distance;
                        best = asset.Id;
                    }
                }
            }
            return best;
        }

        public void SetTones(Dictionary<string, SiteAssetView> views)
        {
            foreach (var view in views.Values) tones[view.Id] = view.Tone;
            Refresh();
        }

        public void Select(string id)
        {
            Selected = id != null && Assets.ContainsKey(id) ? id : null;
            Refresh();
        }

        public void Hover(string id)
        {
            if (Hovered == id) return;
            Hovered = id;
            Refresh();
        }

        void Refresh()
        {
            foreach (var asset in Assets.Values)
            {
                tones.TryGetValue(asset.Id, out var tone);
                if (!asset.Enabled && asset.Id != Selected) asset.Ring.Hide();
                else if (asset.Id == Selected) asset.Ring.Show(selectColor, 1f, true);
                else if (tone == Tone.Watch || tone == Tone.Alert) asset.Ring.Show(SiteModel.ToneColor(tone), asset.Id == Hovered ? 0.9f : 0.6f, tone == Tone.Alert);
                else if (asset.Id == Hovered) asset.Ring.Show(Color.white, 0.45f, false);
                else asset.Ring.Hide();
            }
        }
    }
}
