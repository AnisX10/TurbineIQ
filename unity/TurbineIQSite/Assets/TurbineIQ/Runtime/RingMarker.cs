using UnityEngine;

namespace TurbineIQ
{
    /// <summary>A feathered ground ring that eases in and out, and pulses when asked.</summary>
    public sealed class RingMarker : MonoBehaviour
    {
        const int Segments = 128;
        static Mesh shared;

        MeshRenderer meshRenderer;
        MaterialPropertyBlock block;
        Color color = Color.white;
        float alpha, targetAlpha, scale = 0.92f;
        bool pulse;
        float radius = 1f;
        static readonly int ColorId = Shader.PropertyToID("_Color");

        public static RingMarker Create(Transform parent, string name, Vector3 position, float radius, Material material)
        {
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.transform.position = position;
            go.transform.localScale = Vector3.one * radius;
            go.AddComponent<MeshFilter>().sharedMesh = BuildMesh();
            var renderer = go.AddComponent<MeshRenderer>();
            renderer.sharedMaterial = material != null ? material : new Material(Shader.Find("TurbineIQ/Ring") ?? Shader.Find("Sprites/Default"));
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            renderer.receiveShadows = false;
            var ring = go.AddComponent<RingMarker>();
            ring.meshRenderer = renderer;
            ring.block = new MaterialPropertyBlock();
            ring.radius = radius;
            renderer.enabled = false;
            return ring;
        }

        /// <summary>Unit annulus in XZ, opaque in the middle and feathered at both edges (alpha in vertex colour).</summary>
        static Mesh BuildMesh()
        {
            if (shared != null) return shared;
            float[] radii = { 0.86f, 0.93f, 0.97f, 1.0f };
            float[] alphas = { 0f, 1f, 1f, 0f };
            var vertices = new Vector3[Segments * radii.Length];
            var colors = new Color[vertices.Length];
            var triangles = new int[Segments * (radii.Length - 1) * 6];
            int t = 0;
            for (int s = 0; s < Segments; s++)
            {
                float a = s * Mathf.PI * 2f / Segments;
                var dir = new Vector3(Mathf.Cos(a), 0f, Mathf.Sin(a));
                for (int r = 0; r < radii.Length; r++)
                {
                    vertices[s * radii.Length + r] = dir * radii[r];
                    colors[s * radii.Length + r] = new Color(1f, 1f, 1f, alphas[r]);
                }
                int next = (s + 1) % Segments;
                for (int r = 0; r < radii.Length - 1; r++)
                {
                    int a0 = s * radii.Length + r, a1 = a0 + 1, b0 = next * radii.Length + r, b1 = b0 + 1;
                    triangles[t++] = a0; triangles[t++] = b0; triangles[t++] = a1;
                    triangles[t++] = a1; triangles[t++] = b0; triangles[t++] = b1;
                }
            }
            shared = new Mesh { name = "TurbineIQ ring", vertices = vertices, colors = colors, triangles = triangles };
            shared.RecalculateBounds();
            return shared;
        }

        public void Show(Color tint, float strength, bool pulsing)
        {
            color = tint;
            targetAlpha = strength;
            pulse = pulsing;
            if (!meshRenderer.enabled) { meshRenderer.enabled = true; alpha = 0f; scale = 0.9f; }
        }

        public void Hide() => targetAlpha = 0f;

        void Update()
        {
            if (!meshRenderer.enabled) return;
            float k = 1f - Mathf.Exp(-Time.unscaledDeltaTime * 9f);
            alpha = Mathf.Lerp(alpha, targetAlpha, k);
            scale = Mathf.Lerp(scale, targetAlpha > 0f ? 1f : 1.06f, k);
            if (targetAlpha <= 0f && alpha < 0.01f) { meshRenderer.enabled = false; return; }
            float wave = pulse ? 0.78f + 0.22f * Mathf.Sin(Time.unscaledTime * 3.2f) : 1f;
            var c = color;
            c.a = alpha * wave;
            block.SetColor(ColorId, c);
            meshRenderer.SetPropertyBlock(block);
            transform.localScale = Vector3.one * (radius * scale);
        }
    }
}
