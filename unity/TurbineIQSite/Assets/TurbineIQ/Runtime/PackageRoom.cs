using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// The gas turbine package as a compartment the field operator can walk into (gas_turbine_package.glb, placed over
    /// the worksite's package by the scene builder): three access doors that open on approach, grating walkways round
    /// the machine, lamps, and the compressor wash local panel on the cold-end platform. The roof steps aside while the
    /// operator is inside so the camera can follow them.
    /// </summary>
    public sealed class PackageRoom : WalkInBuilding
    {
        protected override string Prefix => "gt_";
        protected override string BuildingName => "gas_turbine_building";
        protected override string Label => "Package";

        /// <summary>The compressor wash local panel, where the operator's hands go when a wash is sent.</summary>
        public Vector3 WashPanel { get; private set; }

        protected override void BindExtras()
        {
            var panel = Node("wash_panel");
            WashPanel = panel != null ? panel.position : Room.center;
        }
    }
}
