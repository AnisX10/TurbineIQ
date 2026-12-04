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

        public Telemetry Latest => Telemetry.Count > 0 ? Telemetry[Telemetry.Count - 1] : null;
        public Health LatestHealth => Health.Count > 0 ? Health[Health.Count - 1] : null;

        public event Action Changed;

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
