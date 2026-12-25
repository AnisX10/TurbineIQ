using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;

namespace TurbineIQ
{
    public enum LinkMode { Live, Replay }
    public enum LinkStatus { Connecting, Open, Closed, Replaying }

    /// <summary>
    /// Feeds <see cref="TwinState"/> from the twin API's WebSocket, or from a recorded stream when the
    /// live twin isn't running. Approvals go to the API, which forwards them to the plant simulator only.
    /// </summary>
    public sealed class TwinLink : MonoBehaviour
    {
        [Tooltip("TurbineIQ API base URL (the live bridge must run with TURBINEIQ_LIVE=1).")]
        public string apiBase = "http://127.0.0.1:8001";
        public LinkMode mode = LinkMode.Live;
        /// <summary>Two days with a line outage, a wash during it, the work orders and the crews.</summary>
        public const string GridRecording = "grid-record.jsonl";
        /// <summary>Six weeks of fouling, recorded before the switchyard and the work orders existed.</summary>
        public const string FoulingRecording = "live-record.jsonl";
        /// <summary>The recorded stream in StreamingAssets that plays in Replay mode or when the API can't be reached.</summary>
        public string Recording { get; private set; } = GridRecording;
        /// <summary>Recorded events per second in Replay mode. The outage recording is short, so it plays slower.</summary>
        [NonSerialized] public float replayRate;
        public bool fallBackToReplay = true;
        /// <summary>For the review screenshots: holds the recording where it is.</summary>
        [NonSerialized] public bool ReplayPaused;

        public readonly TwinState State = new TwinState();
        public LinkStatus Status { get; private set; } = LinkStatus.Connecting;
        public LinkMode ActiveMode { get; private set; }
        public string LastError { get; private set; }
        public event Action StatusChanged;

        readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
        CancellationTokenSource cancel;
        Coroutine replay;
        int failedAttempts;
        bool everFed;

        void Awake()
        {
            apiBase = PlayerPrefs.GetString("turbineiq.apiBase", apiBase);
            // Command line: -tiq-api <url> to point at another API, -tiq-replay to start on the recording.
            var args = Environment.GetCommandLineArgs();
            int api = Array.IndexOf(args, "-tiq-api");
            if (api >= 0 && api + 1 < args.Length) apiBase = args[api + 1].TrimEnd('/');
            if (Array.IndexOf(args, "-tiq-replay") >= 0) mode = LinkMode.Replay;
            Play(PlayerPrefs.GetString("turbineiq.recording", GridRecording));
            // -tiq-replay-file <name>: a recording in StreamingAssets, whatever was chosen in Settings.
            int file = Array.IndexOf(args, "-tiq-replay-file");
            if (file >= 0 && file + 1 < args.Length) { Play(Path.GetFileName(args[file + 1])); mode = LinkMode.Replay; }
        }

        void Play(string recording)
        {
            Recording = recording;
            replayRate = recording == GridRecording ? 2f : 4f;
        }

        /// <summary>Chooses the recording, and starts it if a recording is playing now.</summary>
        public void SetRecording(string recording)
        {
            PlayerPrefs.SetString("turbineiq.recording", recording);
            Play(recording);
            if (ActiveMode == LinkMode.Replay) Restart(LinkMode.Replay);
            StatusChanged?.Invoke();
        }

        void OnEnable() => Restart(mode);

        void OnDisable() => Stop();

        /// <summary>The web build has no threads or socket client, so it always plays the recorded stream.</summary>
        public static bool LiveSupported =>
#if UNITY_WEBGL && !UNITY_EDITOR
            false;
#else
            true;
#endif

        public void Restart(LinkMode requested)
        {
            Stop();
            if (!LiveSupported) requested = LinkMode.Replay;
            mode = requested;
            failedAttempts = 0;
            // The old source's readings must not stay on screen while the new one loads, or if it never does.
            while (inbox.TryDequeue(out _)) { }
            if (State.HasSnapshot) { everFed = true; State.Clear(); }
            if (requested == LinkMode.Replay) StartReplay();
            else StartLive();
        }

        public void SetApiBase(string value)
        {
            apiBase = value.TrimEnd('/');
            PlayerPrefs.SetString("turbineiq.apiBase", apiBase);
            Restart(LinkMode.Live);
        }

        void Stop()
        {
            cancel?.Cancel();
            cancel = null;
            if (replay != null) StopCoroutine(replay);
            replay = null;
        }

        void SetStatus(LinkStatus status)
        {
            if (Status == status) return;
            Status = status;
            StatusChanged?.Invoke();
        }

        void Update()
        {
            // Apply everything that arrived since the last frame, on the main thread.
            int applied = 0;
            while (applied < 200 && inbox.TryDequeue(out var message))
            {
                try { State.Apply(message); }
                catch (Exception error) { Debug.LogWarning($"TurbineIQ: dropped a malformed frame ({error.Message})"); }
                applied++;
            }
        }

