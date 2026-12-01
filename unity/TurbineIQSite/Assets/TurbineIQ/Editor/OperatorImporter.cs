#if TURBINEIQ_URP
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

namespace TurbineIQ.EditorTools
{
    /// <summary>
    /// Step 4 (optional): turns Mixamo downloads into the walk-mode operator.
    /// Expects one character FBX (with skin) and animation FBXs whose names contain idle, walk and run
    /// (optionally "button" or "push"). Sets up a Humanoid rig, a Speed blend tree (idle 0, walk 1.5, run 4.2 m/s),
    /// adds a hard hat on the head bone, and saves Resources/TurbineIQOperator.prefab, which WalkController uses
    /// in place of the built-in placeholder.
    /// Batch mode: Unity -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.OperatorImporter.ImportFromArgs
    ///             -tiq-mixamo "C:\path\to\folder" -quit
    /// </summary>
    public static class OperatorImporter
    {
        const string Dir = "Assets/TurbineIQ/Models/Operator";
        const string ControllerPath = Dir + "/Operator.controller";
        const string HatMaterialPath = Dir + "/HardHat.mat";
        const string PrefabPath = "Assets/TurbineIQ/Resources/TurbineIQOperator.prefab";
        const float TargetHeight = 1.78f;

        [MenuItem("TurbineIQ/4. Import Mixamo operator...", priority = 4)]
        public static void ImportFromMenu()
        {
            var folder = EditorUtility.OpenFolderPanel("Folder with the Mixamo FBX files", "", "");
            if (!string.IsNullOrEmpty(folder)) Import(folder);
        }

        public static void ImportFromArgs()
        {
            var args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, "-tiq-mixamo");
            if (i < 0 || i + 1 >= args.Length)
            {
                Debug.LogError("TurbineIQ: pass -tiq-mixamo <folder>.");
                EditorApplication.Exit(1);
                return;
            }
            try { Import(args[i + 1]); }
            catch (Exception error)
            {
                Debug.LogException(error);
                EditorApplication.Exit(1);
            }
        }

        static void Ensure(string folder)
        {
            if (AssetDatabase.IsValidFolder(folder)) return;
            var parent = Path.GetDirectoryName(folder).Replace('\\', '/');
            Ensure(parent);
            AssetDatabase.CreateFolder(parent, Path.GetFileName(folder));
        }

        static bool IsAnimationName(string slug) =>
            new[] { "idle", "walk", "run", "button", "push" }.Any(slug.Contains);

        static string Slug(string name)
        {
            var chars = name.ToLowerInvariant().Select(c => char.IsLetterOrDigit(c) ? c : '_').ToArray();
            return new string(chars).Trim('_');
        }

