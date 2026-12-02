using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// The gas path through the machine, drawn as particles that follow it: air enters the bellmouth, is compressed
    /// through the compressor annulus, flows forward around the ten reverse-flow combustion cans, burns aft through the
    /// liners and transition pieces, expands through the turbine and leaves down the exhaust outlet.
    ///
    /// Driven by the twin: colour follows the measured temperatures (CTIM at the inlet, CTD at compressor discharge,
    /// TTXM at the exhaust). Firing temperature is not measured, so the combustor glow scales with fuel flow relative
    /// to the highest fuel flow seen this session. Flow speed scales with compressor discharge pressure (mass flow
    /// through a choked turbine is roughly proportional to it), relative to the highest CPD seen. Motion is slowed
    /// far below the real gas velocity so it can be followed. With the unit not running, the flow stops and fades.
    /// </summary>
    [RequireComponent(typeof(ParticleSystem))]
    public sealed class GasPathFlow : MonoBehaviour
    {
        public int count = 1100;
        [Tooltip("Visual speed at full flow, metres per second along the path.")]
        public float baseSpeed = 2.4f;
        public float particleSize = 0.075f;

        enum Kind { Annulus, Can, Down }
        enum Temp { Inlet, Discharge, Flame, Exhaust }

        /// <summary>
        /// Path stations in reference-model units (models/build_ge_6b03_reference.py, before the export's cutaway turn).
        /// Annulus: x, inner and outer radius. Can: x, can-centre radius, tube radius range. Down: exhaust outlet height
        /// (x is the outlet centre), radius range.
        /// </summary>
        struct Station
        {
            public Kind Kind;
            public float X, A, B, C;   // Annulus: x, rIn, rOut. Can: x, R, rhoMin, rhoMax. Down: z, rhoMin, rhoMax (x = ExhaustX).
            public float Speed;
            public Temp Temp;
            public Station(Kind kind, float x, float a, float b, float c, float speed, Temp temp)
            { Kind = kind; X = x; A = a; B = b; C = c; Speed = speed; Temp = temp; }
        }

        const float ExhaustX = 3.17f;
        const int Cans = 10;
        const float CanRadius = 1.39f;
        /// <summary>The export turns the machine 45° about its axis so the cutaway faces the walkway (CUT_TURN); the cans turn with it.</summary>
        const float CutTurn = 45f * Mathf.Deg2Rad;

        static readonly Station[] Path =
        {
            new Station(Kind.Annulus, -5.95f, 0.05f, 0.62f, 0f, 1.0f, Temp.Inlet),      // air drawn towards the bellmouth
            new Station(Kind.Annulus, -5.25f, 0.14f, 0.43f, 0f, 1.1f, Temp.Inlet),      // bellmouth throat
            new Station(Kind.Annulus, -4.20f, 0.27f, 0.72f, 0f, 1.0f, Temp.Inlet),      // inlet guide vanes
            new Station(Kind.Annulus, -4.02f, 0.28f, 0.67f, 0f, 0.9f, Temp.Inlet),      // compressor stage 1
            new Station(Kind.Annulus, -0.12f, 0.46f, 0.96f, 0f, 0.9f, Temp.Discharge),  // compressor discharge
            new Station(Kind.Can, 0.70f, CanRadius, 0.11f, 0.15f, 0.7f, Temp.Discharge), // around the can, aft end
            new Station(Kind.Can, -0.38f, CanRadius, 0.11f, 0.15f, 0.7f, Temp.Discharge), // reversed, at the can head
            new Station(Kind.Can, -0.24f, CanRadius, 0.00f, 0.08f, 0.8f, Temp.Flame),    // into the liner, burning
            new Station(Kind.Can, 0.47f, CanRadius, 0.00f, 0.07f, 1.0f, Temp.Flame),
            new Station(Kind.Can, 0.63f, CanRadius, 0.00f, 0.09f, 1.2f, Temp.Flame),     // transition piece
            new Station(Kind.Can, 0.94f, 1.08f, 0.00f, 0.065f, 1.4f, Temp.Flame),
            new Station(Kind.Can, 1.17f, 0.77f, 0.00f, 0.05f, 1.6f, Temp.Flame),         // first-stage nozzle entry
            new Station(Kind.Annulus, 1.32f, 0.43f, 0.84f, 0f, 1.7f, Temp.Flame),
            new Station(Kind.Annulus, 3.30f, 0.48f, 0.92f, 0f, 1.6f, Temp.Exhaust),     // last-stage buckets
            new Station(Kind.Down, -0.75f, 0.00f, 0.28f, 0f, 1.3f, Temp.Exhaust),       // exhaust outlet, top
            new Station(Kind.Down, -2.10f, 0.00f, 0.22f, 0f, 1.2f, Temp.Exhaust),       // exhaust outlet, bottom
        };

        struct Mote
        {
            public float S, Lane, Theta, Phi, Can, Size;
        }

        TurbineParts parts;
        ParticleSystem system;
        ParticleSystem.Particle[] buffer;
        Mote[] motes;
        float[] lengths;     // world length of each segment
        float total;
        bool requested = true;
        float visible, flow, targetFlow;
        double inletC = 25, dischargeC = 370, exhaustC = 560, fuel = 0, fuelMax = 0, cpd = 0, cpdMax = 0;
        bool running;

        public bool Requested => requested;

        public static GasPathFlow Create(Transform parent, TurbineParts parts, Material material)
        {
            var go = new GameObject("Gas path");
            go.transform.SetParent(parent, false);
            var ps = go.AddComponent<ParticleSystem>();
            ps.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
            var main = ps.main;
            main.loop = true;
            main.playOnAwake = false;
            main.simulationSpace = ParticleSystemSimulationSpace.World;
            main.startSpeed = 0f;
            main.startLifetime = 1000f;
            main.gravityModifier = 0f;
            var emission = ps.emission;
            emission.enabled = false;
            var shape = ps.shape;
            shape.enabled = false;

            var renderer = go.GetComponent<ParticleSystemRenderer>();
            if (material != null) renderer.sharedMaterial = material;
            renderer.renderMode = ParticleSystemRenderMode.Stretch;
            renderer.velocityScale = 0.12f;
            renderer.lengthScale = 1.6f;
            renderer.sortMode = ParticleSystemSortMode.None;
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            renderer.receiveShadows = false;
            renderer.minParticleSize = 0f;
            renderer.maxParticleSize = 0.5f;

            var flow = go.AddComponent<GasPathFlow>();
            flow.parts = parts;
            main.maxParticles = flow.count;
            flow.requested = PlayerPrefs.GetInt("turbineiq.gasPath", 1) == 1;
            return flow;
        }

        void Awake() => system = GetComponent<ParticleSystem>();

        void Start()
        {
            if (parts == null || !parts.Bound) { enabled = false; return; }
            lengths = new float[Path.Length - 1];
            var probe = new Mote { Lane = 0.5f, Theta = 0f, Phi = 0f, Can = CutTurn };
            for (int i = 0; i < lengths.Length; i++)
            {
                lengths[i] = Vector3.Distance(StationPoint(i, probe), StationPoint(i + 1, probe));
                total += lengths[i];
            }
            motes = new Mote[count];
            buffer = new ParticleSystem.Particle[count];
            for (int i = 0; i < count; i++) Respawn(ref motes[i], Random.value * total);
            system.Play();
        }

        void Respawn(ref Mote m, float s)
        {
            m.S = s;
            m.Lane = Mathf.Sqrt(Random.value);            // even spread over the annulus area
            m.Theta = Random.value * Mathf.PI * 2f;
            m.Phi = Random.value * Mathf.PI * 2f;
            // Each particle uses the can nearest its own angle, so the move from the annulus into a can is short.
            // Can k sits at 2πk/10 in the reference model, turned by the cutaway like everything round the shaft.
            float pitch = Mathf.PI * 2f / Cans;
            m.Can = Mathf.Round(m.Theta / pitch) * pitch + CutTurn;
            m.Size = Random.Range(0.75f, 1.25f);
        }

        /// <summary>Turns the gas path on or off (remembered).</summary>
        public void SetRequested(bool on)
        {
            requested = on;
            PlayerPrefs.SetInt("turbineiq.gasPath", on ? 1 : 0);
        }

        /// <summary>Twin input, from the latest telemetry sample.</summary>
        public void Drive(Telemetry latest)
        {
            running = SiteModel.IsRunning(latest);
            if (latest == null) return;
            inletC = latest.Tag("CTIM") ?? latest.Tag("AMB_T") ?? inletC;
            dischargeC = latest.Tag("CTD") ?? dischargeC;
            exhaustC = latest.Tag("TTXM") ?? exhaustC;
            fuel = latest.Tag("FUEL_FLOW") ?? 0;
            cpd = latest.Tag("CPD") ?? 0;
            if (running)
            {
                fuelMax = System.Math.Max(fuelMax, fuel);
                cpdMax = System.Math.Max(cpdMax, cpd);
            }
            targetFlow = running && cpdMax > 0 ? Mathf.Clamp((float)(cpd / cpdMax), 0.2f, 1.2f) : 0f;
        }

        Vector3 StationPoint(int index, in Mote m)
        {
            var st = Path[index];
            Vector3 p;
            switch (st.Kind)
            {
                case Kind.Annulus:
                {
                    float r = Mathf.Lerp(st.A, st.B, m.Lane);
                    float a = m.Theta + CutTurn;
                    p = new Vector3(st.X, r * Mathf.Cos(a), r * Mathf.Sin(a));
                    break;
                }
                case Kind.Can:
                {
                    // Can axis runs parallel to the shaft; spread the particles over the can's cross-section.
                    float rho = Mathf.Lerp(st.B, st.C, m.Lane);
                    var centre = new Vector3(st.X, st.A * Mathf.Cos(m.Can), st.A * Mathf.Sin(m.Can));
                    var radial = new Vector3(0f, Mathf.Cos(m.Can), Mathf.Sin(m.Can));
                    var tangent = new Vector3(0f, -Mathf.Sin(m.Can), Mathf.Cos(m.Can));
                    p = centre + rho * (Mathf.Cos(m.Phi) * radial + Mathf.Sin(m.Phi) * tangent);
                    break;
                }
                default:
                {
                    // The exhaust outlet keeps its upright orientation in the export: no cutaway turn here.
                    float rho = Mathf.Lerp(st.A, st.B, m.Lane);
                    p = new Vector3(ExhaustX + rho * Mathf.Cos(m.Phi), rho * Mathf.Sin(m.Phi), st.X);
                    break;
                }
            }
            return parts.FromReference(p);
        }

        float StationTemp(Temp temp)
        {
            switch (temp)
            {
                case Temp.Inlet: return (float)inletC;
                case Temp.Discharge: return (float)dischargeC;
                case Temp.Exhaust: return (float)exhaustC;
                default: return 1150f; // colour only: firing temperature is not measured
            }
        }

        static readonly (float t, Color c)[] Ramp =
        {
            (0f, new Color(0.45f, 0.72f, 1f)),
            (60f, new Color(0.55f, 0.80f, 1f)),
            (250f, new Color(0.86f, 0.92f, 1f)),
            (420f, new Color(1f, 0.86f, 0.55f)),
            (620f, new Color(1f, 0.60f, 0.24f)),
            (1150f, new Color(1f, 0.36f, 0.10f)),
        };

        static Color Hot(float t)
        {
            if (t <= Ramp[0].t) return Ramp[0].c;
            for (int i = 1; i < Ramp.Length; i++)
                if (t <= Ramp[i].t) return Color.Lerp(Ramp[i - 1].c, Ramp[i].c, Mathf.InverseLerp(Ramp[i - 1].t, Ramp[i].t, t));
            return Ramp[Ramp.Length - 1].c;
        }

        void LateUpdate()
        {
            float dt = Time.deltaTime;
            bool machineShown = parts.Shown;
            bool show = requested && running && machineShown;
            float goal = show ? 1f - parts.ExplodeAmount : 0f;
            visible = Mathf.MoveTowards(visible, goal, dt * 1.5f);
            flow = Mathf.MoveTowards(flow, targetFlow, dt * 0.4f);
            if (visible <= 0.001f || !machineShown)
            {
                if (system.particleCount > 0) system.Clear();
                return;
            }

            float glow = fuelMax > 0 ? Mathf.Clamp01((float)(fuel / fuelMax)) : 0f;
            float advance = baseSpeed * flow * dt;
            int n = motes.Length;
            for (int i = 0; i < n; i++)
            {
                ref var m = ref motes[i];
                int seg = Segment(m.S, out float u);
                float step = advance * Mathf.Lerp(Path[seg].Speed, Path[seg + 1].Speed, u);
                m.S += step;
                if (m.S >= total) Respawn(ref m, m.S - total);
                seg = Segment(m.S, out u);

                var a = StationPoint(seg, m);
                var b = StationPoint(seg + 1, m);
                var position = Vector3.Lerp(a, b, u);
                var direction = (b - a).normalized;
                float temp = Mathf.Lerp(StationTemp(Path[seg].Temp), StationTemp(Path[seg + 1].Temp), u);
                bool flame = Path[seg].Temp == Temp.Flame || Path[seg + 1].Temp == Temp.Flame;
                var colour = Hot(temp);
                float alpha = 0.55f * visible;
                if (flame) alpha *= Mathf.Lerp(0.35f, 1f, glow);
                // Fade in at the start of the path and out at the end, so particles don't pop.
                alpha *= Mathf.Clamp01(m.S / 0.8f) * Mathf.Clamp01((total - m.S) / 0.8f);
                colour.a = alpha;

                var p = new ParticleSystem.Particle
                {
                    position = position,
                    velocity = direction * (step / Mathf.Max(dt, 1e-4f) + 0.4f),
                    startSize = particleSize * m.Size * (flame ? 1.35f : 1f),
                    startColor = colour,
                    startLifetime = 1000f,
                    remainingLifetime = 1000f,
                    randomSeed = (uint)i,
                };
                buffer[i] = p;
            }
            system.SetParticles(buffer, n);
        }

        int Segment(float s, out float u)
        {
            for (int i = 0; i < lengths.Length; i++)
            {
                if (s <= lengths[i] || i == lengths.Length - 1)
                {
                    u = lengths[i] > 0f ? Mathf.Clamp01(s / lengths[i]) : 0f;
                    return i;
                }
                s -= lengths[i];
            }
            u = 0f;
            return 0;
        }
    }
}
