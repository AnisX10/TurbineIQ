#if UNITY_EDITOR
using UnityEditor;
using UnityEditor.SceneManagement;

namespace TurbineIQ.EditorTools
{
    /// <summary>
    /// The review screenshots without a player build: plays the built scene in the editor and lets ShotRunner take the
    /// same views. Works in batch mode, where ShotRunner draws into textures because there is no game view:
    /// Unity -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.ReviewShots.Run
    /// -tiq-replay-file grid-record.jsonl -tiq-grid-shots C:\path (no -quit: it exits by itself when done).
    /// </summary>
    public static class ReviewShots
    {
        public static void Run()
        {
            EditorSceneManager.OpenScene(SceneBuilder.ScenePath);
            // The labels are placed from Screen.height, so it has to match the textures ShotRunner draws into.
            PlayModeWindow.SetCustomRenderingResolution(1600, 900, "Review shots");
            EditorApplication.EnterPlaymode();
        }
    }
}
#endif
