using UnityEngine;
using UnityEngine.Rendering;

namespace TurbineIQ
{
    /// <summary>
    /// The enclosable control room (control_room.glb, placed in the worksite by the scene builder). Doors swing open
    /// as the field operator walks up, the roof steps aside while they are inside (or while the room is selected from
    /// the site view), and the ceiling lights come on.
    /// </summary>
    public sealed class ControlRoom : WalkInBuilding
    {
        [Tooltip("Transparent material for the window glass. Optional.")]
        public Material glassMaterial;

        protected override string Prefix => "cr_";
        protected override string BuildingName => "control_room_building";
        protected override string Label => "Control room";

        /// <summary>Where the operator stands at the desk, and the way they face (toward the video wall).</summary>
        public Vector3 Stand { get; private set; }
        public Vector3 StandForward { get; private set; } = Vector3.forward;
        /// <summary>The unit control console, where the operator's hands go when a unit command is sent.</summary>
        public Vector3 Console { get; private set; }

        protected override void BindExtras()
        {
            var glass = Node("glass");
            if (glass != null && glassMaterial != null)
                foreach (var renderer in glass.GetComponentsInChildren<Renderer>())
                {
                    renderer.sharedMaterial = glassMaterial;
                    renderer.shadowCastingMode = ShadowCastingMode.Off;
                }

            var stand = Node("stand");
            var wall = Node("screen_wall_1");
            Stand = stand != null ? stand.position : Room.center;
            var forward = wall != null ? Flat(wall.position - Stand) : Vector3.forward;
            StandForward = forward.sqrMagnitude > 1e-4f ? forward.normalized : Vector3.forward;
            var console = Node("screen_console");
            Console = console != null ? console.position : Stand + StandForward;
        }
    }
}
