using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Turns the generator's visible rotating parts (the "gen_rotor" node of generator.glb: shaft ends, coupling and
    /// exciter fan, origin on the shaft axis) while the twin reports the unit running, and coasts them down when it
    /// stops. The speed is a visual one, not the 3000 rpm of the real shaft.
    /// </summary>
    public sealed class GeneratorRotor : MonoBehaviour
    {
        [Tooltip("Visual speed while running, in revolutions per second.")]
        public float revsPerSecond = 1.5f;
        [Tooltip("Seconds to reach full visual speed, or to coast down.")]
        public float ease = 4f;

        Transform rotor;
        Quaternion baseRotation;
        float speed, target, angle;

        public bool Bound => rotor != null;

        public static GeneratorRotor Create(Transform host)
        {
            var node = GameObject.Find("gen_rotor");
            if (node == null) return null;
            var spinner = host.gameObject.AddComponent<GeneratorRotor>();
            spinner.rotor = node.transform;
            spinner.baseRotation = node.transform.rotation;
            return spinner;
        }

        public void Drive(bool running) => target = running ? revsPerSecond : 0f;

        void Update()
        {
            if (rotor == null) return;
            speed = Mathf.MoveTowards(speed, target, revsPerSecond / Mathf.Max(0.1f, ease) * Time.deltaTime);
            if (speed <= 0f) return;
            angle = Mathf.Repeat(angle + speed * 360f * Time.deltaTime, 360f);
            // The shaft runs along world x (Blender x is Unity -x) and the node's origin is on it, so a world-space
            // turn about x keeps it in place.
            rotor.rotation = Quaternion.AngleAxis(angle, Vector3.right) * baseRotation;
        }
    }
}