        public static void Import(string sourceFolder)
        {
            var files = Directory.GetFiles(sourceFolder, "*.fbx", SearchOption.TopDirectoryOnly);
            if (files.Length == 0) throw new Exception($"No .fbx files in {sourceFolder}");
            Ensure(Dir);
            Ensure("Assets/TurbineIQ/Resources");

            // Copy into the project under stable names.
            var copied = new List<string>();
            foreach (var file in files)
            {
                var dest = $"{Dir}/{Slug(Path.GetFileNameWithoutExtension(file))}.fbx";
                File.Copy(file, dest, true);
                copied.Add(dest);
            }
            AssetDatabase.Refresh();

            // The character is the file with a mesh whose name is not an animation. Animations downloaded
            // with skin carry the mesh too, so the name decides first, then size.
            string characterPath = copied
                .Where(p => AssetDatabase.LoadAllAssetsAtPath(p).OfType<Mesh>().Any())
                .OrderBy(p => IsAnimationName(Path.GetFileNameWithoutExtension(p)) ? 1 : 0)
                .ThenByDescending(p => new FileInfo(p).Length)
                .FirstOrDefault();
            if (characterPath == null) throw new Exception("None of the FBX files has a mesh. Download the character with skin.");
            Debug.Log($"TurbineIQ: character is {characterPath}");

            // Character: Humanoid avatar built from its own skeleton, materials and textures extracted for URP.
            var character = (ModelImporter)AssetImporter.GetAtPath(characterPath);
            character.animationType = ModelImporterAnimationType.Human;
            character.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel;
            character.importAnimation = false;
            character.materialImportMode = ModelImporterMaterialImportMode.ImportViaMaterialDescription;
            character.SaveAndReimport();
            var textureDir = Dir + "/Textures";
            Ensure(textureDir);
            character.ExtractTextures(textureDir);
            AssetDatabase.Refresh();
            character.SaveAndReimport();
            ExtractMaterials(characterPath);
            var avatar = AssetDatabase.LoadAllAssetsAtPath(characterPath).OfType<Avatar>().FirstOrDefault();
            if (avatar == null || !avatar.isHuman) throw new Exception("The character did not import as a Humanoid. Download it as FBX for Unity in T-pose.");

            // Animations: share the character's avatar, loop, keep the figure in place.
            AnimationClip idle = null, walk = null, run = null, operate = null;
            foreach (var path in copied.Where(p => p != characterPath))
            {
                var name = Path.GetFileNameWithoutExtension(path);
                var importer = (ModelImporter)AssetImporter.GetAtPath(path);
                importer.animationType = ModelImporterAnimationType.Human;
                importer.avatarSetup = ModelImporterAvatarSetup.CopyFromOther;
                importer.sourceAvatar = avatar;
                importer.importAnimation = true;
                importer.materialImportMode = ModelImporterMaterialImportMode.None;
                bool loop = !name.Contains("button") && !name.Contains("push");
                var clips = importer.defaultClipAnimations;
                foreach (var clip in clips)
                {
                    clip.name = name;
                    clip.loopTime = loop;
                    clip.lockRootRotation = true;
                    clip.keepOriginalOrientation = true;
                    clip.lockRootHeightY = true;
                    clip.keepOriginalPositionY = true;
                    clip.lockRootPositionXZ = true;
                    clip.keepOriginalPositionXZ = true;
                }
                importer.clipAnimations = clips;
                importer.SaveAndReimport();

                var loaded = AssetDatabase.LoadAllAssetsAtPath(path).OfType<AnimationClip>()
                    .FirstOrDefault(c => !c.name.StartsWith("__preview__"));
                if (loaded == null) { Debug.LogWarning($"TurbineIQ: no clip in {path}"); continue; }
                if (name.Contains("idle")) idle = loaded;
                else if (name.Contains("run")) run = loaded;
                else if (name.Contains("walk")) walk = loaded;
                else if (name.Contains("button") || name.Contains("push")) operate = loaded;
                else Debug.LogWarning($"TurbineIQ: {name} is not idle, walk, run or button pushing; skipped.");
            }
            if (idle == null || walk == null) throw new Exception("Need at least an Idle and a Walking animation.");
            if (run == null) Debug.LogWarning("TurbineIQ: no Running animation; running will play the walk faster.");

            // Animator: Speed (m/s) drives a 1D blend of idle, walk and run, thresholds matched to WalkController.
            AssetDatabase.DeleteAsset(ControllerPath);
            var controller = AnimatorController.CreateAnimatorControllerAtPath(ControllerPath);
            controller.AddParameter("Speed", AnimatorControllerParameterType.Float);
            controller.AddParameter("Operate", AnimatorControllerParameterType.Trigger);
            var machine = controller.layers[0].stateMachine;
            var locomotion = controller.CreateBlendTreeInController("Locomotion", out var tree, 0);
            tree.blendType = BlendTreeType.Simple1D;
            tree.blendParameter = "Speed";
            tree.useAutomaticThresholds = false;
            tree.AddChild(idle, 0f);
            tree.AddChild(walk, 1.5f);
            if (run != null) tree.AddChild(run, 4.2f);
            else
            {
                tree.AddChild(walk, 4.2f);
                var children = tree.children;
                children[children.Length - 1].timeScale = 2f;
                tree.children = children;
            }
            machine.defaultState = locomotion;
            if (operate != null)
            {
                var operateState = machine.AddState("Operate");
                operateState.motion = operate;
                var into = machine.AddAnyStateTransition(operateState);
                into.AddCondition(AnimatorConditionMode.If, 0f, "Operate");
                into.duration = 0.2f;
                var back = operateState.AddTransition(locomotion);
                back.hasExitTime = true;
                back.exitTime = 0.9f;
                back.duration = 0.25f;
            }

            // Prefab: the character at a realistic height, facing +Z, with the controller and a hard hat.
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(characterPath);
            var instance = (GameObject)PrefabUtility.InstantiatePrefab(model);
            PrefabUtility.UnpackPrefabInstance(instance, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);
            instance.name = "TurbineIQOperator";
            instance.transform.position = Vector3.zero;
            instance.transform.rotation = Quaternion.identity;

            var renderers = instance.GetComponentsInChildren<Renderer>();
            var bounds = renderers[0].bounds;
            foreach (var r in renderers) bounds.Encapsulate(r.bounds);
            float scale = TargetHeight / Mathf.Max(bounds.size.y, 0.01f);
            instance.transform.localScale *= scale;
            bounds = renderers[0].bounds;
            foreach (var r in renderers) bounds.Encapsulate(r.bounds);
            instance.transform.position += Vector3.up * -bounds.min.y; // feet on the ground

            foreach (var skinned in instance.GetComponentsInChildren<SkinnedMeshRenderer>())
            {
                skinned.updateWhenOffscreen = false;
                skinned.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.On;
            }

            var animator = instance.GetComponent<Animator>() ?? instance.AddComponent<Animator>();
            animator.avatar = avatar;
            animator.runtimeAnimatorController = controller;
            animator.applyRootMotion = false;
            animator.cullingMode = AnimatorCullingMode.CullUpdateTransforms;

            NormalizeMaterials(instance);
            // Mixamo's worker characters already wear a hard hat; add ours only when asked for.
            if (AddHat) AddHardHat(animator, bounds);

            var root = new GameObject("TurbineIQOperator");
            instance.transform.SetParent(root.transform, true);
            PrefabUtility.SaveAsPrefabAsset(root, PrefabPath);
            UnityEngine.Object.DestroyImmediate(root);
            AssetDatabase.SaveAssets();
            Debug.Log($"TurbineIQ: operator saved to {PrefabPath} (character {Path.GetFileName(characterPath)}, scale {scale:0.###}, " +
                      $"idle {idle.name}, walk {walk.name}, run {(run != null ? run.name : "none")}, operate {(operate != null ? operate.name : "none")})");
        }

