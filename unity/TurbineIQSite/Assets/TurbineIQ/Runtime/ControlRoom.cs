using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace TurbineIQ
{
    /// <summary>
    /// The enclosable control room (control_room.glb, placed in the worksite by the scene builder). Doors swing open
    /// as the field operator walks up, the roof steps aside while they are inside (or while the room is selected from
    /// the site view), and the ceiling lights come on.
    /// </summary>
    public sealed class ControlRoom : MonoBehaviour
    {
        [Tooltip("The instantiated control_room.glb.")]
        public Transform building;
        [Tooltip("Transparent material for the window glass. Optional.")]
        public Material glassMaterial;
        public float doorReach = 2.4f;
        public float doorAngle = 100f;
        public float doorSpeed = 170f;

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

        public bool Bound { get; private set; }
        /// <summary>Where the operator stands at the desk, and the way they face (toward the video wall).</summary>
        public Vector3 Stand { get; private set; }
        public Vector3 StandForward { get; private set; } = Vector3.forward;
        /// <summary>The unit control console, where the operator's hands go when a unit command is sent.</summary>
        public Vector3 Console { get; private set; }
        public Bounds Room => room;
        public bool OperatorInside { get; private set; }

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

        public bool Bind()
        {
            if (building == null)
            {
                var found = GameObject.Find("control_room_building");
                if (found != null) building = found.transform;
            }
            if (building == null) return false;
            var shell = FindDeep(building, "cr_shell");
            if (shell == null || !TryBounds(shell, out room)) return false;

            var interior = FindDeep(building, "cr_interior");
            if (interior == null || !TryBounds(interior, out inside)) inside = room;
            var roofNode = FindDeep(building, "cr_roof");
            roof = roofNode != null ? roofNode.GetComponentsInChildren<Renderer>() : new Renderer[0];

            for (int k = 0; ; k++)
            {
                var leaf = FindDeep(building, $"cr_door_{k}");
                if (leaf == null) break;
                if (!TryBounds(leaf, out var leafBounds)) continue;
                var door = new Door { Leaf = leaf, Closed = leaf.rotation, Center = leafBounds.center };
                // Swing outward: pick the turn that carries the leaf away from the middle of the building.
                var arm = leafBounds.center - leaf.position;
                var turned = leaf.position + Quaternion.AngleAxis(90f, Vector3.up) * arm;
                door.Sign = Flat(turned - room.center).sqrMagnitude > Flat(leafBounds.center - room.center).sqrMagnitude ? 1f : -1f;
                doors.Add(door);
            }

            var glass = FindDeep(building, "cr_glass");
            if (glass != null && glassMaterial != null)
                foreach (var renderer in glass.GetComponentsInChildren<Renderer>())
                {
                    renderer.sharedMaterial = glassMaterial;
                    renderer.shadowCastingMode = ShadowCastingMode.Off;
                }

            for (int k = 0; ; k++)
            {
                var marker = FindDeep(building, $"cr_light_{k}");
                if (marker == null) break;
                var go = new GameObject($"Control room light {k}");
                go.transform.SetParent(building, false);
                go.transform.position = marker.position;
                var light = go.AddComponent<Light>();
                light.type = LightType.Point;
                light.range = 8f;
                // Bright enough to read the room against the desert light through the windows (URP falls off with distance squared).
                light.intensity = 6f;
                light.color = new Color(1f, 0.96f, 0.9f);
                light.shadows = LightShadows.None;
                light.enabled = false;
                lights.Add(light);
            }

            var stand = FindDeep(building, "cr_stand");
            var wall = FindDeep(building, "cr_screen_wall_1");
            Stand = stand != null ? stand.position : room.center;
            var forward = wall != null ? Flat(wall.position - Stand) : Vector3.forward;
            StandForward = forward.sqrMagnitude > 1e-4f ? forward.normalized : Vector3.forward;
            var console = FindDeep(building, "cr_screen_console");
            Console = console != null ? console.position : Stand + StandForward;

            Bound = true;
            return true;
        }

        static Vector3 Flat(Vector3 v) => new Vector3(v.x, 0f, v.z);

        /// <summary>True for a point inside the room's walls (from the floor to under the roof).</summary>
        public bool Contains(Vector3 point)
        {
            // The interior (floor, walls' inner faces, furniture), so the door steps outside don't count.
            var inner = inside;
            inner.Expand(new Vector3(-0.1f, 0f, -0.1f));
            return point.x > inner.min.x && point.x < inner.max.x && point.z > inner.min.z && point.z < inner.max.z && point.y > inner.min.y - 0.5f && point.y < inner.max.y;
        }

        /// <summary>
        /// Per frame: doors follow the walking operator (null when not walking); the roof steps aside while they are
        /// inside, or while the room is selected in the site view so the camera can look in.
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
                // Ease the last few degrees so the leaf settles instead of stopping dead.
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
