using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace TurbineIQ
{
    /// <summary>
    /// A building the field operator can walk into (a GLB placed in the worksite by the scene builder, with nodes named
    /// by a prefix: "{prefix}shell", "{prefix}roof", "{prefix}interior", "{prefix}door_N", "{prefix}light_N"). Doors swing
    /// open as the operator walks up, the roof steps aside while they are inside, and the lights come on nearby.
    /// </summary>
    public abstract class WalkInBuilding : MonoBehaviour
    {
        [Tooltip("The instantiated building GLB.")]
        public Transform building;
        public float doorReach = 2.4f;
        public float doorAngle = 100f;
        public float doorSpeed = 170f;
        public float lightRange = 8f;
        // Bright enough to read the inside against the desert daylight (URP falls off with distance squared).
        public float lightIntensity = 6f;

        sealed class Door
        {
            public Transform Leaf;
            public Quaternion Closed;
            public Vector3 Center;
            public float Sign;
            public float Angle;
        }

        readonly List<Door> doors = new List<Door>();
        readonly List<Light> lights = new List<Light>();
        Renderer[] roof = new Renderer[0];
        Bounds room, inside;
        RoofMode roofMode = RoofMode.Shown;

        enum RoofMode { Shown, ShadowsOnly, Hidden }

        /// <summary>Node name prefix in the GLB, such as "cr_".</summary>
        protected abstract string Prefix { get; }
        /// <summary>Name of the instantiated GLB in the scene, used when <see cref="building"/> is not set.</summary>
        protected abstract string BuildingName { get; }
        /// <summary>Label for the lights in the hierarchy.</summary>
        protected abstract string Label { get; }

        public bool Bound { get; private set; }
        /// <summary>Everything the building model draws outside, steps and fittings included.</summary>
        public Bounds Room => room;
        /// <summary>The inside: floor, the walls' inner faces and the fittings.</summary>
        public Bounds Interior => inside;
        public bool OperatorInside { get; private set; }
        public int DoorCount => doors.Count;

        protected static Transform FindDeep(Transform parent, string name)
        {
            if (parent.name == name) return parent;
            foreach (Transform child in parent)
            {
                var hit = FindDeep(child, name);
                if (hit != null) return hit;
            }
            return null;
        }

        protected Transform Node(string suffix) => FindDeep(building, Prefix + suffix);

        protected static bool TryBounds(Transform root, out Bounds bounds)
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

        protected static Vector3 Flat(Vector3 v) => new Vector3(v.x, 0f, v.z);

        public bool Bind()
        {
            if (Bound) return true;
            if (building == null)
            {
                var found = GameObject.Find(BuildingName);
                if (found != null) building = found.transform;
            }
            if (building == null) return false;
            var shell = Node("shell");
            if (shell == null || !TryBounds(shell, out room)) return false;

            var interior = Node("interior");
            if (interior == null || !TryBounds(interior, out inside)) inside = room;
            var roofNode = Node("roof");
            roof = roofNode != null ? roofNode.GetComponentsInChildren<Renderer>() : new Renderer[0];

            for (int k = 0; ; k++)
            {
                var leaf = Node($"door_{k}");
                if (leaf == null) break;
                if (!TryBounds(leaf, out var leafBounds)) continue;
                var door = new Door { Leaf = leaf, Closed = leaf.rotation, Center = leafBounds.center };
                // Swing outward: pick the turn that carries the leaf away from the middle of the building.
                var arm = leafBounds.center - leaf.position;
                var turned = leaf.position + Quaternion.AngleAxis(90f, Vector3.up) * arm;
                door.Sign = Flat(turned - room.center).sqrMagnitude > Flat(leafBounds.center - room.center).sqrMagnitude ? 1f : -1f;
                doors.Add(door);
            }

            for (int k = 0; ; k++)
            {
                var marker = Node($"light_{k}");
                if (marker == null) break;
                var go = new GameObject($"{Label} light {k}");
                go.transform.SetParent(building, false);
                go.transform.position = marker.position;
                var light = go.AddComponent<Light>();
                light.type = LightType.Point;
                light.range = lightRange;
                light.intensity = lightIntensity;
                light.color = new Color(1f, 0.96f, 0.9f);
                light.shadows = LightShadows.None;
                light.enabled = false;
                lights.Add(light);
            }

            BindExtras();
            Bound = true;
            return true;
        }

        /// <summary>Building-specific markers and materials, after the shared parts are bound.</summary>
        protected virtual void BindExtras() { }

        /// <summary>True for a point inside the walls (from the floor to under the roof).</summary>
        public bool Contains(Vector3 point)
        {
            // The interior (floor, walls' inner faces, fittings), so steps and landings outside don't count.
            var inner = inside;
            inner.Expand(new Vector3(-0.1f, 0f, -0.1f));
            return point.x > inner.min.x && point.x < inner.max.x && point.z > inner.min.z && point.z < inner.max.z && point.y > inner.min.y - 0.5f && point.y < inner.max.y;
        }

        /// <summary>Horizontal distance from a point to the building's walls (0 inside).</summary>
        public float DistanceTo(Vector3 point)
        {
            var closest = room.ClosestPoint(point);
            return Flat(closest - point).magnitude;
        }

        /// <summary>
        /// Per frame: doors follow the walking operator (null when not walking); the roof steps aside while they are
        /// inside, or while the building is selected in the site view so the camera can look in.
        /// </summary>
        public void Drive(Vector3? walker, bool selected)
        {
            if (!Bound) return;
            float step = doorSpeed * Time.deltaTime;
            foreach (var door in doors)
            {
                bool open = walker != null && Flat(walker.Value - door.Center).magnitude < doorReach;
                float target = open ? doorAngle : 0f;
                if (Mathf.Approximately(door.Angle, target)) continue;
                door.Angle = Mathf.MoveTowards(door.Angle, target, step);
                door.Leaf.rotation = Quaternion.AngleAxis(door.Sign * door.Angle, Vector3.up) * door.Closed;
            }

            OperatorInside = walker != null && Contains(walker.Value);
            var mode = OperatorInside ? RoofMode.ShadowsOnly : selected && walker == null ? RoofMode.Hidden : RoofMode.Shown;
            if (mode != roofMode)
            {
                roofMode = mode;
                foreach (var renderer in roof)
                {
                    renderer.enabled = mode != RoofMode.Hidden;
                    renderer.shadowCastingMode = mode == RoofMode.ShadowsOnly ? ShadowCastingMode.ShadowsOnly : ShadowCastingMode.On;
                }
            }

            bool lit = selected || (walker != null && Flat(walker.Value - room.center).magnitude < room.extents.magnitude + 6f);
            foreach (var light in lights) if (light.enabled != lit) light.enabled = lit;
        }
    }
}
