using System;
using System.Collections;
using System.IO;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Review screenshots from a built player: "TurbineIQ Worksite.exe" -tiq-replay-file live-record.jsonl -tiq-shots C:\path
    /// Flies through a fixed set of views, saves a PNG of each (HUD included), then quits. Does nothing otherwise.
    /// </summary>
    public sealed partial class ShotRunner : MonoBehaviour
    {
        IEnumerator Start()
        {
            var args = Environment.GetCommandLineArgs();
#if UNITY_EDITOR
            if (Application.isBatchMode) StartOffscreen();
#endif
            int training = Array.IndexOf(args, "-tiq-training-shots");
            if (training >= 0 && training + 1 < args.Length)
            {
                yield return TrainingShots(GetComponent<WorksiteApp>(), args[training + 1]);
                yield break;
            }
            foreach (var check in new[] { "-tiq-order-check", "-tiq-own-call-check" })
            {
                int buttons = Array.IndexOf(args, check);
                if (buttons < 0 || buttons + 1 >= args.Length) continue;
                yield return OrderCheck(GetComponent<WorksiteApp>(), args[buttons + 1], check == "-tiq-own-call-check");
                yield break;
            }
            int grid = Array.IndexOf(args, "-tiq-grid-shots");
            if (grid >= 0 && grid + 1 < args.Length)
            {
                yield return GridShots(GetComponent<WorksiteApp>(), args[grid + 1]);
                yield break;
            }
            int index = Array.IndexOf(args, "-tiq-shots");
            if (index < 0 || index + 1 >= args.Length) yield break;
            var folder = args[index + 1];
            Directory.CreateDirectory(folder);
            var app = GetComponent<WorksiteApp>();
            var log = new System.Text.StringBuilder();

            yield return new WaitForSecondsRealtime(9f); // stream or replay loads, opening flight lands
            yield return Shot(folder, "01-overview", log);

            foreach (var id in new[] { "gas_turbine", "filter_house", "exhaust_stack", "transformer", "control_room", "fuel_gas_skid", "generator", "met_mast" })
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
            yield return PackageShots(app, folder, log);
            yield return FilterHouseShots(app, folder, log);

            yield return ControlRoomShots(app, folder, log);

            app.hud.ToggleSettings();
            yield return new WaitForSecondsRealtime(1f);
            yield return Shot(folder, "08-settings", log);

            File.WriteAllText(Path.Combine(folder, "shots.txt"), log.ToString());
            Finish();
        }

        /// <summary>
        /// Training mode review shots: "TurbineIQ Worksite.exe" -tiq-api http://127.0.0.1:8003 -tiq-training-shots C:\path
        /// with a training session started from the instructor station. The banner and notices, the cost of waiting at
        /// the compressor and the filter house, then the debrief once the session ends (waits up to 15 min), then quits.
        /// </summary>
        IEnumerator TrainingShots(WorksiteApp app, string folder)
        {
            Directory.CreateDirectory(folder);
            var log = new System.Text.StringBuilder();
            float waited = 0f;
            while (app.link.State.Training == null && waited < 120f) { yield return new WaitForSecondsRealtime(1f); waited += 1f; }
            var t = app.link.State.Training;
            log.AppendLine(t == null ? "training: no session seen in 120 s" : $"training: {t.Title}, {t.Trainee}, {t.State}, {t.Notices.Count} notice(s)");
            // Wait for the first readings and costs, so the panels are not shot empty.
            waited = 0f;
            while (waited < 120f && (app.link.State.Latest?.Tag("FUEL_P") == null || app.link.State.Training?.Wash == null))
            { yield return new WaitForSecondsRealtime(1f); waited += 1f; }
            yield return new WaitForSecondsRealtime(4f);
            yield return Shot(folder, "t1-banner", log);
            app.Select("gt_compressor", true);
            yield return new WaitForSecondsRealtime(3f);
            log.AppendLine($"wash cost: {(app.link.State.Training?.Wash == null ? "none" : app.link.State.Training.Wash.RateUsdH.ToString("0") + " USD/h")}");
            yield return Shot(folder, "t2-compressor-cost", log);
            app.Select("filter_house", true);
            yield return new WaitForSecondsRealtime(3f);
            log.AppendLine($"filter cost: {(app.link.State.Training?.Filter == null ? "none" : app.link.State.Training.Filter.RateUsdH.ToString("0") + " USD/h")}");
            yield return Shot(folder, "t3-filter-house-cost", log);
            // Phases 5 and 6: the fuel gas skid (flow pulses along the pipe) and the generator, with synthetic readings.
            app.Select("fuel_gas_skid", true);
            yield return new WaitForSecondsRealtime(3f);
            log.AppendLine($"fuel: FUEL_P {app.link.State.Latest?.Tag("FUEL_P")?.ToString("0.00") ?? "none"}, valve {app.link.State.Latest?.Tag("FUEL_VALVE")?.ToString("0.0") ?? "none"}");
            yield return Shot(folder, "t5-fuel-gas-skid", log);
            app.Select("generator", true);
            yield return new WaitForSecondsRealtime(3f);
            log.AppendLine($"generator: GEN_AMPS {app.link.State.Latest?.Tag("GEN_AMPS")?.ToString("0") ?? "none"}, winding {app.link.State.Latest?.Tag("GEN_WINDING_T")?.ToString("0.0") ?? "none"}");
            yield return Shot(folder, "t6-generator", log);
            app.Select(null, false);
            waited = 0f;
            while (!(app.link.State.Training?.HasDebrief ?? false) && waited < 900f) { yield return new WaitForSecondsRealtime(2f); waited += 2f; }
            log.AppendLine($"debrief: {app.link.State.Training?.Verdict ?? "none after 15 min"}");
            yield return new WaitForSecondsRealtime(2f);
            yield return Shot(folder, "t4-debrief", log);
            File.WriteAllText(Path.Combine(folder, "shots.txt"), log.ToString());
            Finish();
        }

        /// <summary>
        /// Switchyard and work order review shots: "TurbineIQ Worksite.exe" -tiq-replay-file grid-record.jsonl
        /// -tiq-grid-shots C:\path. Waits for each state in the recording (line in, line out, a job in progress), holds
        /// it there and takes the views, then quits.
        /// </summary>
        IEnumerator GridShots(WorksiteApp app, string folder)
        {
            Directory.CreateDirectory(folder);
            var log = new System.Text.StringBuilder();
            var link = app.link;
            TwinState State() => link.State;
            IEnumerator Until(string what, Func<bool> ready, float limit)
            {
                link.ReplayPaused = false;
                float waited = 0f;
                while (!ready() && waited < limit) { yield return null; waited += Time.unscaledDeltaTime; }
                link.ReplayPaused = true;
                log.AppendLine($"{what}: {(ready() ? "reached" : "NOT reached")} after {waited:0.0} s, {State().Latest?.Time:yyyy-MM-dd HH:mm} sim");
                yield return new WaitForSecondsRealtime(1.5f); // the frames already queued land, the plates finish turning
            }
            void Breakers()
            {
                foreach (var b in FindObjectsByType<BreakerIndicator>(FindObjectsSortMode.None))
                    log.AppendLine($"  breaker {b.Tag}: tag {State().Latest?.Tag(b.Tag)?.ToString("0") ?? "none"}, plate shows {SiteModel.BreakerText(b.Shown)}");
                log.AppendLine($"  event: {State().ActiveGridEvent?.Label ?? "none"}");
            }
            IEnumerator ControlRoomOrders()
            {
                app.Select(SiteModel.ControlRoom, true);
                if (app.binder.Assets.TryGetValue(SiteModel.ControlRoom, out var room)) app.orbit.FlyTo(room.Bounds.center, 196f, 24f, 30f);
                yield return new WaitForSecondsRealtime(3f);
                app.hud.ShowOrders();
                yield return new WaitForSecondsRealtime(0.5f);
            }
            const float SouthEast = 222f; // camera yaw between the stair tower and the generator, toward the cold end
            // Unity x is Blender -x and Unity z is Blender -y (export_switchyard_unity.py).
            var linePlate = new Vector3(72f, 2.9f, -10.4f);

            yield return new WaitForSecondsRealtime(6f);
            link.replayRate = 12f;
            yield return Until("line in service", () => SiteModel.BreakerClosed(State().Latest, "LINE_BKR") == true && State().ActiveGridEvent == null, 90f);
            Breakers();
            app.Select(null, false);
            app.FrameSite();
            yield return new WaitForSecondsRealtime(3f);
            yield return Shot(folder, "g1-site", log);
            app.Select(SiteModel.Switchyard, true);
            yield return new WaitForSecondsRealtime(3f);
            yield return Shot(folder, "g2-switchyard", log);
            app.orbit.FlyTo(linePlate, 196f, 6f, 9f);
            yield return new WaitForSecondsRealtime(2.8f);
            yield return Shot(folder, "g3-line-breaker-closed", log);

            yield return Until("line out", () => SiteModel.BreakerClosed(State().Latest, "LINE_BKR") == false && State().ActiveGridEvent != null, 180f);
            yield return new WaitForSecondsRealtime(5f); // the toast about the event before it goes away
            Breakers();
            yield return Shot(folder, "g4-line-breaker-open", log);
            app.Select(SiteModel.Switchyard, true);
            yield return new WaitForSecondsRealtime(3f);
            yield return Shot(folder, "g5-line-out", log);
            app.Select(SiteModel.GeneratorBreaker, true);
            yield return new WaitForSecondsRealtime(3f);
            yield return Shot(folder, "g6-generator-breaker", log);

            // On foot inside the switchyard, by the breaker's cabinet.
            app.Select(SiteModel.Switchyard, false);
            app.SetWalk(true);
            app.Walker.End();
            app.Walker.Begin(new Vector3(71.5f, 0.6f, -7.4f), 150f, -3f); // looking slightly up at the plate
            yield return new WaitForSecondsRealtime(2f);
            log.AppendLine($"switchyard walk: at {app.Walker.transform.position}, nearby = {app.Walker.Nearby ?? "none"}");
            yield return Shot(folder, "g7-switchyard-walk", log);
            app.SetWalk(false);

            if (State().HasWorkOrders)
            {
                yield return Until("job in progress", () => State().Crews.Exists(c => c.State == "working"), 180f); // sent just after the order itself
                foreach (var o in State().WorkOrders) log.AppendLine($"  order {o.Id} {o.Kind} {o.State}: {o.Status}, crew {o.Crew ?? "none"}");
                foreach (var c in State().Crews) log.AppendLine($"  crew {c.Name}: {WorksiteHud.CrewText(c, State())}");
                app.Select("gt_compressor", true);
                if (app.binder.Assets.TryGetValue("gt_compressor", out var compressor)) app.orbit.FlyTo(compressor.Bounds.center, SouthEast, 8f, 12f);
                yield return new WaitForSecondsRealtime(3f);
                yield return Shot(folder, "w1-order-at-compressor", log);
                var crews = app.GetComponent<CrewMarkers>();
                if (crews != null)
                    foreach (var m in crews.Markers)
                    {
                        log.AppendLine($"  marker {m.Name}: visible {m.Visible}, working {m.Working}, at {m.Anchor}");
                        if (!m.Working) continue;
                        app.Select(null, false);
                        app.orbit.FlyTo(m.Anchor + Vector3.down * 0.7f, 245f, 10f, 7f); // past the column in front of the door
                        yield return new WaitForSecondsRealtime(2.8f);
                        yield return Shot(folder, "w2-crew-at-work", log);
                    }
                yield return ControlRoomOrders();
                yield return Shot(folder, "w3-control-room-orders", log);
                if (app.screens != null && app.screens.OrdersBoard != null)
                {
                    // The operator in front of the board, seen from the middle of the room without the HUD over it.
                    var board = app.screens.OrdersBoard.position;
                    app.Select(null, false);
                    app.SetWalk(true);
                    app.Walker.End();
                    app.Walker.Begin(new Vector3(board.x + 1.45f, app.controlRoom.Stand.y + 0.05f, board.z - 0.6f), -50f);
                    yield return new WaitForSecondsRealtime(2.2f);
                    app.Walker.enabled = false; // it would move the camera back behind the operator
                    app.orbit.transform.SetPositionAndRotation(new Vector3(board.x + 0.35f, board.y, board.z - 2.9f), Quaternion.identity);
                    app.hud.SetShown(false);
                    log.AppendLine($"board walk: at {app.Walker.transform.position}, inside = {app.controlRoom.OperatorInside}");
                    yield return Shot(folder, "w4-order-board", log);
                    app.hud.SetShown(true);
                    app.Walker.enabled = true;
                    app.SetWalk(false);
                }
                yield return Until("job done", () => State().WorkOrders.Exists(o => o.State == "done") && !State().Crews.Exists(c => c.State == "working"), 180f);
                yield return ControlRoomOrders();
                yield return Shot(folder, "w5-order-done", log);
            }
            else log.AppendLine("work orders: this stream has none");

            File.WriteAllText(Path.Combine(folder, "shots.txt"), log.ToString());
            Finish();
        }

        static float YawOf(Vector3 direction) => Mathf.Atan2(direction.x, direction.z) * Mathf.Rad2Deg;

        /// <summary>
        /// The gas turbine package on foot: up to the cold-end door as it opens, through it, along the walkway to the
        /// compressor (selected by walking up to it, with its readings and the wash button), at the wash panel, down the
        /// far side, and out of the hot-end door.
        /// </summary>
        static IEnumerator PackageShots(WorksiteApp app, string folder, System.Text.StringBuilder log)
        {
            var room = app.package;
            var entry = GameObject.Find("gt_door_0");
            var exit = GameObject.Find("gt_door_2");
            if (room == null || !room.Bound || entry == null || exit == null || !app.binder.Assets.TryGetValue("gt_compressor", out var compressor))
            {
                log.AppendLine($"package walk: not bound (room {room != null && room.Bound}, doors {entry != null}/{exit != null})");
                yield break;
            }
            Vector3 Outward(GameObject door, out Vector3 leaf)
            {
                leaf = door.GetComponentInChildren<Renderer>().bounds.center;
                var outward = leaf - room.Interior.center;
                outward.y = 0f;
                outward.x = 0f; // doors are in the long walls
                return outward.normalized;
            }
            float floor = room.WashPanel.y - 1.1f;
            var entryOut = Outward(entry, out var entryLeaf);
            var exitOut = Outward(exit, out var exitLeaf);
            // Along the machine, from the cold end (wash panel) toward the hot end.
            var hot = new Vector3(Mathf.Sign(compressor.Bounds.center.x - room.WashPanel.x), 0f, 0f);
            const float walkway = 2.68f; // centre of a side walkway from the middle of the package (export_package_unity.py)

            // Up to the door: it opens as the operator comes within reach, and they walk in.
            app.SetWalk(true);
            app.Walker.End();
            app.Walker.Begin(new Vector3(entryLeaf.x, floor, entryLeaf.z) + entryOut * 4.2f, YawOf(-entryOut));
            yield return new WaitForSecondsRealtime(1.2f);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(1.6f);
            log.AppendLine($"package door: walker at {app.Walker.transform.position}, door turned to {entry.transform.rotation.eulerAngles}, machine shown = {app.cutaway != null && app.cutaway.MachineShown}");
            yield return Shot(folder, "11-package-door", log);
            yield return new WaitForSecondsRealtime(1.9f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.6f);
            log.AppendLine($"package entering: inside = {room.OperatorInside}, at {app.Walker.transform.position}");
            yield return Shot(folder, "12-package-entering", log);

            // On the walkway level with the compressor: walking up to it selects it.
            app.Walker.End();
            app.Walker.Begin(new Vector3(compressor.Bounds.center.x - hot.x * 1.5f, floor, room.Interior.center.z + Mathf.Sign(entryOut.z) * walkway),
                YawOf(hot - entryOut * 0.9f));
            yield return new WaitForSecondsRealtime(2.4f);
            log.AppendLine($"package compressor: inside = {room.OperatorInside}, nearby = {app.Walker.Nearby ?? "none"}, selected = {app.Selected ?? "none"}, at {app.Walker.transform.position}");
            yield return Shot(folder, "21-package-compressor", log);

            // At the wash local panel on the cold-end platform.
            app.Walker.End();
            app.Walker.Begin(new Vector3(room.WashPanel.x + hot.x * 1.1f, floor, room.WashPanel.z - entryOut.z * 0.3f), YawOf(-hot + entryOut * 0.4f));
            yield return new WaitForSecondsRealtime(1.6f);
            app.Select("gt_compressor", false);
            app.Walker.PlayOperate(room.WashPanel);
            yield return new WaitForSecondsRealtime(1.1f);
            log.AppendLine($"package wash panel: inside = {room.OperatorInside}, at {app.Walker.transform.position}");
            yield return Shot(folder, "22-package-wash-panel", log);

            // Round the machine: the far walkway, looking toward the hot end.
            app.Walker.End();
            app.Walker.Begin(new Vector3(compressor.Bounds.center.x, floor, room.Interior.center.z - Mathf.Sign(entryOut.z) * walkway), YawOf(hot));
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(2.5f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.5f);
            log.AppendLine($"package far side: inside = {room.OperatorInside}, nearby = {app.Walker.Nearby ?? "none"}, selected = {app.Selected ?? "none"}, at {app.Walker.transform.position}");
            yield return Shot(folder, "23-package-far-side", log);

            // Out through the hot-end door on that side.
            app.Walker.End();
            app.Walker.Begin(new Vector3(exitLeaf.x, floor, exitLeaf.z) - exitOut * 0.6f, YawOf(exitOut));
            yield return new WaitForSecondsRealtime(0.8f);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(2.2f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.6f);
            log.AppendLine($"package exit: inside = {room.OperatorInside}, at {app.Walker.transform.position}, selected = {app.Selected ?? "none"}");
            yield return Shot(folder, "24-package-exit", log);
            app.Select(null, false);
            app.SetWalk(false);
            yield return new WaitForSecondsRealtime(2.2f);
        }

        /// <summary>
        /// The inlet filter house: from the site with the roof off, up the first and last stair flights, in through the
        /// south door, at the filter ΔP panel (selected on the way in, with the filter change), in the west aisle and at
        /// the inspection bay. Positions come from export_filterhouse_unity.py (Blender x, y, z is Unity -x, z, -y).
        /// </summary>
        static IEnumerator FilterHouseShots(WorksiteApp app, string folder, System.Text.StringBuilder log)
        {
            var room = app.filterHouse;
            if (room == null || !room.Bound)
            {
                log.AppendLine("filter house: not bound");
                yield break;
            }
            Vector3 B(float x, float y, float z) => new Vector3(-x, z, -y);
            float Yaw(float dx, float dy) => YawOf(new Vector3(-dx, 0f, -dy));
            const float deck = 13.86f, ground = 0.36f, flight = 2.7f;
            log.AppendLine($"filter house: panel at {room.FilterPanel} (expected near {B(2f, -4.53f, deck + 1.3f)}), doors {room.DoorCount}, loading {room.Loading:F2}");

            app.Select(SiteModel.FilterHouse, true);
            yield return new WaitForSecondsRealtime(3.2f);
            yield return Shot(folder, "25-filterhouse-site", log);
            app.Select(null, false);

            // The first flight from the ground, and the last one up to the deck.
            app.SetWalk(true);
            app.Walker.End();
            app.Walker.Begin(B(-1.5f, -8.75f, ground + 0.1f), Yaw(1f, 0f));
            yield return new WaitForSecondsRealtime(1.0f);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(1.8f);
            log.AppendLine($"filter house stair, first flight: at {app.Walker.transform.position} (climbing from {ground:F2})");
            yield return Shot(folder, "26-filterhouse-stair", log);
            yield return new WaitForSecondsRealtime(1.6f);
            app.Walker.ScriptedMove = Vector2.zero;
            log.AppendLine($"filter house stair, first landing: at {app.Walker.transform.position} (landing at {ground + flight:F2})");
            app.Walker.End();
            app.Walker.Begin(B(-1.3f, -8.75f, ground + 4 * flight + 0.1f), Yaw(1f, 0f));
            yield return new WaitForSecondsRealtime(0.8f);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(3.6f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.4f);
            log.AppendLine($"filter house stair, top: at {app.Walker.transform.position} (deck at {deck:F2})");
            yield return Shot(folder, "27-filterhouse-deck", log);

            // Along the deck to the south door, which opens, and in.
            app.Walker.End();
            app.Walker.Begin(B(4.6f, -4.28f, deck + 0.1f), Yaw(-1f, 0f));
            yield return new WaitForSecondsRealtime(0.8f);
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(0.9f);
            var door = GameObject.Find("fh_door_0");
            log.AppendLine($"filter house door: at {app.Walker.transform.position}, door turned to {(door != null ? door.transform.rotation.eulerAngles.ToString() : "missing")}");
            yield return Shot(folder, "28-filterhouse-door", log);
            yield return new WaitForSecondsRealtime(1.6f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.8f);
            log.AppendLine($"filter house entering: inside = {room.OperatorInside}, selected = {app.Selected ?? "none"}, at {app.Walker.transform.position}");
            yield return Shot(folder, "29-filterhouse-inside", log);

            // At the filter ΔP panel, reaching for it, with the filter house's readings and the filter change at hand.
            app.Walker.End();
            app.Walker.Begin(B(0.7f, -4.0f, deck + 0.1f), Yaw(1.3f, -0.9f));
            yield return new WaitForSecondsRealtime(1.4f);
            app.Select(SiteModel.FilterHouse, false);
            app.Walker.PlayOperate(room.FilterPanel);
            yield return new WaitForSecondsRealtime(1.1f);
            log.AppendLine($"filter house panel: inside = {room.OperatorInside}, selected = {app.Selected ?? "none"}, at {app.Walker.transform.position}");
            yield return Shot(folder, "30-filterhouse-panel", log);

            // The west aisle, filters on the right, hooded wall on the left.
            app.Walker.End();
            app.Walker.Begin(B(-6.28f, -3.6f, deck + 0.1f), Yaw(0f, 1f));
            app.Walker.ScriptedMove = new Vector2(0f, 1f);
            yield return new WaitForSecondsRealtime(1.6f);
            app.Walker.ScriptedMove = Vector2.zero;
            yield return new WaitForSecondsRealtime(0.5f);
            log.AppendLine($"filter house aisle: inside = {room.OperatorInside}, at {app.Walker.transform.position}");
            yield return Shot(folder, "31-filterhouse-aisle", log);

            // Facing the inspection bay, the cartridges behind the pre-filters.
            app.Walker.End();
            app.Walker.Begin(B(0.65f, -4.75f, deck + 0.1f), Yaw(0f, 1f));
            yield return new WaitForSecondsRealtime(1.6f);
            log.AppendLine($"filter house bay: inside = {room.OperatorInside}, at {app.Walker.transform.position}");
            yield return Shot(folder, "32-filterhouse-bay", log);
            app.Select(null, false);
            app.SetWalk(false);
            yield return new WaitForSecondsRealtime(2.2f);
        }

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

        static void Finish(int exitCode = 0)
        {
#if UNITY_EDITOR
            if (Application.isBatchMode) UnityEditor.EditorApplication.Exit(exitCode);
            else UnityEditor.EditorApplication.isPlaying = false;
#else
            Application.Quit(exitCode);
#endif
        }

#if UNITY_EDITOR
        // Batch mode has no game view, so the camera and the HUD draw into textures that are put together here
        // (TurbineIQ.EditorTools.ReviewShots).
        static RenderTexture viewTexture, hudTexture;
        static Camera viewCamera;

        void StartOffscreen()
        {
            RenderTexture Target(string name) =>
                new RenderTexture(1600, 900, 24, UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8A8_SRGB) { name = name };
            var app = GetComponent<WorksiteApp>();
            viewCamera = app.orbit.GetComponent<Camera>();
            viewCamera.targetTexture = viewTexture = Target("Review view");
            var panel = app.hud.GetComponent<UnityEngine.UIElements.UIDocument>().panelSettings;
            panel.targetTexture = hudTexture = Target("Review HUD");
            panel.clearColor = true;
            panel.colorClearValue = Color.clear;
        }

        static Color32[] Pixels(RenderTexture source, Texture2D copy)
        {
            var previous = RenderTexture.active;
            RenderTexture.active = source;
            copy.ReadPixels(new Rect(0, 0, source.width, source.height), 0, 0);
            RenderTexture.active = previous;
            return copy.GetPixels32();
        }

        static void SaveOffscreen(string path)
        {
            viewCamera.Render();
            var image = new Texture2D(viewTexture.width, viewTexture.height, TextureFormat.RGBA32, false);
            var view = Pixels(viewTexture, image);
            var hud = Pixels(hudTexture, image);
            // The HUD texture holds colour already multiplied by its alpha, blended in linear light like the player does.
            var linear = new float[256];
            for (int i = 0; i < 256; i++) linear[i] = Mathf.GammaToLinearSpace(i / 255f);
            byte Over(byte top, byte bottom, float show) =>
                (byte)Mathf.RoundToInt(255f * Mathf.LinearToGammaSpace(Mathf.Clamp01(linear[top] + linear[bottom] * show)));
            for (int i = 0; i < view.Length; i++)
            {
                float show = 1f - hud[i].a / 255f;
                view[i] = show >= 1f
                    ? new Color32(view[i].r, view[i].g, view[i].b, 255)
                    : new Color32(Over(hud[i].r, view[i].r, show), Over(hud[i].g, view[i].g, show), Over(hud[i].b, view[i].b, show), 255);
            }
            image.SetPixels32(view);
            File.WriteAllBytes(path, image.EncodeToPNG());
            Destroy(image);
        }
#endif

        static IEnumerator Shot(string folder, string name, System.Text.StringBuilder log)
        {
            var path = Path.Combine(folder, name + ".png");
#if UNITY_EDITOR
            if (Application.isBatchMode)
            {
                yield return null; // the HUD panel repaints into its texture at the end of the frame
                yield return null;
                SaveOffscreen(path);
                log.AppendLine($"{name}: {viewTexture.width}x{viewTexture.height}, offscreen, screen {Screen.width}x{Screen.height}");
                yield break;
            }
#endif
            yield return new WaitForEndOfFrame();
            ScreenCapture.CaptureScreenshot(path);
            log.AppendLine($"{name}: {Screen.width}x{Screen.height}, {1f / Mathf.Max(Time.smoothDeltaTime, 1e-4f):0} fps");
            yield return new WaitForSecondsRealtime(0.4f);
        }
    }
}
