using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine.SceneManagement;

namespace Airy
{
    internal static class AiryDemoScene
    {
        private const string DemoPath = "Assets/Scenes/AiryHouse.unity";
        private const string TemplatePath = "Assets/Scenes/SampleScene.unity";

        [InitializeOnLoadMethod]
        private static void OpenDemoOnStartup()
        {
            if (!UnityEngine.Application.isBatchMode)
                EditorApplication.delayCall += ReplaceOpenTemplate;
        }

        private static void ReplaceOpenTemplate()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || SceneManager.sceneCount != 1)
                return;

            Scene scene = SceneManager.GetActiveScene();
            if (scene.path == TemplatePath && !scene.isDirty)
                EditorSceneManager.OpenScene(DemoPath);
        }

        [MenuItem("Airy/Play House Demo")]
        private static void PlayDemo()
        {
            if (SceneManager.GetActiveScene().path != DemoPath)
            {
                if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
                    return;

                EditorSceneManager.OpenScene(DemoPath);
            }

            EditorApplication.EnterPlaymode();
        }

        [MenuItem("Airy/Play House Demo", true)]
        private static bool CanPlayDemo() => !EditorApplication.isPlayingOrWillChangePlaymode;
    }
}
