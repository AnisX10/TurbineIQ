using System.Collections.Generic;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// The parts of the machine inside the gas turbine package (gas_turbine_internals.glb, see
    /// models/export_turbine_unity.py): each section holds its casing, stationary vanes and rotating parts, all with
    /// their origin on the shaft axis. This spins the rotating parts while the twin reports the unit running and
    /// slides the sections apart for an exploded view.
    /// </summary>
    public sealed class TurbineParts : MonoBehaviour
    {
        [Tooltip("Visual rotor speed while running, in revolutions per second. Not the shaft speed: the real rotor turns thousands of rpm.")]
        public float spinRevsPerSecond = 0.5f;
        [Tooltip("Seconds to reach full visual speed, or to coast down.")]
        public float spinEase = 3f;
        public float explodeSeconds = 0.9f;

        /// <summary>Axial offsets along the shaft (metres, inlet to exhaust) for the exploded view.</summary>
        static readonly Dictionary<string, float> AxialOffset = new Dictionary<string, float>
        {
            { "gt_inlet", -2.4f }, { "gt_compressor", -1.0f }, { "gt_combustor", 0.5f }, { "gt_turbine", 2.0f },
        };

        /// <summary>Parts that stay on the shaft line when exploded; every other part of a section lifts like an upper casing half.</summary>
        static bool StaysOnShaft(string part) => part.EndsWith("_rotor") || part == "gt_combustor_liners" || part == "gt_turbine_exhaust";

        sealed class Part
        {
            public Transform Transform;
            public Vector3 BaseLocal;
            public Quaternion BaseRotation;
            public Vector3 SpinAxisLocal;
            public bool Spins, Lifts;
        }

        sealed class Section
        {
            public string Id;
            public Transform Transform;
            public Vector3 BaseWorld;
            public float Axial;
            public readonly List<Part> Parts = new List<Part>();
        }

        readonly List<Section> sections = new List<Section>();
        readonly List<Part> spinners = new List<Part>();
        Transform internals;
        Vector3 origin, unitX, unitY, unitZ, axis;
        float metresPerUnit = 1f, lift;
        float speed, targetSpeed, angle;
        float explode;

        public bool Bound { get; private set; }
        public bool Exploded { get; private set; }
        /// <summary>True while the machine is drawn (the package is open).</summary>
        public bool Shown => Bound && internals != null && internals.gameObject.activeInHierarchy;
        /// <summary>0 assembled, 1 fully exploded (eased); the gas path fades out as this rises.</summary>
        public float ExplodeAmount => explode * explode * (3f - 2f * explode);
        /// <summary>The shaft axis, inlet to exhaust (world).</summary>
        public Vector3 Axis => axis;
        public float MetresPerUnit => metresPerUnit;
        /// <summary>Set while a section moved this frame, so selection rings and labels can follow.</summary>
        public bool Moving { get; private set; }

        /// <summary>Finds the sections, parts and reference frame. Returns false for a model without them (older GLB).</summary>
        public bool Bind(Transform machine)
        {
            internals = machine;
            if (internals == null) return false;
            var frame = Find(internals, "gt_frame");
            var fx = Find(internals, "gt_frame_x");
            var fy = Find(internals, "gt_frame_y");
            var fz = Find(internals, "gt_frame_z");
            if (frame == null || fx == null || fy == null || fz == null)
            {
                Debug.LogWarning("TurbineIQ: the turbine model has no gt_frame; re-export it with models/export_turbine_unity.py for the exploded view and gas path.");
                return false;
            }
            origin = frame.position;
            unitX = fx.position - origin;
            unitY = fy.position - origin;
            unitZ = fz.position - origin;
            metresPerUnit = unitX.magnitude;
            axis = unitX.normalized;

            float rotorTop = float.MinValue, statorBottom = float.MaxValue;
            foreach (var id in SiteModel.Sections)
            {
                var t = Find(internals, id);
                if (t == null) continue;
                var section = new Section { Id = id, Transform = t, BaseWorld = t.position, Axial = AxialOffset.TryGetValue(id, out var a) ? a : 0f };
                foreach (Transform child in t)
                {
                    var part = new Part
                    {
                        Transform = child,
                        BaseLocal = child.localPosition,
                        BaseRotation = child.localRotation,
                        Spins = child.name.EndsWith("_rotor"),
                        Lifts = !StaysOnShaft(child.name),
                    };
                    if (part.Spins)
                    {
                        // Spin about the shaft axis through the part's own origin (exported on the axis).
                        part.SpinAxisLocal = Quaternion.Inverse(child.rotation) * axis;
                        spinners.Add(part);
                    }
                    section.Parts.Add(part);
                    if (TryBounds(child, out var b))
                    {
                        if (part.Spins) rotorTop = Mathf.Max(rotorTop, b.max.y);
                        else if (part.Lifts && (child.name.EndsWith("_stator") || child.name.EndsWith("_nozzles"))) statorBottom = Mathf.Min(statorBottom, b.min.y);
                    }
                }
                sections.Add(section);
            }
            var shaft = Find(internals, "gt_rotor");
            if (shaft != null)
                spinners.Add(new Part { Transform = shaft, BaseLocal = shaft.localPosition, BaseRotation = shaft.localRotation, SpinAxisLocal = Quaternion.Inverse(shaft.rotation) * axis, Spins = true });

            // Lift the stationary hardware just clear of the rotor blades, as when the upper casing half comes off.
            lift = rotorTop > float.MinValue && statorBottom < float.MaxValue ? Mathf.Clamp(rotorTop - statorBottom + 0.25f, 1.5f, 3.5f) : 2.5f;
            Bound = sections.Count > 0;
            return Bound;
        }

        /// <summary>Reference-model point (export script units, before the cutaway turn) to world.</summary>
        public Vector3 FromReference(Vector3 p) => origin + p.x * unitX + p.y * unitY + p.z * unitZ;

        /// <summary>Twin input: spin while the unit runs, coast down otherwise.</summary>
        public void Drive(bool running) => targetSpeed = running ? spinRevsPerSecond : 0f;

        public void SetExploded(bool on) => Exploded = on && Bound;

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

        static bool TryBounds(Transform root, out Bounds bounds)
        {
            bounds = default;
            bool any = false;
            foreach (var renderer in root.GetComponentsInChildren<Renderer>(true))
            {
                if (!any) { bounds = renderer.bounds; any = true; }
                else bounds.Encapsulate(renderer.bounds);
            }
            return any;
        }

        void Update()
        {
            Moving = false;
            if (!Bound) return;
            float dt = Time.deltaTime;

            // Rotor spin, eased so start-up and coast-down read as such.
            speed = Mathf.MoveTowards(speed, targetSpeed, dt * spinRevsPerSecond / Mathf.Max(0.1f, spinEase));
            if (speed > 0f && internals.gameObject.activeInHierarchy)
            {
                angle = Mathf.Repeat(angle + speed * 360f * dt, 360f);
                foreach (var part in spinners)
                    part.Transform.localRotation = part.BaseRotation * Quaternion.AngleAxis(angle, part.SpinAxisLocal);
            }

            float goal = Exploded ? 1f : 0f;
            if (Mathf.Approximately(explode, goal)) return;
            explode = Mathf.MoveTowards(explode, goal, dt / Mathf.Max(0.05f, explodeSeconds));
            float e = ExplodeAmount;
            foreach (var section in sections)
            {
                section.Transform.position = section.BaseWorld + axis * (section.Axial * e);
                foreach (var part in section.Parts)
                {
                    if (!part.Lifts) continue;
                    part.Transform.localPosition = part.BaseLocal;
                    part.Transform.position += Vector3.up * (lift * e);
                }
            }
            Moving = true;
        }
    }
}
