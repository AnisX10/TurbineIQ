using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// The inlet filter house as a building the field operator can walk into (filter_house.glb, placed over the
    /// worksite's filter house by the scene builder): a stair tower up to the deck, two doors on the east face that open
    /// on approach, a U-shaped aisle round the filter banks, and the filter ΔP local panel. The pre-filters darken as the
    /// pressure drop rises, an illustration of loading, not a measurement.
    /// </summary>
    public sealed class FilterHouseRoom : WalkInBuilding
    {
        [Tooltip("Pre-filter colour when clean and at the trip pressure drop.")]
        public Color cleanColor = new Color(0.93f, 0.92f, 0.87f);
        public Color loadedColor = new Color(0.47f, 0.37f, 0.25f);
        [Tooltip("Pressure drop of clean filters and at the simulator's trip (mbar).")]
        public float cleanDp = 5f;
        public float tripDp = 35f;

        protected override string Prefix => "fh_";
        protected override string BuildingName => "filter_house_building";
        protected override string Label => "Filter house";

        /// <summary>The filter ΔP local panel, where the operator's hands go when a filter change is sent.</summary>
        public Vector3 FilterPanel { get; private set; }
        /// <summary>0 for clean filters, 1 at the trip pressure drop.</summary>
        public float Loading { get; private set; } = -1f;

        Renderer[] media = new Renderer[0];
        MaterialPropertyBlock block;

        protected override void BindExtras()
        {
            var panel = Node("filter_panel");
            FilterPanel = panel != null ? panel.position : Interior.center;
            var filters = Node("filters");
            media = filters != null ? filters.GetComponentsInChildren<Renderer>() : new Renderer[0];
            // The ramps are for walking up the stair flights: colliders only.
            var ramps = Node("ramps");
            if (ramps != null)
                foreach (var renderer in ramps.GetComponentsInChildren<Renderer>()) renderer.enabled = false;
        }

        /// <summary>Tints the pre-filters from the latest filter pressure drop (no sample: clean).</summary>
        public void SetLoading(double? dpMbar)
        {
            if (!Bound) return;
            float loading = dpMbar == null ? 0f : Mathf.Clamp01(((float)dpMbar.Value - cleanDp) / (tripDp - cleanDp));
            if (Mathf.Abs(loading - Loading) < 0.005f) return;
            Loading = loading;
            block ??= new MaterialPropertyBlock();
            // Dust builds up quickly at first, then more slowly: ease the colour so a watch-level ΔP already shows.
            var color = Color.Lerp(cleanColor, loadedColor, Mathf.Sqrt(loading));
            foreach (var renderer in media)
            {
                renderer.GetPropertyBlock(block);
                block.SetColor("_BaseColor", color);
                block.SetColor("baseColorFactor", color);
                renderer.SetPropertyBlock(block);
            }
        }
    }
}
