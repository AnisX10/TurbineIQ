using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Faint exhaust haze above the stack. Natural-gas exhaust is nearly invisible, so this stays subtle:
    /// it appears only while the unit runs and grows with exhaust temperature (TTXM), drifting downwind.
    /// </summary>
    [RequireComponent(typeof(ParticleSystem))]
    public sealed class StackPlume : MonoBehaviour
    {
        public Vector3 wind = new Vector3(2.2f, 0f, 0.8f);
        ParticleSystem system;
        ParticleSystem.EmissionModule emission;
        ParticleSystem.MainModule main;
        float level, targetLevel;

        public static StackPlume Create(Vector3 stackTop, float stackRadius, Material material)
        {
            var go = new GameObject("Stack plume");
            go.transform.position = stackTop;
            go.transform.rotation = Quaternion.LookRotation(Vector3.up);
            var ps = go.AddComponent<ParticleSystem>();
            ps.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);

            var main = ps.main;
            main.loop = true;
            main.duration = 5f;
            main.startLifetime = new ParticleSystem.MinMaxCurve(5f, 8f);
            main.startSpeed = new ParticleSystem.MinMaxCurve(4f, 6.5f);
            main.startSize = new ParticleSystem.MinMaxCurve(stackRadius * 1.4f, stackRadius * 2.0f);
            main.startRotation = new ParticleSystem.MinMaxCurve(0f, Mathf.PI * 2f);
            main.startColor = new Color(0.93f, 0.91f, 0.88f, 1f);
            main.simulationSpace = ParticleSystemSimulationSpace.World;
            main.maxParticles = 220;
            main.gravityModifier = -0.02f;

            var emission = ps.emission;
            emission.rateOverTime = 0f;

            var shape = ps.shape;
            shape.shapeType = ParticleSystemShapeType.Circle;
            shape.radius = stackRadius * 0.8f;

            var velocity = ps.velocityOverLifetime;
            velocity.enabled = true;
            velocity.space = ParticleSystemSimulationSpace.World;
            velocity.x = new ParticleSystem.MinMaxCurve(0f);
            velocity.y = new ParticleSystem.MinMaxCurve(0f);
            velocity.z = new ParticleSystem.MinMaxCurve(0f);

            var limit = ps.limitVelocityOverLifetime;
            limit.enabled = true;
            limit.limit = 7f;
            limit.dampen = 0.08f;

            var size = ps.sizeOverLifetime;
            size.enabled = true;
            size.size = new ParticleSystem.MinMaxCurve(1f, new AnimationCurve(new Keyframe(0f, 0.6f), new Keyframe(0.35f, 1.6f), new Keyframe(1f, 4.2f)));

            var color = ps.colorOverLifetime;
            color.enabled = true;
            var gradient = new Gradient();
            gradient.SetKeys(
                new[] { new GradientColorKey(new Color(1f, 0.97f, 0.92f), 0f), new GradientColorKey(new Color(0.9f, 0.9f, 0.9f), 1f) },
                new[] { new GradientAlphaKey(0f, 0f), new GradientAlphaKey(0.09f, 0.12f), new GradientAlphaKey(0.05f, 0.5f), new GradientAlphaKey(0f, 1f) });
            color.color = gradient;

            var rotation = ps.rotationOverLifetime;
            rotation.enabled = true;
            rotation.z = new ParticleSystem.MinMaxCurve(-0.25f, 0.25f);

            var noise = ps.noise;
            noise.enabled = true;
            noise.strength = 0.9f;
            noise.frequency = 0.25f;
            noise.scrollSpeed = 0.2f;
            noise.quality = ParticleSystemNoiseQuality.Medium;

            var renderer = go.GetComponent<ParticleSystemRenderer>();
            if (material != null) renderer.sharedMaterial = material;
            renderer.renderMode = ParticleSystemRenderMode.Billboard;
            renderer.sortMode = ParticleSystemSortMode.Distance;
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            renderer.receiveShadows = false;

            var plume = go.AddComponent<StackPlume>();
            ps.Play();
            return plume;
        }

        void Awake()
        {
            system = GetComponent<ParticleSystem>();
            emission = system.emission;
            main = system.main;
        }

        /// <summary>Running and TTXM in °C (simple-cycle exhaust is roughly 450 to 600 °C).</summary>
        public void Drive(bool running, double? exhaustC)
        {
            targetLevel = running ? Mathf.Lerp(0.55f, 1f, Mathf.InverseLerp(420f, 600f, (float)(exhaustC ?? 540.0))) : 0f;
        }

        void Update()
        {
            level = Mathf.Lerp(level, targetLevel, 1f - Mathf.Exp(-Time.deltaTime * 0.8f));
            emission.rateOverTime = 16f * level;
            main.startSpeed = new ParticleSystem.MinMaxCurve(3.5f + 3f * level, 5.5f + 4f * level);
            var velocity = system.velocityOverLifetime;
            float gust = 1f + 0.25f * Mathf.Sin(Time.time * 0.31f) + 0.15f * Mathf.Sin(Time.time * 0.83f);
            velocity.x = new ParticleSystem.MinMaxCurve(wind.x * gust);
            velocity.z = new ParticleSystem.MinMaxCurve(wind.z * gust);
        }
    }
}
