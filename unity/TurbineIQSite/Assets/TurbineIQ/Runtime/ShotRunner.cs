using System;
using System.Collections;
using System.IO;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Review screenshots from a built player: "TurbineIQ Worksite.exe" -tiq-replay -tiq-shots C:\path\to\folder
    /// Flies through a fixed set of views, saves a PNG of each (HUD included), then quits. Does nothing otherwise.
    /// </summary>
    public sealed class ShotRunner : MonoBehaviour
    {
        IEnumerator Start()
        {
            var args = Environment.GetCommandLineArgs();
            int index = Array.IndexOf(args, "-tiq-shots");
            if (index < 0 || index + 1 >= args.Length) yield break;
            var folder = args[index + 1];
            Directory.CreateDirectory(folder);
            var app = GetComponent<WorksiteApp>();
            var log = new System.Text.StringBuilder();

            yield return new WaitForSecondsRealtime(9f); // stream or replay loads, opening flight lands
            yield return Shot(folder, "01-overview", log);

            foreach (var id in new[] { "gas_turbine", "filter_house", "exhaust_stack", "transformer", "control_room" })
            {
                app.Select(id, true);
                yield return new WaitForSecondsRealtime(2.6f);
                yield return Shot(folder, "02-" + id, log);
            }

            app.Select(null, false);
            var orbit = app.orbit;
            orbit.FlyTo(new Vector3(0f, 3f, 0f), orbit.yaw + 140f, 7f, 55f);
            yield return new WaitForSecondsRealtime(2.6f);
            yield return Shot(folder, "03-ground-level", log);

            orbit.FlyTo(new Vector3(0f, 3f, 0f), orbit.yaw + 60f, 62f, 170f);
            yield return new WaitForSecondsRealtime(2.6f);
            yield return Shot(folder, "04-top-down", log);

            // Walk mode: the field operator beside the control room, walking toward the plant, then inspecting.
            app.SetWalk(true);
            yield return new WaitForSecondsRealtime(2f);
            yield return Shot(folder, "05-walk-start", log);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(3.2f);
            yield return Shot(folder, "06-walk-moving", log);
            yield return new WaitForSecondsRealtime(2.5f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(1f);
            log.AppendLine($"walk: nearby = {app.Walker.Nearby ?? "none"}, speed {app.Walker.Speed:0.0} m/s, at {app.Walker.transform.position}");
            if (app.Walker.Nearby != null) app.Select(app.Walker.Nearby, false);
            yield return new WaitForSecondsRealtime(1.2f);
            yield return Shot(folder, "07-walk-inspect", log);
            app.Select(null, false);
            app.SetWalk(false);
            yield return new WaitForSecondsRealtime(2.2f);

            // The machine inside the package: selecting the package opens it; then a section; then on foot.
            app.Select(SiteModel.Package, true);
            yield return new WaitForSecondsRealtime(2.8f);
            yield return Shot(folder, "09-turbine-open", log);
            app.Select("gt_compressor", true);
            yield return new WaitForSecondsRealtime(2.6f);
            yield return Shot(folder, "10-turbine-compressor", log);

            // Machine views with the package open: rotor spin, exploded view (X), gas path (G).
            app.Select(SiteModel.Package, true);
            yield return new WaitForSecondsRealtime(2.6f);
            yield return RotorCheck(log);
            app.SetExploded(true);
            yield return new WaitForSecondsRealtime(1.8f);
            log.AppendLine($"exploded: bound = {app.parts != null && app.parts.Bound}, exploded = {app.parts != null && app.parts.Exploded}, amount = {(app.parts != null ? app.parts.ExplodeAmount : 0f):0.00}");
            yield return Shot(folder, "13-turbine-exploded", log);
            app.SetGasPath(true);
            yield return new WaitForSecondsRealtime(1.5f);
            yield return Shot(folder, "14-exploded-gas-path", log);
            app.SetExploded(false);
            yield return new WaitForSecondsRealtime(1.8f);
            yield return Shot(folder, "15-gas-path", log);
            var gas = GameObject.Find("Gas path");
            var gasSystem = gas != null ? gas.GetComponent<ParticleSystem>() : null;
            var gasRenderer = gas != null ? gas.GetComponent<ParticleSystemRenderer>() : null;
            log.AppendLine($"gas path: found = {gasSystem != null}, particles = {(gasSystem != null ? gasSystem.particleCount : 0)}, material = {(gasRenderer != null && gasRenderer.sharedMaterial != null ? gasRenderer.sharedMaterial.shader.name : "none")}");
            if (gasSystem != null && gasSystem.particleCount > 0)
            {
                var ps = new ParticleSystem.Particle[gasSystem.particleCount];
                int got = gasSystem.GetParticles(ps);
                var spread = new Bounds(ps[0].position, Vector3.zero);
                float alphaSum = 0f, sizeSum = 0f;
                for (int i = 0; i < got; i++) { spread.Encapsulate(ps[i].position); alphaSum += ps[i].startColor.a / 255f; sizeSum += ps[i].startSize; }
                log.AppendLine($"gas path particles: bounds {spread.center} size {spread.size}, mean alpha {alphaSum / got:0.00}, mean size {sizeSum / got:0.000}, renderer enabled = {gasRenderer.enabled}, layer = {LayerMask.LayerToName(gas.layer)}");
            }
            if (app.binder.Assets.TryGetValue("gt_compressor", out var comp)) log.AppendLine($"compressor bounds {comp.Bounds.center} size {comp.Bounds.size}");
            if (app.binder.Assets.TryGetValue(SiteModel.Package, out var box))
            {
                log.AppendLine($"package bounds {box.Bounds.center} size {box.Bounds.size}");
                app.orbit.FlyTo(box.Bounds.center, app.orbit.yaw, 22f, 18f);
                yield return new WaitForSecondsRealtime(2.6f);
                yield return Shot(folder, "16-gas-path-close", log);
            }
            app.SetGasPath(false);
            app.Select(null, false);
            yield return new WaitForSecondsRealtime(1f);
            if (app.binder.Assets.TryGetValue("gt_compressor", out var compressor) && app.binder.Assets.TryGetValue(SiteModel.Package, out var package))
            {
                // On the walkway beside the enclosure wall (z 3.3 in worksite coordinates), level with the compressor.
                var stand = new Vector3(compressor.Bounds.center.x, package.Bounds.min.y + 0.3f, 3.95f);
                app.SetWalk(true);
                app.Walker.End();
                app.Walker.Begin(stand, 180f);
                yield return new WaitForSecondsRealtime(2.2f);
                log.AppendLine($"turbine walk: open = {(app.cutaway != null && app.cutaway.IsOpen)}, nearby = {app.Walker.Nearby ?? "none"}, at {app.Walker.transform.position}");
                yield return Shot(folder, "11-walk-turbine", log);
                if (app.Walker.Nearby != null) app.Select(app.Walker.Nearby, false);
                app.Walker.PlayOperate(compressor.Bounds.center);
                yield return new WaitForSecondsRealtime(1.1f);
                yield return Shot(folder, "12-walk-operate", log);
                app.Select(null, false);
                app.SetWalk(false);
                yield return new WaitForSecondsRealtime(2.2f);
            }
            else log.AppendLine("turbine walk: compressor section or package missing");

            yield return ControlRoomShots(app, folder, log);

            app.hud.ToggleSettings();
            yield return new WaitForSecondsRealtime(1f);
            yield return Shot(folder, "08-settings", log);

            File.WriteAllText(Path.Combine(folder, "shots.txt"), log.ToString());
#if UNITY_EDITOR
            UnityEditor.EditorApplication.isPlaying = false;
            UnityEditor.EditorApplication.delayCall += () => UnityEditor.EditorApplication.Exit(0);
#else
            Application.Quit();
#endif
        }

        static float YawOf(Vector3 direction) => Mathf.Atan2(direction.x, direction.z) * Mathf.Rad2Deg;

        /// <summary>The control room: from the site with the roof off, at the door as it opens, at the desk, at the console.</summary>
        static IEnumerator ControlRoomShots(WorksiteApp app, string folder, System.Text.StringBuilder log)
        {
            var room = app.controlRoom;
            if (room == null || !room.Bound)
            {
                log.AppendLine("control room: not bound");
                yield break;
            }
            app.Select(SiteModel.ControlRoom, true);
            yield return new WaitForSecondsRealtime(2.8f);
            yield return Shot(folder, "17-control-room", log);
            app.Select(null, false);

            var door = GameObject.Find("cr_door_0");
            if (door != null)
            {
                var leaf = door.GetComponentInChildren<Renderer>().bounds.center;
                var outward = leaf - room.Room.center;
                outward.y = 0f;
                outward = outward.normalized;
                var outside = new Vector3(leaf.x, room.Stand.y, leaf.z) + outward * 1.9f;
                app.SetWalk(true);
                app.Walker.End();
                app.Walker.Begin(outside, YawOf(-outward));
                yield return new WaitForSecondsRealtime(1.6f);
                log.AppendLine($"control room door: walker at {app.Walker.transform.position}, door turned to {door.transform.rotation.eulerAngles}");
                yield return Shot(folder, "18-control-room-door", log);
            }

            if (!app.Walking) app.SetWalk(true);
            app.Walker.End();
            app.Walker.Begin(room.Stand, YawOf(room.StandForward));
            yield return new WaitForSecondsRealtime(2f);
            log.AppendLine($"control room inside: operator inside = {room.OperatorInside}, at {app.Walker.transform.position}");
            yield return Shot(folder, "19-control-room-inside", log);
            app.Select(SiteModel.ControlRoom, false);
            app.Walker.PlayOperate(room.Console);
            yield return new WaitForSecondsRealtime(1.1f);
            yield return Shot(folder, "20-control-room-console", log);
            app.Select(null, false);
            app.SetWalk(false);
            yield return new WaitForSecondsRealtime(2.2f);
        }

        /// <summary>Logs how far each rotor turns in half a second, to show the shaft spins while the unit runs.</summary>
        static IEnumerator RotorCheck(System.Text.StringBuilder log)
        {
            var rotors = new System.Collections.Generic.List<Transform>();
            foreach (var t in FindObjectsByType<Transform>(FindObjectsSortMode.None))
                if (t.name.EndsWith("_rotor") && t.gameObject.activeInHierarchy) rotors.Add(t);
            var before = new Quaternion[rotors.Count];
            for (int i = 0; i < rotors.Count; i++) before[i] = rotors[i].localRotation;
            yield return new WaitForSecondsRealtime(0.5f);
            if (rotors.Count == 0) log.AppendLine("rotors: none found");
            for (int i = 0; i < rotors.Count; i++)
                log.AppendLine($"rotor {rotors[i].name}: turned {Quaternion.Angle(before[i], rotors[i].localRotation):0.0} deg in 0.5 s");
        }

        static IEnumerator Shot(string folder, string name, System.Text.StringBuilder log)
        {
            yield return new WaitForEndOfFrame();
            var path = Path.Combine(folder, name + ".png");
            ScreenCapture.CaptureScreenshot(path);
            log.AppendLine($"{name}: {Screen.width}x{Screen.height}, {1f / Mathf.Max(Time.smoothDeltaTime, 1e-4f):0} fps");
            yield return new WaitForSecondsRealtime(0.4f);
        }
    }
}
