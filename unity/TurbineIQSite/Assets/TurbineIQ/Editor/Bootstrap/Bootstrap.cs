using System.IO;
using UnityEditor;
using UnityEditor.PackageManager;
using UnityEditor.PackageManager.Requests;
using UnityEngine;

namespace TurbineIQ.EditorTools
{
    /// <summary>
    /// Step 1: adds the packages the worksite needs (URP and glTFast), at the versions this editor recommends.
    /// Batch mode: Unity -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.Bootstrap.Run
    /// </summary>
    public static class Bootstrap
    {
        static readonly string[] Packages = { "com.unity.render-pipelines.universal", "com.unity.cloud.gltfast" };
        const string Flag = "turbineiq.bootstrap.exit";
        static AddAndRemoveRequest request;

        [MenuItem("TurbineIQ/1. Install packages", priority = 1)]
        public static void Run()
        {
            SessionState.SetBool(Flag, Application.isBatchMode);
            UseInputManager();
            Debug.Log("TurbineIQ: adding " + string.Join(", ", Packages));
            request = Client.AddAndRemove(Packages, null);
            EditorApplication.update += Poll;
        }

        static void Poll()
        {
            if (request == null || !request.IsCompleted) return;
            EditorApplication.update -= Poll;
            if (request.Status == StatusCode.Success)
            {
                foreach (var package in request.Result) Debug.Log($"TurbineIQ: package {package.name} {package.version}");
                Debug.Log("TurbineIQ: packages installed. Next: TurbineIQ > 2. Build worksite scene.");
            }
            else
            {
                Debug.LogError("TurbineIQ: package install failed: " + request.Error?.message);
                if (Application.isBatchMode) EditorApplication.Exit(1);
            }
            // In batch mode, exit once the editor has compiled the new packages (it may reload first).
            WaitThenExit();
        }

        /// <summary>
        /// The worksite reads mouse and keys through the built-in Input Manager unless the Input System package is
        /// installed. If the project was created with only the new backend enabled and without the package,
        /// switch it to the Input Manager (takes effect the next time the editor opens).
        /// </summary>
        static void UseInputManager()
        {
            if (File.Exists("Packages/manifest.json") && File.ReadAllText("Packages/manifest.json").Contains("com.unity.inputsystem")) return;
            var assets = AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/ProjectSettings.asset");
            if (assets.Length == 0) return;
            var so = new SerializedObject(assets[0]);
            var handler = so.FindProperty("activeInputHandler");
            if (handler == null || handler.intValue != 1) return;
            handler.intValue = 0;
            so.ApplyModifiedPropertiesWithoutUndo();
            AssetDatabase.SaveAssets();
            Debug.Log("TurbineIQ: input handling set to the Input Manager.");
        }

        [InitializeOnLoadMethod]
        static void WaitThenExit()
        {
            if (!Application.isBatchMode || !SessionState.GetBool(Flag, false)) return;
            EditorApplication.update -= ExitWhenIdle;
            EditorApplication.update += ExitWhenIdle;
        }

        static double idleSince = -1;

        static void ExitWhenIdle()
        {
            if (EditorApplication.isCompiling || EditorApplication.isUpdating) { idleSince = -1; return; }
            if (idleSince < 0) { idleSince = EditorApplication.timeSinceStartup; return; }
            if (EditorApplication.timeSinceStartup - idleSince < 5) return;
            SessionState.EraseBool(Flag);
            Debug.Log("TurbineIQ: bootstrap done.");
            EditorApplication.Exit(0);
        }
    }
}
