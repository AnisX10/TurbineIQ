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
        /// (exit code 1 if a check failed). "-tiq-own-call-check C:\path" does the same, without --faults, for the wash and
        /// the filter change on the operator's own call in the equipment inspectors, and writes own-calls.txt.
        /// </summary>
        IEnumerator OrderCheck(WorksiteApp app, string folder, bool ownCalls)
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
            void Done(string file)
            {
                name.value = savedName;
                log.AppendLine(failed == 0 ? "all checks passed" : $"{failed} check(s) FAILED");
                File.WriteAllText(Path.Combine(folder, file), log.ToString());
                Finish(failed == 0 ? 0 : 1);
            }

            IEnumerator OwnCall(string asset, string button, string command, string shot)
            {
                app.Select(asset, true);
                yield return new WaitForSecondsRealtime(3f);
                // Asked, then thought better of it: nothing may be sent.
                int sent = State().Acks.Count;
                yield return Press(button);
                yield return Press("Cancel");
                yield return Settled();
                Check($"“{button}” can be cancelled", State().Acks.Count == sent && Find(button) != null, $"{State().Acks.Count - sent} sent");
                // The name in the question is the one recorded, whatever the field says by then.
                yield return Press(button);
                string question = Board();
                Check("the question names the person", question.Contains($"as {Name}?"), question);
                yield return Shot(folder, shot + "-question", log);
                name.value = Other;
                yield return Press("Confirm and send");
                yield return Hear(8f);
                name.value = Name;
                yield return Until(() => State().Acks.Count > sent, 15f);
                var operation = State().Operations.LastOrDefault();
                Check($"“{button}” is sent", State().Acks.Count == sent + 1 && operation?.Command == command, heard);
                Check("recorded under the name that was shown", operation?.DecidedBy == Name, operation?.DecidedBy ?? "nobody");
                yield return Until(() => State().Latest?.Status == command, 30f);
                Check($"the simulator started it ({command})", State().Latest?.Status == command && State().LastAck?.Accepted == true, $"unit {State().Latest?.Status}, ack {State().LastAck?.Command} accepted {State().LastAck?.Accepted}");
                yield return Settled();
                Check("it can't be sent twice", Find(button) == null, Find(button) == null ? "no button to press" : "button can be pressed");
                yield return Shot(folder, shot + "-running", log);
            }

            if (ownCalls)
            {
                yield return Press("Plan a compressor wash");
                yield return Press("Confirm");
                yield return Hear(8f);
                yield return Until(() => Wash() != null, 5f);
                Check("an open wash order", Wash()?.State == "draft", heard);
                yield return OwnCall("gt_compressor", "Offline wash", "offline_wash", "c1-wash");
                Check("the open order is closed, with the reason", Wash()?.State == "cancelled" && (Wash()?.Reason ?? "").Contains("direct command"), $"{Wash()?.State}: {Wash()?.Reason}");
                app.Select("filter_house", true);
                yield return Settled();
                Check("no filter change during the wash", Find("Change filters") == null, Find("Change filters") == null ? "no button to press" : "button can be pressed");
                yield return Until(() => State().Latest?.Status == "running", 240f);
                app.orbit.SetTour(false); // the idle tour started during the wait
                yield return OwnCall("filter_house", "Change filters", "filter_change", "c2-filter");
                Done("own-calls.txt");
                yield break;
            }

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

            Done("orders.txt");
        }
    }
}
