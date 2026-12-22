using System;
using System.Collections;
using System.Collections.Concurrent;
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
        [Tooltip("Recorded stream in StreamingAssets, used in Replay mode or when the API can't be reached.")]
        public string replayFile = "live-record.jsonl";
        [Tooltip("Recorded events per second in Replay mode.")]
        public float replayRate = 4f;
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

        void Awake()
        {
            apiBase = PlayerPrefs.GetString("turbineiq.apiBase", apiBase);
            // Command line: -tiq-api <url> to point at another API, -tiq-replay to start on the recording.
            var args = Environment.GetCommandLineArgs();
            int api = Array.IndexOf(args, "-tiq-api");
            if (api >= 0 && api + 1 < args.Length) apiBase = args[api + 1].TrimEnd('/');
            if (Array.IndexOf(args, "-tiq-replay") >= 0) mode = LinkMode.Replay;
            // -tiq-replay-file <name>: another recording in StreamingAssets, such as grid-record.jsonl (switchyard and work orders).
            int file = Array.IndexOf(args, "-tiq-replay-file");
            if (file >= 0 && file + 1 < args.Length) { replayFile = Path.GetFileName(args[file + 1]); mode = LinkMode.Replay; }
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
                if (fallBackToReplay && failedAttempts >= 3 && !State.HasSnapshot)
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
            var path = Path.Combine(Application.streamingAssetsPath, replayFile);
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
            string success = create ? "Work order added to the board." : action == "approve" ? $"{target} approved." : $"{target} cancelled.";
            StartCoroutine(PostWorkOrder(url, json, success, done));
        }

        static IEnumerator PostWorkOrder(string url, string json, string success, Action<bool, string> done)
        {
            using (var request = new UnityWebRequest(url, "POST"))
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
                request.downloadHandler = new DownloadHandlerBuffer();
                request.SetRequestHeader("Content-Type", "application/json");
                yield return request.SendWebRequest();
                bool ok = request.result == UnityWebRequest.Result.Success;
                string detail = null;
                if (!ok)
                {
                    try { detail = Json.Str(Json.Parse(request.downloadHandler.text), "detail"); } catch (Exception) { }
                    if (string.IsNullOrEmpty(detail)) detail = request.error;
                }
                done?.Invoke(ok, ok ? success : $"Not done ({request.responseCode}): {detail}");
            }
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
            using (var request = new UnityWebRequest($"{apiBase}/api/live/unit/{route}", "POST"))
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
                request.downloadHandler = new DownloadHandlerBuffer();
                request.SetRequestHeader("Content-Type", "application/json");
                yield return request.SendWebRequest();
                bool ok = request.result == UnityWebRequest.Result.Success;
                string detail = null;
                if (!ok)
                {
                    try { detail = Json.Str(Json.Parse(request.downloadHandler.text), "detail"); } catch (Exception) { }
                    if (string.IsNullOrEmpty(detail)) detail = request.error;
                }
                done?.Invoke(ok, ok ? "Sent to the plant simulator. Its answer shows on the screens." : $"Not sent ({request.responseCode}): {detail}");
            }
        }

        IEnumerator PostDecision(int id, bool approve, string decidedBy, Action<bool, string> done)
        {
            var url = $"{apiBase}/api/live/recommendations/{id}/{(approve ? "approve" : "reject")}";
            var body = Encoding.UTF8.GetBytes("{\"decided_by\":\"" + decidedBy.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"}");
            using (var request = new UnityWebRequest(url, "POST"))
            {
                request.uploadHandler = new UploadHandlerRaw(body);
                request.downloadHandler = new DownloadHandlerBuffer();
                request.SetRequestHeader("Content-Type", "application/json");
                yield return request.SendWebRequest();
                bool ok = request.result == UnityWebRequest.Result.Success;
                done?.Invoke(ok, ok ? "Sent to the plant simulator." : $"Not recorded: {request.responseCode} {request.downloadHandler.text}");
            }
        }
    }
}
