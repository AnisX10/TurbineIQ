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