        // ---------------------------------------------------------------- live

        void StartLive()
        {
            ActiveMode = LinkMode.Live;
            cancel = new CancellationTokenSource();
            var token = cancel.Token;
            var url = apiBase.Replace("https://", "wss://").Replace("http://", "ws://") + "/api/live/stream";
            Task.Run(() => LiveLoop(url, token));
        }

        async Task LiveLoop(string url, CancellationToken token)
        {
            var buffer = new byte[1 << 16];
            int backoff = 1;
            while (!token.IsCancellationRequested)
            {
                using (var socket = new ClientWebSocket())
                {
                    try
                    {
                        MainThread(() => SetStatus(LinkStatus.Connecting));
                        await socket.ConnectAsync(new Uri(url), token);
                        backoff = 1;
                        failedAttempts = 0;
                        MainThread(() => { LastError = null; SetStatus(LinkStatus.Open); });
                        var text = new StringBuilder();
                        while (socket.State == WebSocketState.Open && !token.IsCancellationRequested)
                        {
                            var result = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), token);
                            if (result.MessageType == WebSocketMessageType.Close) break;
                            text.Append(Encoding.UTF8.GetString(buffer, 0, result.Count));
                            if (!result.EndOfMessage) continue;
                            inbox.Enqueue(text.ToString());
                            text.Clear();
                        }
                    }
                    catch (OperationCanceledException) { return; }
                    catch (Exception error)
                    {
                        var message = error.Message;
                        MainThread(() => LastError = message);
                        failedAttempts++;
                    }
                }
                if (token.IsCancellationRequested) return;
                MainThread(() => SetStatus(LinkStatus.Closed));
                // Only at start-up: someone who then switches to the live twin gets no recording in its place.
                if (fallBackToReplay && failedAttempts >= 3 && !State.HasSnapshot && !everFed)
                {
                    MainThread(StartReplayFallback);
                    return;
                }
                await Task.Delay(TimeSpan.FromSeconds(backoff), token).ContinueWith(_ => { });
                backoff = Math.Min(backoff * 2, 16);
            }
        }

        readonly ConcurrentQueue<Action> mainThread = new ConcurrentQueue<Action>();
        void MainThread(Action action) => mainThread.Enqueue(action);

        void LateUpdate()
        {
            while (mainThread.TryDequeue(out var action)) action();
        }

        void StartReplayFallback()
        {
            Debug.Log("TurbineIQ: live API not reachable, replaying the recorded twin stream.");
            Stop();
            StartReplay();
        }

        // ---------------------------------------------------------------- replay

        void StartReplay()
        {
            ActiveMode = LinkMode.Replay;
            replay = StartCoroutine(ReplayLoop());
        }

        IEnumerator ReplayLoop()
        {
            var path = Path.Combine(Application.streamingAssetsPath, Recording);
            string[] lines;
            if (path.Contains("://"))
            {
                using (var request = UnityWebRequest.Get(path))
                {
                    yield return request.SendWebRequest();
                    lines = request.result == UnityWebRequest.Result.Success ? request.downloadHandler.text.Split('\n') : new string[0];
                }
            }
            else lines = File.Exists(path) ? File.ReadAllLines(path) : new string[0];

            if (lines.Length == 0)
            {
                LastError = $"No recorded stream at {path}";
                SetStatus(LinkStatus.Closed);
                yield break;
            }
            SetStatus(LinkStatus.Replaying);
            while (true)
            {
                foreach (var line in lines)
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    while (ReplayPaused) yield return null;
                    inbox.Enqueue(line);
                    // Snapshots land instantly; events are paced so motion and trends read naturally.
                    if (!line.Contains("\"snapshot\"")) yield return new WaitForSeconds(1f / Mathf.Max(0.5f, replayRate));
                }
            }
        }

        // ---------------------------------------------------------------- decisions

        public void Decide(int recommendationId, bool approve, string decidedBy, Action<bool, string> done)
        {
            if (ActiveMode == LinkMode.Replay || !LiveSupported)
            {
                done?.Invoke(false, "Replay mode: decisions need the live twin.");
                return;
            }
            StartCoroutine(PostDecision(recommendationId, approve, decidedBy, done));
        }

        /// <summary>
        /// A unit command: "base_load" or "load_setpoint" with a set point in MW (control room), "offline_wash"
        /// (compressor section of the package) or "filter_change" (inlet filter house). The API
        /// forwards it to the plant simulator only, recorded with the person's name; the simulator's ack follows on the stream.
        /// </summary>
        public void Operate(string command, double? mw, string decidedBy, Action<bool, string> done)
        {
            if (ActiveMode == LinkMode.Replay || !LiveSupported)
            {
                done?.Invoke(false, "Replay mode: unit commands need the live twin.");
                return;
            }
            StartCoroutine(PostOperation(command, mw, decidedBy, done));
        }

        /// <summary>
        /// A work order step: "create" (target is the job kind), "approve" or "cancel" (target is the order id). The API
        /// keeps the board and sends an approved job's command to the plant simulator at its planned start.
        /// </summary>
        public void WorkOrder(string action, string target, string decidedBy, Action<bool, string> done)
        {
            if (ActiveMode == LinkMode.Replay || !LiveSupported)
            {
                done?.Invoke(false, "Replay mode: work orders need the live twin.");
                return;
            }
            bool create = action == "create";
            if (!create && action != "approve" && action != "cancel") { done?.Invoke(false, $"{action} is not a work order step."); return; }
            var url = $"{apiBase}/api/live/work-orders" + (create ? "" : $"/{UnityWebRequest.EscapeURL(target)}/{action}");
            var json = "{\"decided_by\":" + Quote(decidedBy) + (create ? ",\"kind\":" + Quote(target) : "") + "}";
            StartCoroutine(Post(url, json, (order, error) =>
            {
                if (error != null) done?.Invoke(false, $"Not done. {error}");
                else
                {
                    var (ok, message) = OrderAnswer(action, TwinState.ParseWorkOrder(order));
                    done?.Invoke(ok, message);
                }
            }));
        }

        /// <summary>
        /// What the API's answer to a work order step means. An approved job that could not be sent also comes back as
        /// 200: the order is then not approved any more and carries the reason.
        /// </summary>
        public static (bool ok, string message) OrderAnswer(string action, WorkOrder order)
        {
            if (action == "create") return (true, $"{order.Id} added to the board.");
            if (action == "cancel") return (true, $"{order.Id} cancelled.");
            if (!order.Approved) return (false, $"{order.Id} is not approved. {order.Reason}".TrimEnd());
            return (true, $"{order.Id}: {order.Status}.");
        }

        const int PostTimeoutS = 20;

        /// <summary>
        /// Sends one JSON request. Hands back the parsed answer, or what went wrong in words. Without a time limit an API
        /// that hangs would leave the buttons disabled.
        /// </summary>
        static IEnumerator Post(string url, string json, Action<object, string> done)
        {
            using (var request = new UnityWebRequest(url, "POST"))
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
                request.downloadHandler = new DownloadHandlerBuffer();
                request.SetRequestHeader("Content-Type", "application/json");
                request.timeout = PostTimeoutS;
                float started = Time.realtimeSinceStartup;
                yield return request.SendWebRequest();
                object body = null;
                try { body = Json.Parse(request.downloadHandler.text); } catch (Exception) { }
                string error = null;
                if (request.result != UnityWebRequest.Result.Success)
                {
                    if (request.responseCode > 0) error = $"The API answered {request.responseCode}: {ErrorDetail(body) ?? request.error}";
                    else if (Time.realtimeSinceStartup - started > PostTimeoutS - 1f)
                        error = $"No answer from the API in {PostTimeoutS} s. It may still have gone through, so check before trying again.";
                    else error = $"The API can't be reached: {request.error}";
                }
                done(body, error);
            }
        }

        /// <summary>FastAPI's "detail": a sentence, or for a request it can't accept a list with a "msg" for each field.</summary>
        public static string ErrorDetail(object body)
        {
            var list = Json.Arr(body, "detail");
            if (list == null) return Json.Str(body, "detail");
            var messages = new List<string>();
            foreach (var item in list)
            {
                var message = Json.Str(item, "msg");
                if (message != null) messages.Add(message);
            }
            return messages.Count > 0 ? string.Join("; ", messages) : null;
        }

        static string Quote(string text) => "\"" + text.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";

        IEnumerator PostOperation(string command, double? mw, string decidedBy, Action<bool, string> done)
        {
            string route;
            switch (command)
            {
                case "base_load": route = "base-load"; break;
                case "load_setpoint": route = "load-setpoint"; break;
                case "offline_wash": route = "offline-wash"; break;
                case "filter_change": route = "filter-change"; break;
                default: done?.Invoke(false, $"{command} is not a unit command."); yield break;
            }
            var json = "{\"decided_by\":" + Quote(decidedBy)
                + (mw != null ? ",\"mw\":" + mw.Value.ToString("R", System.Globalization.CultureInfo.InvariantCulture) : "") + "}";
            yield return Post($"{apiBase}/api/live/unit/{route}", json, (_, error) =>
                done?.Invoke(error == null, error == null ? "Sent to the plant simulator. Its answer shows on the screens." : $"Not sent. {error}"));
        }

        IEnumerator PostDecision(int id, bool approve, string decidedBy, Action<bool, string> done)
        {
            var url = $"{apiBase}/api/live/recommendations/{id}/{(approve ? "approve" : "reject")}";
            yield return Post(url, "{\"decided_by\":" + Quote(decidedBy) + "}", (_, error) =>
                done?.Invoke(error == null, error == null ? "Sent to the plant simulator." : $"Not recorded. {error}"));
        }
    }
}
