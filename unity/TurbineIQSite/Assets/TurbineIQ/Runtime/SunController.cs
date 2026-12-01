using System;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Sun, sky, ambient, fog and reflections from a solar time. The time is either fixed (default: late
    /// afternoon, long soft shadows) or the twin's sample clock. The simulator treats the timestamp hour as
    /// local solar time, so the scene does too. Latitude and declination are illustrative (inland desert, June).
    /// </summary>
    public sealed class SunController : MonoBehaviour
    {
        public Light sun;
        public ReflectionProbe reflections;
        public bool followTwinClock;
        [Range(0, 24)] public float fixedHour = 16.6f;
        [Tooltip("Degrees. Illustrative inland desert site.")]
        public float latitude = 29f;
        [Tooltip("Solar declination in degrees (June).")]
        public float declination = 22f;
        [Tooltip("Rotates the whole sun path so shadows fall across the plant nicely.")]
        public float northOffset = 28f;
        public float maxIntensity = 2.4f;

        public float SolarHour { get; private set; }
        public float Elevation { get; private set; }
        public string Label { get; private set; } = "";

        Func<DateTime?> twinTime;
        float shownHour = -1f;
        Vector3 lastEnvironmentDir;
        float lastEnvironmentTime = -10f;
        bool probeQueued;

        // Gradients are native objects, so they are made in Awake rather than in a static initializer.
        Gradient SunColor, FogColor;

        void Awake()
        {
            SunColor = Make(
            (0.00f, new Color(1.00f, 0.42f, 0.22f)),
            (0.08f, new Color(1.00f, 0.66f, 0.42f)),
            (0.22f, new Color(1.00f, 0.86f, 0.70f)),
            (0.55f, new Color(1.00f, 0.95f, 0.88f)),
            (1.00f, new Color(1.00f, 0.98f, 0.95f)));
            FogColor = Make(
            (0.00f, new Color(0.08f, 0.10f, 0.15f)),
            (0.10f, new Color(0.62f, 0.52f, 0.46f)),
            (0.30f, new Color(0.80f, 0.77f, 0.70f)),
            (0.60f, new Color(0.79f, 0.80f, 0.79f)),  // pale desert haze that meets the sky's horizon
            (1.00f, new Color(0.76f, 0.80f, 0.84f)));
        }

        static Gradient Make(params (float t, Color c)[] keys)
        {
            var gradient = new Gradient();
            var colors = new GradientColorKey[keys.Length];
            for (int i = 0; i < keys.Length; i++) colors[i] = new GradientColorKey(keys[i].c, keys[i].t);
            gradient.SetKeys(colors, new[] { new GradientAlphaKey(1f, 0f), new GradientAlphaKey(1f, 1f) });
            return gradient;
        }

        public void Bind(Func<DateTime?> clock) => twinTime = clock;

        void Start()
        {
            if (sun == null) sun = RenderSettings.sun;
            Update();
            UpdateEnvironment(true);
        }

        float TargetHour()
        {
            if (followTwinClock && twinTime != null)
            {
                var time = twinTime();
                if (time != null) return (float)time.Value.TimeOfDay.TotalHours;
            }
            return fixedHour;
        }

        void Update()
        {
            if (sun == null) return;
            float target = TargetHour();
            if (shownHour < 0f) shownHour = target;
            // Ease along the shorter way round the clock so the twin's accelerated time doesn't jitter the shadows.
            float diff = Mathf.Repeat(target - shownHour + 12f, 24f) - 12f;
            shownHour = Mathf.Repeat(shownHour + diff * (1f - Mathf.Exp(-Time.unscaledDeltaTime * 2.5f)), 24f);
            SolarHour = shownHour;

            var dir = SunDirection(shownHour, out float elevation);
            Elevation = elevation;
            float e01 = Mathf.Clamp01(elevation / 70f);
            bool day = elevation > -2f;
            if (day)
            {
                sun.transform.rotation = Quaternion.LookRotation(-dir);
                sun.color = SunColor.Evaluate(e01);
                sun.intensity = maxIntensity * Mathf.SmoothStep(0f, 1f, Mathf.InverseLerp(-2f, 14f, elevation));
                sun.shadowStrength = Mathf.Lerp(0.75f, 0.92f, e01);
            }
            else
            {
                // Moonlight: dim, cool, from the opposite side of the sky.
                var moon = SunDirection(Mathf.Repeat(shownHour + 12f, 24f), out _);
                sun.transform.rotation = Quaternion.LookRotation(-moon);
                sun.color = new Color(0.55f, 0.66f, 0.9f);
                sun.intensity = 0.16f;
                sun.shadowStrength = 0.6f;
            }

            RenderSettings.fogColor = FogColor.Evaluate(Mathf.Clamp01((elevation + 6f) / 60f));
            RenderSettings.ambientIntensity = Mathf.Lerp(0.35f, 1.0f, Mathf.InverseLerp(-6f, 25f, elevation));
            if (RenderSettings.skybox != null && RenderSettings.skybox.HasProperty("_Exposure"))
                RenderSettings.skybox.SetFloat("_Exposure", Mathf.Lerp(0.12f, 1.25f, Mathf.InverseLerp(-8f, 20f, elevation)));

            int h = Mathf.FloorToInt(shownHour);
            int m = Mathf.FloorToInt((shownHour - h) * 60f);
            Label = $"{h:00}:{m:00} solar · {(elevation > 6f ? "day" : elevation > -6f ? "twilight" : "night")}";

            UpdateEnvironment(false);
        }

        /// <summary>Unit vector toward the sun. x = east, z = north (before the site rotation).</summary>
        Vector3 SunDirection(float hour, out float elevationDeg)
        {
            float lat = latitude * Mathf.Deg2Rad, dec = declination * Mathf.Deg2Rad;
            float hourAngle = (hour - 12f) * 15f * Mathf.Deg2Rad;
            float sinEl = Mathf.Sin(lat) * Mathf.Sin(dec) + Mathf.Cos(lat) * Mathf.Cos(dec) * Mathf.Cos(hourAngle);
            float el = Mathf.Asin(Mathf.Clamp(sinEl, -1f, 1f));
            float cosAz = (Mathf.Sin(dec) - Mathf.Sin(el) * Mathf.Sin(lat)) / Mathf.Max(1e-4f, Mathf.Cos(el) * Mathf.Cos(lat));
            float az = Mathf.Acos(Mathf.Clamp(cosAz, -1f, 1f));
            if (hourAngle > 0f) az = 2f * Mathf.PI - az; // afternoon: west of south
            elevationDeg = el * Mathf.Rad2Deg;
            var local = new Vector3(Mathf.Sin(az) * Mathf.Cos(el), Mathf.Sin(el), Mathf.Cos(az) * Mathf.Cos(el));
            return Quaternion.Euler(0f, northOffset, 0f) * local;
        }

        void UpdateEnvironment(bool force)
        {
            var dir = sun.transform.forward;
            bool moved = Vector3.Angle(dir, lastEnvironmentDir) > 1.5f;
            if (!force && (!moved || Time.unscaledTime - lastEnvironmentTime < 0.75f)) return;
            lastEnvironmentDir = dir;
            lastEnvironmentTime = Time.unscaledTime;
            // Ambient light and the reflection probe follow the sky (there is no baked lighting).
            DynamicGI.UpdateEnvironment();
            if (reflections != null && !probeQueued)
            {
                probeQueued = true;
                reflections.RenderProbe();
                Invoke(nameof(ProbeDone), 0.5f);
            }
        }

        void ProbeDone() => probeQueued = false;

        /// <summary>Set by the HUD: fixed hour, or null to follow the twin's sample clock.</summary>
        public void SetMode(bool follow, float hour)
        {
            followTwinClock = follow;
            fixedHour = hour;
        }
    }
}
