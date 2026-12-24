using System.Collections.Generic;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// The maintenance crews in the scene (synthetic roster): two people and a ground ring where each crew is. Available
    /// crews wait beside the control room; a crew on a wash stands at the package's cold-end door, one on a filter change
    /// at the foot of the filter house stair. Off shift or absent crews are not drawn. The place shows what the board
    /// says, not a tracked position.
    /// </summary>
    public sealed class CrewMarkers : MonoBehaviour
    {
        public sealed class Marker
        {
            public string Name, Text, AssetId;
            public bool Visible, Working;
            public Vector3 Anchor;
            internal Transform Root;
            internal RingMarker Ring;
            internal readonly List<Animator> Animators = new List<Animator>();
            internal string Place;
            internal float NextAction;
        }

        static readonly int SpeedId = Animator.StringToHash("Speed");
        static readonly int OperateId = Animator.StringToHash("Operate");
        static readonly Color WorkingColor = new Color(0.94f, 0.51f, 0.16f), WaitingColor = new Color(0.55f, 0.75f, 0.95f);
        // Foot of the filter house stair (Blender -3.6, -8.75; Blender x, y, z is Unity -x, z, -y), beside the first tread.
        static readonly Vector3 FilterStair = new Vector3(3.6f, 0.36f, 8.75f);

        readonly List<Marker> markers = new List<Marker>();
        SiteBinder binder;
        WorksiteHud hud;
        Material ringMaterial;

        public IReadOnlyList<Marker> Markers => markers;

        public static CrewMarkers Create(Transform host, SiteBinder binder, WorksiteHud hud)
        {
            var crews = host.gameObject.AddComponent<CrewMarkers>();
            crews.binder = binder;
            crews.hud = hud;
            crews.ringMaterial = binder.ringMaterial;
            return crews;
        }

        public void Render(TwinState state)
        {
            for (int i = 0; i < state.Crews.Count; i++)
            {
                var crew = state.Crews[i];
                var marker = markers.Find(m => m.Name == crew.Name);
                if (marker == null) markers.Add(marker = Build(crew.Name));
                var order = state.Order(crew.WorkOrder);
                marker.Visible = crew.OnSite;
                marker.Working = crew.State == "working";
                marker.Text = WorksiteHud.CrewText(crew, state);
                marker.AssetId = !marker.Working || order == null ? SiteModel.ControlRoom : order.Kind == "filter_change" ? SiteModel.FilterHouse : SiteModel.Package;
                Move(marker, marker.Working && order != null ? order.Kind : "waiting", i);
                marker.Root.gameObject.SetActive(marker.Visible);
                if (marker.Visible) marker.Ring.Show(marker.Working ? WorkingColor : WaitingColor, 0.9f, marker.Working);
                else marker.Ring.Hide();
            }
            // A crew that is no longer on the roster (another session's API) leaves the scene.
            foreach (var marker in markers)
                if (!state.Crews.Exists(c => c.Name == marker.Name))
                {
                    marker.Visible = false;
                    marker.Root.gameObject.SetActive(false);
                    marker.Ring.Hide();
                }
            hud.SetCrewMarkers(markers);
        }

        Marker Build(string crewName)
        {
            var root = new GameObject("Crew " + crewName).transform;
            root.SetParent(transform, false);
            var marker = new Marker { Name = crewName, Root = root };
            var prefab = Resources.Load<GameObject>("TurbineIQOperator");
            // Two people half turned to each other.
            for (int k = 0; k < 2; k++)
            {
                var person = new GameObject("Person " + k).transform;
                person.SetParent(root, false);
                person.localPosition = new Vector3(k == 0 ? -0.55f : 0.55f, 0f, 0f);
                person.localRotation = Quaternion.Euler(0f, k == 0 ? 35f : -35f, 0f);
                if (prefab != null)
                {
                    var character = Instantiate(prefab, person, false);
                    foreach (var c in character.GetComponentsInChildren<Collider>()) DestroyImmediate(c);
                    var animator = character.GetComponentInChildren<Animator>();
                    if (animator != null) marker.Animators.Add(animator);
                }
                else WalkController.BuildPlaceholder(person, out _, out _, out _, out _);
            }
            WalkController.SetLayer(root);
            marker.Ring = RingMarker.Create(transform, $"crew {crewName} ring", Vector3.zero, 1.6f, ringMaterial);
            return marker;
        }

        void Move(Marker marker, string place, int index)
        {
            if (marker.Place == place) return;
            marker.Place = place;
            Vector3 spot, face;
            if (place == "filter_change")
            {
                spot = FilterStair;
                face = binder.Assets.TryGetValue(SiteModel.FilterHouse, out var house) ? house.Bounds.center - spot : Vector3.back;
            }
            else if (place == "offline_wash" && binder.Assets.TryGetValue(SiteModel.Package, out var package))
            {
                // Outside the cold-end door, clear of its swing and of the stair tower's columns.
                var door = GameObject.Find("gt_door_0");
                var leaf = door != null ? door.GetComponentInChildren<Renderer>().bounds.center : package.Bounds.center + Vector3.forward * package.Bounds.extents.z;
                var outward = new Vector3(0f, 0f, Mathf.Sign(leaf.z - package.Bounds.center.z));
                spot = leaf + outward * 2.2f + Vector3.left * 1.8f;
                face = -outward;
            }
            else
            {
                var toward = Vector3.forward;
                spot = binder.PlantBounds.center;
                if (binder.Assets.TryGetValue(SiteModel.ControlRoom, out var room))
                {
                    // On the plant side of the control room, clear of where the walking operator starts.
                    toward = new Vector3(0f, 0f, Mathf.Sign(binder.PlantBounds.center.z - room.Bounds.center.z));
                    spot = room.Bounds.center + toward * (room.Bounds.extents.z + 1.6f) + Vector3.right * (4f - 3f * index);
                }
                face = toward;
            }
            if (Physics.Raycast(new Vector3(spot.x, spot.y + 1.2f, spot.z), Vector3.down, out var hit, 12f)) spot.y = hit.point.y;
            face.y = 0f;
            marker.Root.SetPositionAndRotation(spot, face.sqrMagnitude > 1e-4f ? Quaternion.LookRotation(face) : Quaternion.identity);
            marker.Ring.transform.position = spot + Vector3.up * 0.06f;
            marker.Anchor = spot + Vector3.up * 2.3f;
        }

        void Update()
        {
            // A working crew uses the operator's button-pushing animation now and then, one person at a time.
            foreach (var marker in markers)
            {
                if (!marker.Visible || !marker.Working || marker.Animators.Count == 0 || Time.unscaledTime < marker.NextAction) continue;
                marker.NextAction = Time.unscaledTime + Random.Range(4f, 7f);
                var animator = marker.Animators[Random.Range(0, marker.Animators.Count)];
                animator.SetFloat(SpeedId, 0f);
                foreach (var parameter in animator.parameters)
                    if (parameter.nameHash == OperateId) { animator.SetTrigger(OperateId); break; }
            }
        }
    }
}
