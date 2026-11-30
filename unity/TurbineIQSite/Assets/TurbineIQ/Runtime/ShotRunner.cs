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

            app.hud.ToggleSettings();
            yield return new WaitForSecondsRealtime(1f);
            yield return Shot(folder, "05-settings", log);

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
