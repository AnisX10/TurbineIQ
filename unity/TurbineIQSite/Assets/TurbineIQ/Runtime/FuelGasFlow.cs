using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Fuel gas moving through the skid and up the pipe to the gas turbine package: small glowing pulses along the
    /// gas header (past the filter separators, the heater and the meter run), up the riser and across to the package.
    ///
    /// Driven by the twin: pulse speed and spacing follow the measured fuel flow (FUEL_FLOW) relative to the highest
    /// flow seen this session; the pulses turn warmer after the heater. With the unit not running the gas is isolated
    /// and the pulses stop and fade. Motion is slowed far below the real gas velocity so it can be followed.
    /// Path from models/build_worksite.py fuel_gas_skid (Blender x, y, z is Unity -x, z, -y).
    /// </summary>
    [RequireComponent(typeof(ParticleSystem))]
    public sealed class FuelGasFlow : MonoBehaviour
    {
        public float baseSpeed = 1.6f;      // metres per second along the pipe at full flow
        public float spacing = 0.55f;       // metres between pulses
        public float particleSize = 0.13f;
        public Color cold = new Color(0.45f, 0.85f, 1f, 0.95f);
        public Color warm = new Color(1f, 0.72f, 0.35f, 0.95f);

        static Vector3 B(float x, float y, float z) => new Vector3(-x, z, -y);

        // Skid at Blender (6, 14, 0.12): header along +x at z 1.32, riser at x 9.6 to z 5.2, then across to the package.
        static readonly Vector3[] Path =
        {
            B(2.4f, 12.8f, 1.32f),
            B(9.6f, 12.8f, 1.32f),
            B(9.6f, 12.8f, 5.2f),
            B(9.6f, 3.4f, 5.2f),
        };
        const float HeaterX = 7.6f;        // gas is warm past the heater (x + 1.6 on the skid)

        ParticleSystem system;
        ParticleSystem.Particle[] buffer;
        float[] lengths;
        float total, phase, shownFlow, targetFlow, maxFlow = 0.1f, alpha;
        bool running;

        public static FuelGasFlow Create(Transform parent, Material material)
        {
            var go = new GameObject("Fuel gas flow");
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
            renderer.renderMode = ParticleSystemRenderMode.Billboard;
            renderer.sortMode = ParticleSystemSortMode.None;
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            renderer.receiveShadows = false;
            renderer.minParticleSize = 0f;
            renderer.maxParticleSize = 0.2f;
            var flow = go.AddComponent<FuelGasFlow>();
            flow.system = ps;
            ps.Play();
            return flow;
        }

        void Awake()
        {
            lengths = new float[Path.Length - 1];
            for (int i = 0; i < lengths.Length; i++)
            {
                lengths[i] = Vector3.Distance(Path[i], Path[i + 1]);
                total += lengths[i];
            }
            buffer = new ParticleSystem.Particle[Mathf.CeilToInt(total / spacing) + 2];
        }

        public void Drive(Telemetry latest)
        {
            running = SiteModel.IsRunning(latest);
            double flow = running ? latest?.Tag("FUEL_FLOW") ?? 0 : 0;
            targetFlow = Mathf.Max(0f, (float)flow);
            if (targetFlow > maxFlow) maxFlow = targetFlow;
        }

        Vector3 At(float s, out float blenderX)
        {
            for (int i = 0; i < lengths.Length; i++)
            {
                if (s <= lengths[i] || i == lengths.Length - 1)
                {
                    var p = Vector3.Lerp(Path[i], Path[i + 1], Mathf.Clamp01(s / Mathf.Max(lengths[i], 1e-4f)));
                    blenderX = -p.x;
                    return p;
                }
                s -= lengths[i];
            }
            blenderX = 0f;
            return Path[Path.Length - 1];
        }

        void Update()
        {
            if (system == null) system = GetComponent<ParticleSystem>();
            float dt = Time.deltaTime;
            float k = 1f - Mathf.Exp(-dt * 1.5f);
            shownFlow += (targetFlow - shownFlow) * k;
            alpha = Mathf.MoveTowards(alpha, running ? 1f : 0f, dt * 0.6f);
            float share = Mathf.Clamp01(shownFlow / maxFlow);
            phase = (phase + baseSpeed * share * dt) % spacing;

            int n = 0;
            for (float s = phase; s < total && n < buffer.Length; s += spacing)
            {
                var p = At(s, out float bx);
                var c = bx > HeaterX ? warm : cold;
                c.a *= alpha;
                buffer[n].position = p;
                buffer[n].startSize = particleSize;
                buffer[n].startColor = c;
                buffer[n].remainingLifetime = 1000f;
                buffer[n].startLifetime = 1000f;
                n++;
            }
            system.SetParticles(buffer, alpha > 0.01f ? n : 0);
        }
    }
}
