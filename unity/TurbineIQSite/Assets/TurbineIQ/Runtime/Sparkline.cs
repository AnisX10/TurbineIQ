using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace TurbineIQ
{
    /// <summary>A small trend line with a soft fill, drawn with the vector API (no textures).</summary>
    public sealed class Sparkline : VisualElement
    {
        readonly List<float> values = new List<float>();
        Color color = new Color(0.2f, 0.55f, 0.93f);
        float? floor, ceiling, reference;

        public Sparkline()
        {
            pickingMode = PickingMode.Ignore;
            generateVisualContent += Draw;
        }

        public void SetColor(Color c) { color = c; MarkDirtyRepaint(); }

        /// <summary>Optional fixed range and a dashed-looking reference line (for example 0 %).</summary>
        public void SetRange(float? min, float? max, float? referenceLine = null)
        {
            floor = min; ceiling = max; reference = referenceLine;
            MarkDirtyRepaint();
        }

        public void SetValues(IEnumerable<float> source)
        {
            values.Clear();
            values.AddRange(source);
            MarkDirtyRepaint();
        }

        void Draw(MeshGenerationContext context)
        {
            var rect = contentRect;
            if (values.Count < 2 || rect.width < 4 || rect.height < 4) return;
            float min = float.MaxValue, max = float.MinValue;
            foreach (var v in values) { min = Mathf.Min(min, v); max = Mathf.Max(max, v); }
            if (floor != null) min = Mathf.Min(min, floor.Value);
            if (ceiling != null) max = Mathf.Max(max, ceiling.Value);
            if (max - min < 1e-6f) { max += 0.5f; min -= 0.5f; }
            float pad = 2f;
            float X(int i) => rect.xMin + (rect.width - 1f) * i / (values.Count - 1);
            float Y(float v) => rect.yMax - pad - (rect.height - 2f * pad) * (v - min) / (max - min);

            var p = context.painter2D;
            if (reference != null && reference.Value > min && reference.Value < max)
            {
                p.strokeColor = new Color(1f, 1f, 1f, 0.16f);
                p.lineWidth = 1f;
                p.BeginPath();
                float y = Y(reference.Value);
                p.MoveTo(new Vector2(rect.xMin, y));
                p.LineTo(new Vector2(rect.xMax, y));
                p.Stroke();
            }

            // Fill under the line
            p.fillColor = new Color(color.r, color.g, color.b, 0.14f);
            p.BeginPath();
            p.MoveTo(new Vector2(X(0), rect.yMax));
            for (int i = 0; i < values.Count; i++) p.LineTo(new Vector2(X(i), Y(values[i])));
            p.LineTo(new Vector2(X(values.Count - 1), rect.yMax));
            p.ClosePath();
            p.Fill();

            p.strokeColor = color;
            p.lineWidth = 1.6f;
            p.lineJoin = LineJoin.Round;
            p.lineCap = LineCap.Round;
            p.BeginPath();
            p.MoveTo(new Vector2(X(0), Y(values[0])));
            for (int i = 1; i < values.Count; i++) p.LineTo(new Vector2(X(i), Y(values[i])));
            p.Stroke();

            // End point
            p.fillColor = color;
            p.BeginPath();
            p.Arc(new Vector2(X(values.Count - 1), Y(values[values.Count - 1])), 2.4f, 0f, 360f);
            p.Fill();
        }
    }
}
