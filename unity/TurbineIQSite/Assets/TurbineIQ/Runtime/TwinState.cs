using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace TurbineIQ
{
    public sealed class Telemetry
    {
        public DateTime Time;
        public string Status;
        public long Seq;
        public readonly Dictionary<string, double> Tags = new Dictionary<string, double>();

        public double? Tag(string key) => Tags.TryGetValue(key, out var v) ? v : (double?)null;
    }

    public sealed class SensorAlarm
    {
        public double Statistic;
        public string Suspect;
        public double? Bias;
    }

    public sealed class Health
    {
        public DateTime Time;
        public string Status;
        public string Reference;
        public string ModelRev;
        public readonly Dictionary<string, double> Mean = new Dictionary<string, double>();
        public readonly Dictionary<string, double> Std = new Dictionary<string, double>();
        public SensorAlarm Alarm;
        public List<string> Excluded = new List<string>();

        public double MeanOf(string key) => Mean.TryGetValue(key, out var v) ? v : 0.0;
        public double StdOf(string key) => Std.TryGetValue(key, out var v) ? v : 0.0;
    }

    public sealed class Recommendation
    {
        public int Id;
        public string Kind;
        public string Justification;
        public string Status;

        public string Title => Kind == "offline_wash" ? "Offline compressor wash" : Kind == "filter_change" ? "Inlet filter change" : Kind;
    }

    public sealed class Ack
    {
        public string Command;
        public bool Accepted;
        public string Reason;
        /// <summary>The request id the command carried: "rec-N" for an approved recommendation, "op-…" for a unit command.</summary>
        public string RequestId;
    }

    /// <summary>A unit command a person sent (base load, a load set point or an offline wash), plant simulator only.</summary>
    public sealed class Operation
    {
        public string RequestId;
        public string Command;
        public double? Mw;
        public string DecidedBy;
        public DateTime Time;

        /// <summary>Base load or a set point: what the unit is dispatched to. A wash is not a dispatch.</summary>
        public bool IsLoad => Command == "base_load" || Command == "load_setpoint";

        public string Title => Command == "load_setpoint" && Mw != null ? $"Load set point {SiteModel.Number(Mw.Value, 1)} MW" : Command == "base_load" ? "Base load" : Command == "offline_wash" ? "Offline compressor wash" : Command == "filter_change" ? "Inlet filter change" : SiteModel.Pretty(Command);
    }

    /// <summary>A notice shown to the trainee: scenario news, an instructor's message or a trip.</summary>
    public sealed class TrainingNotice
    {
        public double AtH;
        public string Text;
        public string Source;
        public string Kind;
    }

    /// <summary>What waiting costs on one maintenance track, by the shadow advisor's figures (placeholder economics).</summary>
    public sealed class WaitingCost
    {
        public double RateUsdH;
        public double SinceLastUsd;
        public double ActionUsd;
    }

    public sealed class DebriefRow
    {
        public string Key;
        public string Label;
        public double TotalUsd;
        public double? DeltaUsd;   // the trainee minus this run (null for the trainee's own row)
        public int Trips, Washes, FilterChanges;
        public string Actions;
    }

    /// <summary>A training session's view for the trainee (training API only). Null on the live twin.</summary>
    public sealed class TrainingView
    {
        public string SessionId;
        public string Title, Briefing, TeachingPoint, Trainee, State;
        public bool AdvisorShown;
        public double Speed, ElapsedH, RemainingH, DurationH;
        public DateTime SimTime;
        public double? DispatchMw;
        public double PriceMultiplier = 1.0;
        public WaitingCost Wash, Filter;
        public readonly List<TrainingNotice> Notices = new List<TrainingNotice>();
        public readonly List<TrainingNotice> Advice = new List<TrainingNotice>();
        public bool DebriefPending, DebriefFailed;
        /// <summary>Hours played when the instructor ended the session early, or null.</summary>
        public double? EndedEarlyH;
        // The debrief, once the session has ended.
        public string Verdict;
        public readonly List<DebriefRow> Debrief = new List<DebriefRow>();
        public double TailDays;
        public string Limits;

        public bool Paused => State == "paused";
        public bool Ended => State == "ended";
        public bool HasDebrief => Verdict != null;
    }

    /// <summary>A grid event: from the API's own detection when it sends one, otherwise read from the breaker, frequency and voltage tags.</summary>
    public sealed class GridEvent
    {
        public string Id, Kind, Label, Detail;
        public DateTime StartedAt;
        public DateTime? EndedAt;
        public bool Active;
    }

    /// <summary>
    /// A maintenance job on the control room board (work order API): draft, planned, assigned, in_progress, done or
    /// cancelled. Approving it lets the API send its command to the plant simulator at the planned start.
    /// </summary>
    public sealed class WorkOrder
    {
        public string Id, Kind, State, Crew, DecidedBy, Reason, Justification;
        public int? RecommendationId;
        public bool Approved;
        /// <summary>SentAt: sent to the plant simulator and not answered yet.</summary>
        public DateTime? CreatedAt, PlannedStart, PlannedEnd, SentAt, StartedAt, FinishedAt;
        public double? DurationH;

        public bool Open => State != "done" && State != "cancelled";
        public bool InProgress => State == "in_progress";
        /// <summary>A person can still change it: not started, and no command on its way to the simulator.</summary>
        public bool Waiting => Open && !InProgress && SentAt == null;
        public bool CanApprove => Waiting && !Approved;
        public bool CanCancel => Waiting;
        public string Title => Kind == "offline_wash" ? "Offline compressor wash" : Kind == "filter_change" ? "Inlet filter change" : SiteModel.Pretty(Kind);

        static string At(DateTime? t) => t == null ? "—" : t.Value.ToString("ddd dd MMM HH:mm", CultureInfo.InvariantCulture);

        /// <summary>Where the job stands, in words. Times are simulated.</summary>
        public string Status
        {
            get
            {
                switch (State)
                {
                    case "in_progress": return $"In progress since {At(StartedAt)}" + (PlannedEnd != null ? $", due {At(PlannedEnd)}" : "");
                    case "done": return $"Done {At(FinishedAt)}";
                    case "cancelled": return "Cancelled";
                    default:
                        if (SentAt != null) return "Sent, waiting for the plant simulator's answer";
                        if (Approved) return PlannedStart != null ? $"Approved, starts {At(PlannedStart)}" : "Approved, waiting for a crew slot";
                        return PlannedStart != null ? $"Not approved, slot {At(PlannedStart)}" : "Not approved, no slot yet";
                }
            }
        }
    }

    /// <summary>A maintenance crew and what it is doing: available, working, off_shift or absent (synthetic roster).</summary>
    public sealed class CrewStatus
    {
        public string Name, State, WorkOrder;
        public DateTime? NextStart;

        public bool OnSite => State == "available" || State == "working";
    }

    /// <summary>What the twin currently believes, built from the snapshot plus stream events (same contract as the web page).</summary>
    public sealed class TwinState
    {
        public const int History = 500;

        public string AssetId = "…";
        public bool BusConnected;
        public readonly List<Telemetry> Telemetry = new List<Telemetry>();
        public readonly List<Health> Health = new List<Health>();
        public readonly List<Recommendation> Recommendations = new List<Recommendation>();
        public readonly List<Operation> Operations = new List<Operation>();
        public readonly List<Ack> Acks = new List<Ack>();
        public Ack LastAck;
        public bool HasSnapshot;
        /// <summary>The training session on this asset (training API only), or null on the live twin.</summary>
        public TrainingView Training;
        /// <summary>True once the API has sent work orders (an older API doesn't have them).</summary>
        public bool HasWorkOrders;
        public readonly List<WorkOrder> WorkOrders = new List<WorkOrder>();
        public readonly List<CrewStatus> Crews = new List<CrewStatus>();

        /// <summary>The open job of a kind ("offline_wash" or "filter_change"), or null.</summary>
        public WorkOrder OpenOrder(string kind)
        {
            foreach (var o in WorkOrders) if (o.Kind == kind && o.Open) return o;
            return null;
        }

        public WorkOrder Order(string id) => string.IsNullOrEmpty(id) ? null : WorkOrders.FirstOrDefault(o => o.Id == id);

        /// <summary>Grid events from the API, newest first; null when this API doesn't send them.</summary>
        public List<GridEvent> GridEvents;

        /// <summary>
        /// The grid event to show now, or null. Uses the API's events when it sends them; otherwise the latest sample's
        /// tags, with the start taken from how far back the same condition runs.
        /// </summary>
        public GridEvent ActiveGridEvent
        {
            get
            {
                if (GridEvents != null)
                {
                    GridEvent shown = null;
                    foreach (var e in GridEvents)
                        if (e.Active && (shown == null || (e.Kind == "line_trip" && shown.Kind != "line_trip"))) shown = e;
                    return shown;
                }
                string kind = SiteModel.GridCondition(Latest);
                if (kind == null) return null;
                int first = Telemetry.Count - 1;
                while (first > 0 && SiteModel.GridCondition(Telemetry[first - 1]) == kind) first--;
                var start = Telemetry[first].Time;
                return new GridEvent { Id = $"{kind}@{start:O}", Kind = kind, Label = SiteModel.GridTitle(kind), StartedAt = start, Active = true };
            }
        }

        /// <summary>Counts notices as they arrive, so the HUD can toast new ones.</summary>
        public int NoticeCount => Training?.Notices.Count ?? 0;

        public Telemetry Latest => Telemetry.Count > 0 ? Telemetry[Telemetry.Count - 1] : null;
        public Health LatestHealth => Health.Count > 0 ? Health[Health.Count - 1] : null;

        public event Action Changed;

        /// <summary>Forgets everything: another source is about to feed it, and may never answer.</summary>
        public void Clear()
        {
            ApplySnapshot(new Dictionary<string, object> { { "asset_id", "…" } });
            HasSnapshot = false;
            Changed?.Invoke();
        }

        public void Apply(string message)
        {
            var root = Json.Parse(message) as Dictionary<string, object>;
            if (root == null) return;
            string type = Json.Str(root, "type");
            var data = root.TryGetValue("data", out var d) ? d : null;
            switch (type)
            {
                case "snapshot":
                    ApplySnapshot(data as Dictionary<string, object>);
                    break;
                case "telemetry" when HasSnapshot:
                    Keep(Telemetry, ParseTelemetry(data));
                    BusConnected = true;
                    break;
                case "health" when HasSnapshot:
                    Keep(Health, ParseHealth(data));
                    break;
                case "recommendation" when HasSnapshot:
                    var rec = ParseRecommendation(data);
                    Recommendations.RemoveAll(r => r.Id == rec.Id);
                    Recommendations.Add(rec);
                    Recommendations.Sort((a, b) => b.Id.CompareTo(a.Id));
                    break;
                case "decision" when HasSnapshot:
                    int id = (int)(Json.Num(data, "id") ?? -1);
                    foreach (var r in Recommendations.Where(r => r.Id == id)) r.Status = Json.Str(data, "status", r.Status);
                    break;
                case "ack" when HasSnapshot:
                    LastAck = ParseAck(data);
                    Keep(Acks, LastAck, 50);
                    break;
                case "work_order" when HasSnapshot:
                    var order = ParseWorkOrder(data);
                    int known = WorkOrders.FindIndex(o => o.Id == order.Id);
                    if (known >= 0) WorkOrders[known] = order; else WorkOrders.Add(order);
                    HasWorkOrders = true;
                    break;
                case "crews" when HasSnapshot:
                    ReadCrews(data as List<object>);
                    break;
                case "connection" when HasSnapshot:
                    // The API's own link to the plant simulator. A snapshot can also come mid-stream: a new run.
                    BusConnected = Json.Bool(data, "connected");
                    break;
                case "grid" when HasSnapshot:
                    GridEvents = ParseGridEvents(data);
                    break;
                case "training" when HasSnapshot:
                    ApplyTraining(data as Dictionary<string, object>);
                    break;
                case "operation" when HasSnapshot:
                    var operation = ParseOperation(data);
                    Operations.RemoveAll(o => o.RequestId == operation.RequestId);
                    Keep(Operations, operation, 50);
                    break;
                default:
                    return;
            }
            Changed?.Invoke();
        }

        void ApplySnapshot(Dictionary<string, object> data)
        {
            if (data == null) return;
            AssetId = Json.Str(data, "asset_id", AssetId);
            BusConnected = Json.Bool(data, "connected");
            Telemetry.Clear();
            Health.Clear();
            Recommendations.Clear();
            foreach (var t in Json.Arr(data, "telemetry") ?? new List<object>()) Keep(Telemetry, ParseTelemetry(t));
            foreach (var h in Json.Arr(data, "health") ?? new List<object>()) Keep(Health, ParseHealth(h));
            foreach (var r in Json.Arr(data, "recommendations") ?? new List<object>()) Recommendations.Add(ParseRecommendation(r));
            Recommendations.Sort((a, b) => b.Id.CompareTo(a.Id));
            Acks.Clear();
            foreach (var a in Json.Arr(data, "acks") ?? new List<object>()) Keep(Acks, ParseAck(a), 50);
            LastAck = Acks.Count > 0 ? Acks[Acks.Count - 1] : null;
            Operations.Clear();
            foreach (var o in Json.Arr(data, "operations") ?? new List<object>()) Keep(Operations, ParseOperation(o), 50);
            GridEvents = ParseGridEvents(Json.Obj(data, "grid"));
            var orders = Json.Arr(data, "work_orders");
            HasWorkOrders = orders != null;
            WorkOrders.Clear();
            foreach (var o in orders ?? new List<object>()) WorkOrders.Add(ParseWorkOrder(o));
            ReadCrews(Json.Arr(data, "crews"));
            Training = null;
            ApplyTraining(Json.Obj(data, "training"));
            HasSnapshot = true;
        }

        static void Keep<T>(List<T> list, T item, int limit = History)
        {
            list.Add(item);
            if (list.Count > limit) list.RemoveRange(0, list.Count - limit);
        }

        /// <summary>The simulator's answer to a command, if it has come back.</summary>
        public Ack AckFor(string requestId)
        {
            if (string.IsNullOrEmpty(requestId)) return null;
            for (int i = Acks.Count - 1; i >= 0; i--) if (Acks[i].RequestId == requestId) return Acks[i];
            return null;
        }

        /// <summary>The last unit command the simulator accepted, which sets how it is dispatched now (null: not known).</summary>
        public Operation ActiveOperation
        {
            get
            {
                for (int i = Operations.Count - 1; i >= 0; i--)
                    if (Operations[i].IsLoad && AckFor(Operations[i].RequestId)?.Accepted == true) return Operations[i];
                return null;
            }
        }

        static DateTime Time(object o, string key)
        {
            var text = Json.Str(o, key);
            return DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var t) ? t : DateTime.UtcNow;
        }

        static DateTime? OptionalTime(object o, string key) => string.IsNullOrEmpty(Json.Str(o, key)) ? (DateTime?)null : Time(o, key);

        public static WorkOrder ParseWorkOrder(object o) => new WorkOrder
        {
            Id = Json.Str(o, "id", ""),
            Kind = Json.Str(o, "kind", ""),
            State = Json.Str(o, "state", "draft"),
            Crew = Json.Str(o, "crew"),
            DecidedBy = Json.Str(o, "decided_by"),
            Reason = Json.Str(o, "reason"),
            Justification = Json.Str(o, "justification"),
            RecommendationId = (int?)Json.Num(o, "recommendation_id"),
            Approved = Json.Bool(o, "approved"),
            CreatedAt = OptionalTime(o, "created_at"),
            PlannedStart = OptionalTime(o, "planned_start"),
            PlannedEnd = OptionalTime(o, "planned_end"),
            SentAt = OptionalTime(o, "sent_at"),
            StartedAt = OptionalTime(o, "started_at"),
            FinishedAt = OptionalTime(o, "finished_at"),
            DurationH = Json.Num(o, "duration_h"),
        };

        void ReadCrews(List<object> crews)
        {
            Crews.Clear();
            foreach (var c in crews ?? new List<object>())
                Crews.Add(new CrewStatus
                {
                    Name = Json.Str(c, "name", "crew"),
                    State = Json.Str(c, "state", ""),
                    WorkOrder = Json.Str(c, "work_order"),
                    NextStart = OptionalTime(c, "next_start"),
                });
        }

        static List<GridEvent> ParseGridEvents(object grid)
        {
            var events = grid == null ? null : Json.Arr(grid, "events");
            if (events == null) return null;
            var parsed = new List<GridEvent>();
            foreach (var e in events)
            {
                string kind = Json.Str(e, "kind", "");
                parsed.Add(new GridEvent
                {
                    Id = Json.Str(e, "id", ""),
                    Kind = kind,
                    Label = Json.Str(e, "label") ?? SiteModel.GridTitle(kind),
                    Detail = Json.Str(e, "detail"),
                    StartedAt = Time(e, "started_at"),
                    EndedAt = OptionalTime(e, "ended_at"),
                    Active = Json.Bool(e, "active"),
                });
            }
            return parsed;
        }

        void ApplyTraining(Dictionary<string, object> data)
        {
            if (data == null) return;
            string type = Json.Str(data, "type");
            if (type == "debrief")
            {
                var debrief = Json.Obj(data, "debrief");
                if (Training == null || debrief == null || Json.Str(data, "session_id") != Training.SessionId) return;
                ParseDebrief(Training, debrief);
                Training.DebriefPending = false;
                return;
            }
            if (type != "state") return;
            string id = Json.Str(data, "session_id");
            var view = Training != null && Training.SessionId == id ? Training : new TrainingView { SessionId = id };
            var scenario = Json.Obj(data, "scenario");
            view.Title = Json.Str(scenario, "title", "Training");
            view.Briefing = Json.Str(scenario, "briefing", "");
            view.TeachingPoint = Json.Str(scenario, "teaching_point", "");
            view.DurationH = Json.Num(scenario, "duration_h") ?? 0;
            view.AdvisorShown = Json.Str(scenario, "advisor") == "shown";
            view.Trainee = Json.Str(data, "trainee", "");
            view.State = Json.Str(data, "state", "running");
            view.Speed = Json.Num(data, "speed") ?? 0;
            var clock = Json.Obj(data, "clock");
            view.SimTime = Time(clock, "time");
            view.ElapsedH = Json.Num(clock, "elapsed_h") ?? 0;
            view.RemainingH = Json.Num(clock, "remaining_h") ?? 0;
            view.DispatchMw = Json.Num(data, "dispatch_mw");
            view.PriceMultiplier = Json.Num(data, "price_multiplier") ?? 1.0;
            var cost = Json.Obj(data, "cost_of_waiting");
            view.Wash = ParseCost(Json.Obj(cost, "wash"));
            view.Filter = ParseCost(Json.Obj(cost, "filter"));
            view.Notices.Clear();
            foreach (var n in Json.Arr(data, "notices") ?? new List<object>()) view.Notices.Add(ParseNotice(n));
            view.Advice.Clear();
            foreach (var a in Json.Arr(data, "advice") ?? new List<object>())
                view.Advice.Add(new TrainingNotice { AtH = Json.Num(a, "at_h") ?? 0, Text = Json.Str(a, "text", ""), Source = "advisor", Kind = Json.Str(a, "kind", "") });
            view.DebriefPending = Json.Str(data, "debrief") == "pending" && !view.HasDebrief;
            view.DebriefFailed = Json.Str(data, "debrief") == "failed" && !view.HasDebrief;
            Training = view;
        }

        static TrainingNotice ParseNotice(object o) => new TrainingNotice
        {
            AtH = Json.Num(o, "at_h") ?? 0,
            Text = Json.Str(o, "text", ""),
            Source = Json.Str(o, "source", "scenario"),
            Kind = Json.Str(o, "kind", "notice"),
        };

        static WaitingCost ParseCost(Dictionary<string, object> o) => o == null ? null : new WaitingCost
        {
            RateUsdH = Json.Num(o, "loss_rate_usd_h") ?? 0,
            SinceLastUsd = Json.Num(o, "loss_since_last_usd") ?? 0,
            ActionUsd = Json.Num(o, "action_cost_usd") ?? 0,
        };

        static void ParseDebrief(TrainingView view, Dictionary<string, object> d)
        {
            view.Verdict = Json.Str(d, "verdict", "");
            view.TeachingPoint = Json.Str(d, "teaching_point", view.TeachingPoint);
            view.TailDays = Json.Num(d, "tail_days") ?? 0;
            view.EndedEarlyH = Json.Num(d, "ended_early_h");
            view.Limits = Json.Str(d, "limits", "");
            view.Debrief.Clear();
            var runs = Json.Obj(d, "runs");
            var labels = Json.Obj(d, "labels");
            var deltas = Json.Obj(d, "delta_usd");
            if (runs == null) return;
            foreach (var key in new[] { "trainee", "advisor", "hindsight", "do_nothing" })
            {
                var run = Json.Obj(runs, key);
                if (run == null) continue;
                var session = Json.Obj(run, "session");
                var acts = new List<string>();
                foreach (var a in Json.Arr(run, "actions") ?? new List<object>())
                    if (Json.Bool(a, "accepted"))
                        acts.Add($"{SiteModel.Pretty(Json.Str(a, "command", ""))} at {SiteModel.Number(Json.Num(a, "at_h") ?? 0, 1)} h");
                view.Debrief.Add(new DebriefRow
                {
                    Key = key,
                    Label = Json.Str(labels, key, key),
                    TotalUsd = Json.Num(run, "total_usd") ?? 0,
                    DeltaUsd = key == "trainee" ? (double?)null : Json.Num(deltas, key),
                    Trips = (int)(Json.Num(session, "trips") ?? 0),
                    Washes = (int)(Json.Num(session, "washes") ?? 0),
                    FilterChanges = (int)(Json.Num(session, "filter_changes") ?? 0),
                    Actions = acts.Count > 0 ? string.Join(", ", acts) : "no maintenance",
                });
            }
        }

        static Telemetry ParseTelemetry(object o)
        {
            var t = new Telemetry { Time = Time(o, "time"), Status = Json.Str(o, "status", "unknown"), Seq = (long)(Json.Num(o, "seq") ?? 0) };
            var tags = Json.Obj(o, "tags");
            if (tags != null)
                foreach (var kv in tags)
                    if (kv.Value is double v) t.Tags[kv.Key] = v;
            return t;
        }

        static Health ParseHealth(object o)
        {
            var h = new Health
            {
                Time = Time(o, "time"),
                Status = Json.Str(o, "status", ""),
                Reference = Json.Str(o, "reference", ""),
                ModelRev = Json.Str(o, "model_rev", ""),
            };
            foreach (var kv in Json.Obj(o, "mean") ?? new Dictionary<string, object>()) if (kv.Value is double v) h.Mean[kv.Key] = v;
            foreach (var kv in Json.Obj(o, "std") ?? new Dictionary<string, object>()) if (kv.Value is double v) h.Std[kv.Key] = v;
            var alarm = Json.Obj(o, "alarm");
            if (alarm != null) h.Alarm = new SensorAlarm { Statistic = Json.Num(alarm, "statistic") ?? 0, Suspect = Json.Str(alarm, "suspect"), Bias = Json.Num(alarm, "bias_estimate") };
            foreach (var s in Json.Arr(o, "excluded_sensors") ?? new List<object>()) h.Excluded.Add(Convert.ToString(s, CultureInfo.InvariantCulture));
            return h;
        }

        static Recommendation ParseRecommendation(object o) => new Recommendation
        {
            Id = (int)(Json.Num(o, "id") ?? 0),
            Kind = Json.Str(o, "kind", ""),
            Justification = Json.Str(o, "justification", ""),
            Status = Json.Str(o, "status", "open"),
        };

        static Ack ParseAck(object o) => new Ack
        {
            Command = Json.Str(Json.Obj(o, "command"), "command", "command"),
            Accepted = Json.Bool(o, "accepted"),
            Reason = Json.Str(o, "reason"),
            RequestId = Json.Str(Json.Obj(o, "command"), "request_id"),
        };

        static Operation ParseOperation(object o) => new Operation
        {
            RequestId = Json.Str(o, "request_id"),
            Command = Json.Str(o, "command", ""),
            Mw = Json.Num(o, "mw"),
            DecidedBy = Json.Str(o, "decided_by", ""),
            Time = Time(o, "time"),
        };
    }
}
