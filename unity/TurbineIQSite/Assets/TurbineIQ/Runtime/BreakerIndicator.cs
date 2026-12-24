using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// A breaker's position plate and lamps in switchyard.glb, driven by its live tag. The plate turns to show "I"
    /// (closed) or "O" (open), with a red lamp for closed and a green one for open, the usual switchgear convention.
    /// With no reading the plate is taken away and both lamps are off, so a missing tag never looks like a position.
    /// </summary>
    public sealed class BreakerIndicator : MonoBehaviour
    {
        [Tooltip("Degrees per second the plate turns. A real mechanism is far quicker; this can be seen.")]
        public float speed = 420f;

        Transform plate;
        Quaternion closedRotation;
        Renderer[] plateFaces, closedLamp, openLamp;
        float angle, target;

        public string Tag { get; private set; }
        /// <summary>What the plate shows: true closed, false open, null no reading.</summary>
        public bool? Shown { get; private set; }

        /// <summary>Binds the nodes "{prefix}_flag", "{prefix}_lamp_closed" and "{prefix}_lamp_open". Null if the model lacks them.</summary>
        public static BreakerIndicator Create(Transform host, string prefix, string tag)
        {
            var plate = GameObject.Find(prefix + "_flag");
            if (plate == null)
            {
                Debug.LogWarning($"TurbineIQ: breaker plate '{prefix}_flag' is not in the scene.");
                return null;
            }
            var indicator = host.gameObject.AddComponent<BreakerIndicator>();
            indicator.Tag = tag;
            indicator.plate = plate.transform;
            indicator.closedRotation = plate.transform.rotation;
            indicator.plateFaces = plate.GetComponentsInChildren<Renderer>();
            indicator.closedLamp = Lamp(prefix + "_lamp_closed");
            indicator.openLamp = Lamp(prefix + "_lamp_open");
            indicator.Apply();
            return indicator;
        }

        static Renderer[] Lamp(string name)
        {
            var node = GameObject.Find(name);
            return node != null ? node.GetComponentsInChildren<Renderer>() : new Renderer[0];
        }

        public void Drive(Telemetry latest)
        {
            var closed = SiteModel.BreakerClosed(latest, Tag);
            if (closed == Shown) return;
            bool first = Shown == null;
            Shown = closed;
            Apply();
            if (!first) return;
            angle = target; // a reading that comes back shows at once: it isn't a breaker operation
            Turn();
        }

        void Apply()
        {
            foreach (var r in plateFaces) r.enabled = Shown != null;
            if (Shown != null) target = Shown.Value ? 0f : 180f;
            foreach (var r in closedLamp) r.enabled = Shown == true;
            foreach (var r in openLamp) r.enabled = Shown == false;
            Turn();
        }

        void Update()
        {
            if (plate == null || angle == target) return;
            angle = Mathf.MoveTowards(angle, target, speed * Time.unscaledDeltaTime);
            Turn();
        }

        // The node's origin is on the plate's vertical axis.
        void Turn() => plate.rotation = Quaternion.AngleAxis(angle, Vector3.up) * closedRotation;
    }
}