        /// <summary>Embedded FBX materials are read-only; extract them to .mat assets the importer remaps to.</summary>
        static void ExtractMaterials(string modelPath)
        {
            var materialDir = Dir + "/Materials";
            Ensure(materialDir);
            foreach (var material in AssetDatabase.LoadAllAssetsAtPath(modelPath).OfType<Material>().ToArray())
            {
                var error = AssetDatabase.ExtractAsset(material, $"{materialDir}/{Slug(material.name)}.mat");
                if (!string.IsNullOrEmpty(error)) Debug.LogWarning($"TurbineIQ: could not extract {material.name}: {error}");
            }
            AssetDatabase.WriteImportSettingsIfDirty(modelPath);
            AssetDatabase.ImportAsset(modelPath, ImportAssetOptions.ForceUpdate);
        }

        /// <summary>Set true to put a white hard hat on characters that come without one.</summary>
        public static bool AddHat = false;

        /// <summary>
        /// FBX materials from Mixamo's non-PBR characters can import as metallic or glossy, which reads as near-black
        /// skin and cloth under the desert sun. Make them plain dielectric cloth and skin.
        /// </summary>
        static void NormalizeMaterials(GameObject instance)
        {
            var seen = new HashSet<Material>();
            foreach (var renderer in instance.GetComponentsInChildren<Renderer>())
            {
                foreach (var material in renderer.sharedMaterials)
                {
                    if (material == null || !seen.Add(material)) continue;
                    var target = material;
                    if (!AssetDatabase.GetAssetPath(material).EndsWith(".mat", StringComparison.OrdinalIgnoreCase))
                    {
                        Debug.LogWarning($"TurbineIQ: material {material.name} is still embedded; left as imported.");
                        continue;
                    }
                    if (target.HasProperty("_Metallic")) target.SetFloat("_Metallic", 0f);
                    if (target.HasProperty("_Smoothness")) target.SetFloat("_Smoothness", 0.28f);
                    if (target.HasProperty("_SpecularHighlights")) target.SetFloat("_SpecularHighlights", 1f);
                    if (target.HasProperty("_BaseColor") && target.GetTexture("_BaseMap") != null)
                        target.SetColor("_BaseColor", Color.white);
                    EditorUtility.SetDirty(target);
                    Debug.Log($"TurbineIQ: material {target.name} shader {target.shader.name} map {(target.HasProperty("_BaseMap") && target.GetTexture("_BaseMap") != null)}");
                }
            }
            AssetDatabase.SaveAssets();
        }

        static void AddHardHat(Animator animator, Bounds body)
        {
            var head = animator.GetBoneTransform(HumanBodyBones.Head);
            if (head == null) { Debug.LogWarning("TurbineIQ: no head bone; hard hat skipped."); return; }

            var material = AssetDatabase.LoadAssetAtPath<Material>(HatMaterialPath);
            if (material == null)
            {
                material = new Material(Shader.Find("Universal Render Pipeline/Lit"));
                AssetDatabase.CreateAsset(material, HatMaterialPath);
            }
            material.SetColor("_BaseColor", new Color(0.95f, 0.95f, 0.93f));
            material.SetFloat("_Smoothness", 0.62f);
            EditorUtility.SetDirty(material);

            // In T-pose the top of the head is the top of the body bounds, straight above the head bone.
            float top = body.max.y;
            var hat = new GameObject("Hard hat").transform;
            hat.position = new Vector3(head.position.x, top - 0.035f, head.position.z + 0.005f);
            hat.rotation = Quaternion.identity;
            hat.SetParent(head, true);

            void Piece(PrimitiveType type, Vector3 local, Vector3 size)
            {
                var part = GameObject.CreatePrimitive(type);
                UnityEngine.Object.DestroyImmediate(part.GetComponent<Collider>());
                part.name = type.ToString();
                part.transform.SetParent(hat, false);
                // Undo the head bone's scale so the hat keeps real-world size.
                var lossy = hat.lossyScale;
                part.transform.localPosition = new Vector3(local.x / lossy.x, local.y / lossy.y, local.z / lossy.z);
                part.transform.localScale = new Vector3(size.x / lossy.x, size.y / lossy.y, size.z / lossy.z);
                part.GetComponent<Renderer>().sharedMaterial = material;
            }
            Piece(PrimitiveType.Sphere, Vector3.zero, new Vector3(0.235f, 0.17f, 0.27f));                // shell
            Piece(PrimitiveType.Cylinder, new Vector3(0f, -0.03f, 0.025f), new Vector3(0.28f, 0.005f, 0.33f)); // brim
            Piece(PrimitiveType.Cube, new Vector3(0f, 0.07f, 0f), new Vector3(0.025f, 0.03f, 0.24f));       // ridge
        }
    }
}
#endif
