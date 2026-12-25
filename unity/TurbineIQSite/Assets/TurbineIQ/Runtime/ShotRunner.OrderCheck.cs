using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UIElements;

namespace TurbineIQ
{
    public sealed partial class ShotRunner
    {
        /// <summary>
        /// Presses the work order buttons against a live API and checks what comes back: "-tiq-order-check C:\path" with
        /// -tiq-api pointing at unity/serve_demo_plant.py --faults. A press is a pointer down and up at the middle of the
        /// button, so a button that is covered, disabled or rebuilt in between fails. Writes orders.txt, then quits
        /// (exit code 1 if a check failed).
        /// </summary>
        IEnumerator OrderCheck(WorksiteApp app, string folder)
        {
            Directory.CreateDirectory(folder);
            var log = new System.Text.StringBuilder();
            var root = app.hud.GetComponent<UIDocument>().rootVisualElement;
            var heardBefore = new HashSet<VisualElement>();
            string heard = null;
            int failed = 0;
            const string Name = "Review check", Other = "Someone else";

            TwinState State() => app.link.State;
            WorkOrder Order(string kind) => State().WorkOrders.Where(o => o.Kind == kind).OrderByDescending(o => o.Id).FirstOrDefault();
            WorkOrder Wash() => Order("offline_wash");
            WorkOrder Filter() => Order("filter_change");
            void Check(string what, bool ok, string seen)
            {
                if (!ok) failed++;
                log.AppendLine($"{(ok ? "PASS" : "FAIL")} {what}: {seen}");
            }
            IEnumerator Until(Func<bool> ready, float limit)
            {
                float end = Time.realtimeSinceStartup + limit;
                while (!ready() && Time.realtimeSinceStartup < end) yield return null;
            }
            bool Shown(VisualElement e)
            {
                for (; e != null; e = e.parent) if (e.resolvedStyle.display == DisplayStyle.None) return false;
                return true;
            }
            Button Find(string text) => root.Query<Button>().Where(b => b.text == text && b.enabledInHierarchy && Shown(b)).First();
            void Pointer(bool down, Vector2 at)
            {
                var system = new Event { type = down ? EventType.MouseDown : EventType.MouseUp, mousePosition = at, button = 0, clickCount = 1 };
                using (EventBase e = down ? PointerDownEvent.GetPooled(system) : (EventBase)PointerUpEvent.GetPooled(system)) root.panel.visualTree.SendEvent(e);
            }
            IEnumerator Press(string text)
            {
                yield return Until(() => Find(text) != null, 8f);
                var button = Find(text);
                if (button == null) { Check($"press “{text}”", false, "no such button to press"); yield break; }
                button.GetFirstAncestorOfType<ScrollView>()?.ScrollTo(button);
                yield return null;
                yield return null;
                var at = button.worldBound.center;
                var top = root.panel.Pick(at);
                if (top != button && !button.Contains(top)) Check($"press “{text}”", false, $"covered by {top?.GetType().Name ?? "nothing"} {top?.name}");
                foreach (var toast in root.Query(className: "toast").ToList()) heardBefore.Add(toast);
                Pointer(true, at);
                yield return new WaitForSecondsRealtime(0.12f); // as long as a quick click
                Pointer(false, at);
                yield return null;
            }
            // The HUD answers every step with a toast.
            IEnumerator Hear(float limit)
            {
                heard = null;
                Label Fresh() => root.Query<Label>(className: "toast").ToList().FirstOrDefault(t => !heardBefore.Contains(t));
                yield return Until(() => Fresh() != null, limit);
                heard = Fresh()?.text ?? "nothing";
            }
            // The answer to a request comes just before the board redraws, and a toast fades in.
            IEnumerator Settled() { yield return new WaitForSecondsRealtime(0.6f); }
            string Board() => string.Join(" / ", root.Query<Label>().Where(l => Shown(l) && (l.ClassListContains("order-status") || l.ClassListContains("rec-why"))).ToList().Select(l => l.text));

            yield return Until(() => app.link.Status == LinkStatus.Open && State().HasWorkOrders && State().Latest != null, 60f);
            Check("live stream", app.link.ActiveMode == LinkMode.Live && State().HasWorkOrders, $"{app.link.ActiveMode}, {app.link.Status}, {State().Latest?.Time:yyyy-MM-dd HH:mm} sim, unit {State().Latest?.Status}");
            app.Select(SiteModel.ControlRoom, true);
            yield return new WaitForSecondsRealtime(3f);
            var name = root.Q<TextField>(className: "name-field");
            string savedName = name.value;
            name.value = Name;

            yield return Press("Plan a compressor wash");
            yield return Press("Confirm");
            yield return Hear(8f);
            yield return Until(() => Wash() != null, 5f);
            Check("create a wash order", Wash()?.State == "draft", heard);

            // The demo plant fails the first send: the API answers 200 with the order not approved.
            yield return Press("Approve");
            yield return Press("Confirm");
            yield return Hear(8f);
            Check("a job that could not be sent is not called approved", heard.Contains("is not approved") && Wash()?.Approved == false, heard);
            yield return Settled();
            Check("the board says why it was not sent", Board().Contains("Not approved") && Board().Contains("Not sent: ") && Find("Approve") != null, Board());
            yield return Shot(folder, "o1-not-sent", log);

            // The name in the question is the one recorded, whatever the field says by then.
            yield return Press("Approve");
            name.value = Other;
            yield return Press("Confirm");
            yield return Hear(8f);
            name.value = Name;
            Check("approve the wash", Wash()?.Approved == true, heard);
            Check("recorded under the name that was shown", Wash()?.DecidedBy == Name, Wash()?.DecidedBy ?? "nobody");
            yield return Until(() => Wash()?.InProgress == true && State().Latest?.Status == "offline_wash", 30f);
            Check("the simulator started the wash", Wash()?.InProgress == true && State().Latest?.Status == "offline_wash", $"{Wash()?.State}, unit {State().Latest?.Status}");
            yield return Settled();
            Check("a running job can't be cancelled", Find("Cancel order") == null, Find("Cancel order") == null ? "no button" : "button shown");
            yield return Shot(folder, "o2-wash-running", log);

            yield return Press("Plan a filter change");
            yield return Press("Confirm");
            yield return Hear(8f);
            yield return Until(() => Filter() != null, 5f);
            Check("create a filter order", Filter()?.State == "draft", heard);
            // The demo plant leaves the first cancel unanswered.
            yield return Press("Cancel order");
            yield return Press("Confirm");
            yield return Hear(30f);
            Check("an API that doesn't answer is reported", heard.Contains("No answer from the API"), heard);
            yield return Press("Cancel order");
            yield return Press("Confirm");
            yield return Hear(8f);
            yield return Until(() => Filter()?.State == "cancelled", 5f);
            Check("cancel the filter order", Filter()?.State == "cancelled", heard);
            yield return Settled();
            yield return Shot(folder, "o3-cancelled", log);

            yield return Until(() => Wash()?.State == "done", 240f);
            Check("the wash is done", Wash()?.State == "done", Wash()?.Status ?? "no order");
            // The idle tour started during the wait and went to another asset.
            app.orbit.SetTour(false);
            app.Select(SiteModel.ControlRoom, true);
            yield return new WaitForSecondsRealtime(3f);
            app.hud.ShowOrders();
            yield return Settled();
            yield return Shot(folder, "o4-wash-done", log);

            name.value = savedName;
            log.AppendLine(failed == 0 ? "all checks passed" : $"{failed} check(s) FAILED");
            File.WriteAllText(Path.Combine(folder, "orders.txt"), log.ToString());
            Finish(failed == 0 ? 0 : 1);
        }
    }
}
