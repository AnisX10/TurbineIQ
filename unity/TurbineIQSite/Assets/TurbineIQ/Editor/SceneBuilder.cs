#if TURBINEIQ_URP
using System;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.UIElements;

namespace TurbineIQ.EditorTools
{
    /// <summary>
    /// Step 2: builds the URP render setup and the worksite scene from worksite.glb.
    /// Soft shadows with four cascades, SSAO, HDR with ACES tonemapping and soft bloom, a procedural desert sky,
    /// distance haze, and the TurbineIQ runtime (twin link, HUD, camera, sun, plume).
    /// Batch mode: Unity -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.SceneBuilder.Build -quit
    /// </summary>
    public static class SceneBuilder
    {
        const string Root = "Assets/TurbineIQ";
        const string SettingsDir = Root + "/Settings";
        const string ModelPath = Root + "/Models/worksite.glb";
        const string InternalsPath = Root + "/Models/gas_turbine_internals.glb";
        const string ControlRoomPath = Root + "/Models/control_room.glb";
        const string PackagePath = Root + "/Models/gas_turbine_package.glb";
        const string FilterHousePath = Root + "/Models/filter_house.glb";
        const string SkidPath = Root + "/Models/fuel_gas_skid.glb";
        const string GeneratorPath = Root + "/Models/generator.glb";
        const string SwitchyardPath = Root + "/Models/switchyard.glb";
        internal const string ScenePath = Root + "/Scenes/Worksite.unity";

        [MenuItem("TurbineIQ/2. Build worksite scene", priority = 2)]
        public static void Build()
        {
            try
            {
                BuildScene();
                Debug.Log("TurbineIQ: scene built at " + ScenePath);
            }
            catch (Exception error)
            {
                Debug.LogException(error);
                if (Application.isBatchMode) EditorApplication.Exit(1);
                throw;
            }
        }

        // ------------------------------------------------------------------ helpers

        static void Ensure(string folder)
        {
            if (AssetDatabase.IsValidFolder(folder)) return;
            var parent = System.IO.Path.GetDirectoryName(folder).Replace('\\', '/');
            Ensure(parent);
            AssetDatabase.CreateFolder(parent, System.IO.Path.GetFileName(folder));
        }

        static T Replace<T>(T asset, string path) where T : UnityEngine.Object
        {
            AssetDatabase.DeleteAsset(path);
            AssetDatabase.CreateAsset(asset, path);
            return asset;
        }

        /// <summary>Sets the first serialized property that exists, so the builder survives URP field renames.</summary>
        static void Set(SerializedObject so, object value, params string[] names)
        {
            foreach (var name in names)
            {
                var p = so.FindProperty(name);
                if (p == null) continue;
                switch (value)
                {
                    case bool b: p.boolValue = b; break;
                    case int i: p.intValue = i; break; // for enums this is the value, not the index
                    case float f: p.floatValue = f; break;
                    case Vector3 v: p.vector3Value = v; break;
                    case UnityEngine.Object o: p.objectReferenceValue = o; break;
                }
                return;
            }
            Debug.LogWarning($"TurbineIQ: no serialized field {string.Join(" / ", names)} on {so.targetObject.GetType().Name}; left at default.");
        }

        static T FindAsset<T>(string folder) where T : UnityEngine.Object
        {
            var guid = AssetDatabase.FindAssets("t:" + typeof(T).Name, new[] { folder }).FirstOrDefault();
            return guid == null ? null : AssetDatabase.LoadAssetAtPath<T>(AssetDatabase.GUIDToAssetPath(guid));
        }

        static Transform FindDeep(Transform parent, string name)
        {
            if (parent.name == name) return parent;
            foreach (Transform child in parent)
            {
                var hit = FindDeep(child, name);
                if (hit != null) return hit;
            }
            return null;
        }

        // ------------------------------------------------------------------ render pipeline

        static UniversalRenderPipelineAsset Pipeline()
        {
            var renderer = ScriptableObject.CreateInstance<UniversalRendererData>();
            var rendererSo = new SerializedObject(renderer);
            var post = FindAsset<PostProcessData>("Packages/com.unity.render-pipelines.universal");
            if (post != null) Set(rendererSo, post, "postProcessData", "m_PostProcessData");
            rendererSo.ApplyModifiedPropertiesWithoutUndo();
            Replace(renderer, SettingsDir + "/TurbineIQ_Renderer.asset");
            AddSsao(renderer);

            var pipeline = UniversalRenderPipelineAsset.Create(renderer);
            Replace(pipeline, SettingsDir + "/TurbineIQ_URP.asset");
            var so = new SerializedObject(pipeline);
            Set(so, true, "m_SupportsHDR");
            Set(so, 4, "m_MSAA");
            Set(so, 1f, "m_RenderScale");
            Set(so, true, "m_RequireDepthTexture");
            Set(so, true, "m_MainLightShadowsSupported");
            Set(so, 4096, "m_MainLightShadowmapResolution");
            Set(so, 320f, "m_ShadowDistance");
            Set(so, 4, "m_ShadowCascadeCount");
            Set(so, new Vector3(0.04f, 0.12f, 0.36f), "m_Cascade4Split");
            Set(so, 0.15f, "m_CascadeBorder");
            Set(so, 0.8f, "m_ShadowDepthBias");
            Set(so, 0.7f, "m_ShadowNormalBias");
            Set(so, true, "m_SoftShadowsSupported");
            Set(so, 2, "m_SoftShadowQuality"); // Medium: soft penumbrae, affordable on a 2 GB laptop GPU
            Set(so, 1, "m_ColorGradingMode");  // HDR grading
            Set(so, 32, "m_ColorGradingLutSize");
            Set(so, true, "m_UseSRPBatcher");
            // The package compartment has eight lamps on one interior mesh; URP's default of four would light it patchily.
            Set(so, 8, "m_AdditionalLightsPerObjectLimit");
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(pipeline);
            return pipeline;
        }

        /// <summary>URP's SSAO feature is not public in every version, so it is added by type name.</summary>
        static void AddSsao(UniversalRendererData renderer)
        {
            var type = typeof(UniversalRendererData).Assembly.GetTypes()
                .FirstOrDefault(t => t.Name == "ScreenSpaceAmbientOcclusion" && typeof(ScriptableRendererFeature).IsAssignableFrom(t));
            if (type == null) { Debug.LogWarning("TurbineIQ: SSAO feature not found in this URP version."); return; }
            var feature = (ScriptableRendererFeature)ScriptableObject.CreateInstance(type);
            feature.name = "SSAO";
            AssetDatabase.AddObjectToAsset(feature, renderer);
            renderer.rendererFeatures.Add(feature);
            var so = new SerializedObject(renderer);
            var map = so.FindProperty("m_RendererFeatureMap");
            if (map != null && AssetDatabase.TryGetGUIDAndLocalFileIdentifier(feature, out string _, out long localId))
            {
                map.arraySize++;
                map.GetArrayElementAtIndex(map.arraySize - 1).longValue = localId;
            }
            so.ApplyModifiedPropertiesWithoutUndo();

            var fso = new SerializedObject(feature);
            Set(fso, 1.1f, "m_Settings.Intensity");
            Set(fso, 0.45f, "m_Settings.Radius");
            Set(fso, 0.3f, "m_Settings.DirectLightingStrength");
            Set(fso, 250f, "m_Settings.Falloff");
            fso.ApplyModifiedPropertiesWithoutUndo();
            feature.SetActive(true);
            EditorUtility.SetDirty(feature);
            EditorUtility.SetDirty(renderer);
        }

        static VolumeProfile PostProfile()
        {
            var profile = Replace(ScriptableObject.CreateInstance<VolumeProfile>(), SettingsDir + "/TurbineIQ_Post.asset");
            var tone = profile.Add<Tonemapping>(true);
            tone.mode.Override(TonemappingMode.ACES);
            var bloom = profile.Add<Bloom>(true);
            bloom.threshold.Override(1.05f);
            bloom.intensity.Override(0.28f);
            bloom.scatter.Override(0.62f);
            bloom.highQualityFiltering.Override(true);
            bloom.tint.Override(Color.white);
            var color = profile.Add<ColorAdjustments>(true);
            color.postExposure.Override(0.35f);
            color.contrast.Override(8f);
            color.saturation.Override(6f);
            color.colorFilter.Override(Color.white);
            color.hueShift.Override(0f);
            var balance = profile.Add<WhiteBalance>(true);
            balance.temperature.Override(5f);
            balance.tint.Override(0f);
            var smh = profile.Add<ShadowsMidtonesHighlights>(true);
            smh.shadows.Override(new Vector4(0.97f, 0.99f, 1.04f, 0f));   // slightly cool shadows
            smh.midtones.Override(new Vector4(1f, 1f, 1f, 0f));
            smh.highlights.Override(new Vector4(1.02f, 1f, 0.97f, 0f));   // slightly warm highlights
            var vignette = profile.Add<Vignette>(true);
            vignette.intensity.Override(0.16f);
            vignette.smoothness.Override(0.5f);
            vignette.color.Override(Color.black);
            vignette.center.Override(new Vector2(0.5f, 0.5f));
            vignette.rounded.Override(false);
            foreach (var component in profile.components) AssetDatabase.AddObjectToAsset(component, profile);
            EditorUtility.SetDirty(profile);
            return profile;
        }

        static void UsePipeline(RenderPipelineAsset pipeline)
        {
            GraphicsSettings.defaultRenderPipeline = pipeline;
            int current = QualitySettings.GetQualityLevel();
            for (int i = 0; i < QualitySettings.names.Length; i++)
            {
                QualitySettings.SetQualityLevel(i, false);
                QualitySettings.renderPipeline = pipeline;
            }
            QualitySettings.SetQualityLevel(current, false);
        }

        // ------------------------------------------------------------------ materials

        static Texture2D ImportTexture(string path, bool normal, bool clamp = false, int maxSize = 2048)
        {
            var importer = AssetImporter.GetAtPath(path) as TextureImporter;
            if (importer != null)
            {
                importer.textureType = normal ? TextureImporterType.NormalMap : TextureImporterType.Default;
                importer.wrapMode = clamp ? TextureWrapMode.Clamp : TextureWrapMode.Repeat;
                importer.maxTextureSize = maxSize;
                importer.textureCompression = TextureImporterCompression.CompressedHQ;
                importer.anisoLevel = 8;
                importer.mipmapEnabled = true;
                importer.SaveAndReimport();
            }
            return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        }

        /// <summary>The desert: baked large-scale colour plus a tiling sand detail so it stays crisp near the camera.</summary>
        /// <summary>See-through enclosure material. Saved as an asset and referenced from the scene so the player keeps
        /// URP Lit's transparent variant.</summary>
        static Material GhostMaterial()
        {
            var material = new Material(Shader.Find("Universal Render Pipeline/Lit")) { name = "EnclosureGhost" };
            TurbineCutaway.MakeTransparent(material);
            material.SetColor("_BaseColor", new Color(1f, 1f, 1f, 0.14f));
            return Replace(material, SettingsDir + "/EnclosureGhost.mat");
        }

        static void TerrainMaterial(Transform worksite)
        {
            var terrain = FindDeep(worksite, "terrain");
            var renderer = terrain != null ? terrain.GetComponentInChildren<MeshRenderer>() : null;
            if (renderer == null) return;
            var source = renderer.sharedMaterial;
            Texture baseMap = source != null && source.HasProperty("baseColorTexture") ? source.GetTexture("baseColorTexture") : source != null ? source.mainTexture : null;
            // The baked colour times large-scale variation (patches, dune ridges, wind streaks): models/make_desert_base.py.
            var varied = ImportTexture(Root + "/Textures/desert_base.jpg", false, clamp: true, maxSize: 4096);
            if (varied != null) baseMap = varied;
            var lit = new Material(Shader.Find("Universal Render Pipeline/Lit")) { name = "Desert" };
            lit.SetTexture("_BaseMap", baseMap);
            // SetColor takes sRGB: 0.78 is about 0.57 linear, which brings the bright bake to a sand albedo of about 0.35-0.43.
            lit.SetColor("_BaseColor", new Color(0.78f, 0.78f, 0.78f));
            lit.SetFloat("_Smoothness", 0.16f);
            lit.SetFloat("_Metallic", 0f);
            lit.SetFloat("_SpecularHighlights", 1f);
            lit.SetTexture("_DetailAlbedoMap", ImportTexture(Root + "/Textures/sand_detail.png", false));
            lit.SetTexture("_DetailNormalMap", ImportTexture(Root + "/Textures/sand_detail_normal.png", true));
            lit.SetFloat("_DetailAlbedoMapScale", 1f);
            lit.SetFloat("_DetailNormalMapScale", 0.65f);
            var size = renderer.bounds.size;
            float tiles = Mathf.Max(size.x, size.z) / 2.4f; // the terrain UVs span the whole plane once
            lit.SetTextureScale("_DetailAlbedoMap", new Vector2(tiles, tiles));
            lit.EnableKeyword("_DETAIL_MULX2");
            Replace(lit, SettingsDir + "/Desert.mat");
            renderer.sharedMaterial = lit;
        }

        static Material RingMaterial() =>
            Replace(new Material(Shader.Find("TurbineIQ/Ring")) { name = "Ring" }, SettingsDir + "/Ring.mat");

        static Material SkyMaterial()
        {
            var sky = new Material(Shader.Find("Skybox/Procedural")) { name = "Desert sky" };
            sky.SetFloat("_SunDisk", 2f);
            sky.SetFloat("_SunSize", 0.03f);
            sky.SetFloat("_SunSizeConvergence", 6f);
            sky.SetFloat("_AtmosphereThickness", 0.88f);
            sky.SetColor("_SkyTint", new Color(0.50f, 0.55f, 0.62f));
            sky.SetColor("_GroundColor", new Color(0.62f, 0.54f, 0.44f));
            sky.SetFloat("_Exposure", 1.2f);
            return Replace(sky, SettingsDir + "/DesertSky.mat");
        }

        static PanelSettings Panel()
        {
            var panel = ScriptableObject.CreateInstance<PanelSettings>();
            panel.themeStyleSheet = AssetDatabase.LoadAssetAtPath<ThemeStyleSheet>(Root + "/Resources/TurbineIQTheme.tss");
            panel.scaleMode = PanelScaleMode.ScaleWithScreenSize;
            panel.referenceResolution = new Vector2Int(1600, 900);
            panel.screenMatchMode = PanelScreenMatchMode.MatchWidthOrHeight;
            panel.match = 0.5f;
            return Replace(panel, SettingsDir + "/HudPanel.asset");
        }

        // ------------------------------------------------------------------ control room

        /// <summary>
        /// Swaps the worksite's closed control room box for the enterable building (control_room.glb, in worksite
        /// coordinates). It goes under the "control_room" node, so picking, rings and the inspector work as before.
        /// </summary>
        static Transform PlaceControlRoom(Transform worksite) =>
            PlaceBuilding(worksite, ControlRoomPath, "control_room", "control_room_building", "the control room stays closed");

        /// <summary>The gas turbine package you can walk into, in place of the worksite's closed enclosure.</summary>
        static Transform PlacePackage(Transform worksite) =>
            PlaceBuilding(worksite, PackagePath, "gas_turbine", "gas_turbine_building", "the package stays closed");

        /// <summary>The inlet filter house you can climb up to and walk into, in place of the worksite's closed one.</summary>
        static Transform PlaceFilterHouse(Transform worksite) =>
            PlaceBuilding(worksite, FilterHousePath, "filter_house", "filter_house_building", "the filter house stays closed");

        /// <summary>
        /// Swaps a worksite asset's closed mesh for a building model in the same coordinates, parented under the asset's
        /// node so the twin still binds to it by name.
        /// </summary>
        static Transform PlaceBuilding(Transform worksite, string path, string nodeName, string buildingName, string fallback)
        {
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(path);
            var node = FindDeep(worksite, nodeName);
            if (model == null || node == null)
            {
                Debug.LogWarning($"TurbineIQ: {path} or the {nodeName} node is missing; {fallback}.");
                return null;
            }
            foreach (var collider in node.GetComponentsInChildren<MeshCollider>()) UnityEngine.Object.DestroyImmediate(collider);
            foreach (var renderer in node.GetComponentsInChildren<MeshRenderer>()) UnityEngine.Object.DestroyImmediate(renderer);
            foreach (var filter in node.GetComponentsInChildren<MeshFilter>()) UnityEngine.Object.DestroyImmediate(filter);

            var building = (GameObject)PrefabUtility.InstantiatePrefab(model);
            building.name = buildingName;
            building.transform.SetParent(worksite, false);
            building.transform.SetParent(node, true);
            // Baked colliders for everything: walls and furniture stop the operator, doors swing clear as they come
            // near, and screens and glass stay pickable from the site view.
            foreach (var filter in building.GetComponentsInChildren<MeshFilter>())
                if (filter.GetComponent<MeshCollider>() == null) filter.gameObject.AddComponent<MeshCollider>().sharedMesh = filter.sharedMesh;
            foreach (var renderer in building.GetComponentsInChildren<MeshRenderer>())
            {
                renderer.shadowCastingMode = ShadowCastingMode.On;
                renderer.receiveShadows = true;
            }
            return building.transform;
        }

        /// <summary>
        /// Phase 9c: the work order board on the control room's south wall, behind the desk. A framed 2.6 x 1.3 m screen;
        /// ControlRoomScreens draws its page. Room measures from models/export_control_room_unity.py (Blender x, y, z is
        /// Unity -x, z, -y): the wall lining's face is at Blender y -18.26, between the partition and the door.
        /// </summary>
        static void AddOrdersBoard(Transform building)
        {
            var centre = new Vector3(20.6f, 2.15f, 18.19f);
            var frame = GameObject.CreatePrimitive(PrimitiveType.Cube);
            frame.name = "cr_orders_frame";
            frame.transform.SetPositionAndRotation(centre + Vector3.forward * 0.035f, Quaternion.identity);
            frame.transform.localScale = new Vector3(2.7f, 1.4f, 0.06f);
            var bezel = new Material(Shader.Find("Universal Render Pipeline/Lit")) { name = "OrdersBezel" };
            bezel.SetColor("_BaseColor", new Color(0.06f, 0.06f, 0.07f));
            bezel.SetFloat("_Smoothness", 0.5f);
            frame.GetComponent<MeshRenderer>().sharedMaterial = Replace(bezel, SettingsDir + "/OrdersBezel.mat");
            frame.transform.SetParent(building, true);
            // A quad is seen from its -z side, which is into the room here.
            var screen = GameObject.CreatePrimitive(PrimitiveType.Quad);
            screen.name = ControlRoomScreens.OrdersNode;
            screen.transform.SetPositionAndRotation(centre, Quaternion.identity);
            screen.transform.localScale = new Vector3(2.6f, 1.3f, 1f);
            screen.transform.SetParent(building, true);
        }

        /// <summary>
        /// Phase 8c: the switchyard, the generator breaker and the outgoing line, which worksite.glb doesn't have. The
        /// model's roots are named by asset id, so the twin binds to them like any other worksite asset.
        /// </summary>
        static void PlaceSwitchyard(Transform worksite)
        {
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(SwitchyardPath);
            if (model == null)
            {
                Debug.LogWarning($"TurbineIQ: {SwitchyardPath} is missing; the site ends at the step-up transformer.");
                return;
            }
            var yard = (GameObject)PrefabUtility.InstantiatePrefab(model);
            yard.name = "switchyard_model"; // not an asset id: "switchyard" is a node inside it
            yard.transform.SetParent(worksite, false);
        }

        static Material GlassMaterial()
        {
            var material = new Material(Shader.Find("Universal Render Pipeline/Lit")) { name = "ControlRoomGlass" };
            TurbineCutaway.MakeTransparent(material);
            material.SetColor("_BaseColor", new Color(0.62f, 0.74f, 0.82f, 0.22f));
            material.SetFloat("_Smoothness", 0.94f);
            material.SetFloat("_Metallic", 0f);
            return Replace(material, SettingsDir + "/ControlRoomGlass.mat");
        }

        /// <summary>The control room screens: one UI Toolkit panel drawn into a render texture, mapped region by region.</summary>
        static (PanelSettings panel, Material material) ScreenAssets()
        {
            var texture = new RenderTexture(new RenderTextureDescriptor(ControlRoomScreens.Width, ControlRoomScreens.Height,
                UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8A8_SRGB, 24) { useMipMap = true, autoGenerateMips = true })
            { name = "ControlRoomScreens", filterMode = FilterMode.Trilinear, anisoLevel = 4, wrapMode = TextureWrapMode.Clamp };
            Replace(texture, SettingsDir + "/ControlRoomScreens.renderTexture");

            var panel = ScriptableObject.CreateInstance<PanelSettings>();
            panel.themeStyleSheet = AssetDatabase.LoadAssetAtPath<ThemeStyleSheet>(Root + "/Resources/TurbineIQTheme.tss");
            panel.targetTexture = texture;
            panel.scaleMode = PanelScaleMode.ConstantPixelSize;
            panel.scale = 1f;
            panel.clearColor = true;
            panel.colorClearValue = new Color(0.02f, 0.03f, 0.045f, 1f);
            panel.sortingOrder = -100;
            Replace(panel, SettingsDir + "/ControlRoomScreensPanel.asset");

            var material = new Material(Shader.Find("Universal Render Pipeline/Unlit")) { name = "ControlRoomScreen" };
            material.SetTexture("_BaseMap", texture);
            material.SetColor("_BaseColor", Color.white);
            Replace(material, SettingsDir + "/ControlRoomScreen.mat");
            return (panel, material);
        }

        // ------------------------------------------------------------------ scene

        static void BuildScene()
        {
            Ensure(SettingsDir);
            Ensure(Root + "/Scenes");
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(ModelPath);
            if (model == null)
                throw new InvalidOperationException($"{ModelPath} is missing or not imported. Is glTFast installed (TurbineIQ > 1. Install packages)?");

            var pipeline = Pipeline();
            UsePipeline(pipeline);
            var profile = PostProfile();

            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

            // Worksite model, with picking colliders baked at edit time (imported meshes may not be readable in the player).
            var worksite = (GameObject)PrefabUtility.InstantiatePrefab(model);
            worksite.name = "worksite";
            PlaceSwitchyard(worksite.transform); // before the loops below, so it gets its colliders and shadows with the rest
            foreach (var id in SiteModel.Order.Concat(new[] { "yard" }))
            {
                var node = FindDeep(worksite.transform, id);
                if (node == null) { Debug.LogWarning($"TurbineIQ: '{id}' not found in {ModelPath}"); continue; }
                foreach (var filter in node.GetComponentsInChildren<MeshFilter>())
                    if (filter.GetComponent<MeshCollider>() == null) filter.gameObject.AddComponent<MeshCollider>().sharedMesh = filter.sharedMesh;
            }
            // Everything else (desert, pipe rack, coolers, fence, masts) gets a collider too, so the field operator
            // in walk mode stands on the ground and can't walk through anything.
            foreach (var filter in worksite.GetComponentsInChildren<MeshFilter>())
                if (filter.GetComponent<MeshCollider>() == null) filter.gameObject.AddComponent<MeshCollider>().sharedMesh = filter.sharedMesh;
            foreach (var renderer in worksite.GetComponentsInChildren<MeshRenderer>())
            {
                renderer.shadowCastingMode = renderer.name == "terrain" ? ShadowCastingMode.Off : ShadowCastingMode.On;
                renderer.receiveShadows = true;
            }
            TerrainMaterial(worksite.transform);
            var controlRoomBuilding = PlaceControlRoom(worksite.transform);
            if (controlRoomBuilding != null) AddOrdersBoard(controlRoomBuilding);
            var packageBuilding = PlacePackage(worksite.transform);
            var filterHouseBuilding = PlaceFilterHouse(worksite.transform);
            // Phases 5 and 6: the detailed fuel gas skid and generator (with the load gear and its turning coupling).
            PlaceBuilding(worksite.transform, SkidPath, "fuel_gas_skid", "fuel_gas_skid_detail", "the skid stays simple");
            PlaceBuilding(worksite.transform, GeneratorPath, "generator", "generator_detail", "the generator stays simple");

            // The machine inside the gas turbine package (same coordinates as the worksite), shown when the package opens.
            GameObject internals = null;
            var internalsModel = AssetDatabase.LoadAssetAtPath<GameObject>(InternalsPath);
            if (internalsModel == null) Debug.LogWarning($"TurbineIQ: {InternalsPath} is missing; the package won't open.");
            else
            {
                internals = (GameObject)PrefabUtility.InstantiatePrefab(internalsModel);
                internals.name = "gas_turbine_internals";
                internals.transform.SetParent(worksite.transform, false);
                foreach (var filter in internals.GetComponentsInChildren<MeshFilter>())
                    if (filter.GetComponent<MeshCollider>() == null) filter.gameObject.AddComponent<MeshCollider>().sharedMesh = filter.sharedMesh;
                foreach (var renderer in internals.GetComponentsInChildren<MeshRenderer>())
                {
                    renderer.shadowCastingMode = ShadowCastingMode.On;
                    renderer.receiveShadows = true;
                }
            }

            // Sun
            var sunGo = new GameObject("Sun");
            var sun = sunGo.AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.intensity = 2.4f;
            sun.color = new Color(1f, 0.93f, 0.84f);
            sun.shadows = LightShadows.Soft;
            sun.shadowStrength = 0.9f;
            sunGo.transform.rotation = Quaternion.Euler(30f, -60f, 0f);
            RenderSettings.sun = sun;

            // Sky, ambient, haze
            RenderSettings.skybox = SkyMaterial();
            RenderSettings.ambientMode = AmbientMode.Skybox;
            RenderSettings.ambientIntensity = 1f;
            RenderSettings.defaultReflectionMode = DefaultReflectionMode.Skybox;
            RenderSettings.reflectionIntensity = 1f;
            RenderSettings.fog = true;
            RenderSettings.fogMode = FogMode.ExponentialSquared;
            RenderSettings.fogDensity = 0.0006f; // light haze: the plant stays crisp, the far desert fades into the horizon
            RenderSettings.fogColor = new Color(0.80f, 0.80f, 0.78f);

            var lighting = new LightingSettings { name = "Worksite lighting", bakedGI = false, realtimeGI = false, autoGenerate = false };
            Replace(lighting, SettingsDir + "/WorksiteLighting.lighting");
            Lightmapping.lightingSettings = lighting;

            var probeGo = new GameObject("Site reflections");
            var probe = probeGo.AddComponent<ReflectionProbe>();
            probe.mode = ReflectionProbeMode.Realtime;
            probe.refreshMode = ReflectionProbeRefreshMode.ViaScripting;
            probe.timeSlicingMode = ReflectionProbeTimeSlicingMode.IndividualFaces;
            probe.resolution = 128;
            probe.hdr = true;
            probe.size = new Vector3(700f, 260f, 700f);
            probeGo.transform.position = new Vector3(0f, 12f, 0f);

            // Post-processing
            var volumeGo = new GameObject("Post-processing");
            var volume = volumeGo.AddComponent<Volume>();
            volume.isGlobal = true;
            volume.sharedProfile = profile;

            // Camera
            var camGo = new GameObject("Main Camera") { tag = "MainCamera" };
            var cam = camGo.AddComponent<Camera>();
            cam.fieldOfView = 38f;
            cam.nearClipPlane = 0.3f;
            cam.farClipPlane = 6000f;
            cam.allowHDR = true;
            cam.allowMSAA = true;
            var camData = cam.GetUniversalAdditionalCameraData();
            camData.renderPostProcessing = true;
            camData.antialiasing = AntialiasingMode.None; // MSAA handles the thin rails; no post blur
            camData.stopNaN = true;
            camGo.AddComponent<AudioListener>();
            var orbit = camGo.AddComponent<OrbitCamera>();

            // Twin runtime
            var app = new GameObject("TurbineIQ");
            var link = app.AddComponent<TwinLink>();
            var binder = app.AddComponent<SiteBinder>();
            binder.worksite = worksite.transform;
            binder.ringMaterial = RingMaterial();
            var sunController = app.AddComponent<SunController>();
            sunController.sun = sun;
            sunController.reflections = probe;
            var hudGo = new GameObject("HUD");
            var document = hudGo.AddComponent<UIDocument>();
            document.panelSettings = Panel();
            var hud = hudGo.AddComponent<WorksiteHud>();
            var worksiteApp = app.AddComponent<WorksiteApp>();
            worksiteApp.link = link;
            worksiteApp.binder = binder;
            worksiteApp.orbit = orbit;
            worksiteApp.hud = hud;
            worksiteApp.sun = sunController;
            worksiteApp.plumeMaterial = pipeline.defaultParticleMaterial;
            app.AddComponent<ShotRunner>();
            var cutaway = app.AddComponent<TurbineCutaway>();
            cutaway.internals = internals != null ? internals.transform : null;
            cutaway.ghostMaterial = GhostMaterial();
            worksiteApp.cutaway = cutaway;

            // The gas turbine package you can walk into: doors, roof and lamps.
            if (packageBuilding != null)
            {
                var package = app.AddComponent<PackageRoom>();
                package.building = packageBuilding;
                // Eight lamps light a 21 m compartment with the roof closed: brighter and further than the control room's.
                package.lightIntensity = 14f;
                package.lightRange = 9f;
                worksiteApp.package = package;
            }

            // The inlet filter house: stair tower, doors, roof, aisle lamps and the filter loading tint.
            if (filterHouseBuilding != null)
            {
                var filterHouse = app.AddComponent<FilterHouseRoom>();
                filterHouse.building = filterHouseBuilding;
                // Seven lamps in a 1.7 m aisle between tall filter banks and the hooded walls.
                filterHouse.lightIntensity = 16f;
                filterHouse.lightRange = 8f;
                worksiteApp.filterHouse = filterHouse;
            }

            // The enterable control room: doors, roof and lights (ControlRoom) and its live screens (ControlRoomScreens).
            if (controlRoomBuilding != null)
            {
                var controlRoom = app.AddComponent<ControlRoom>();
                controlRoom.building = controlRoomBuilding;
                controlRoom.glassMaterial = GlassMaterial();
                worksiteApp.controlRoom = controlRoom;
                var (screenPanel, screenMaterial) = ScreenAssets();
                var screensGo = new GameObject("Control room screens");
                screensGo.AddComponent<UIDocument>().panelSettings = screenPanel;
                var screens = screensGo.AddComponent<ControlRoomScreens>();
                screens.building = controlRoomBuilding;
                screens.screenMaterial = screenMaterial;
                worksiteApp.screens = screens;
            }

            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };

            PlayerSettings.companyName = "TurbineIQ";
            PlayerSettings.productName = "TurbineIQ Worksite";
            PlayerSettings.colorSpace = ColorSpace.Linear;
            PlayerSettings.runInBackground = true;
            PlayerSettings.defaultScreenWidth = 1600;
            PlayerSettings.defaultScreenHeight = 900;
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.resizableWindow = true;
            AssetDatabase.SaveAssets();
        }

        // ------------------------------------------------------------------ player

        /// <summary>
        /// The worksite has no Burst code of its own (Burst only comes in as a package dependency), so the player
        /// build skips Burst's ahead-of-time compiler and linker. URP's jobs then run as plain managed code.
        /// </summary>
        static void DisableBurstAot()
        {
            // Burst keeps per-platform AOT settings; the file name has varied between Burst versions, so write each.
            const string json = "{\n  \"MonoBehaviour\": {\n    \"Version\": 4,\n    \"EnableBurstCompilation\": false\n  }\n}\n";
            foreach (var name in new[] { "StandaloneWindows", "StandaloneWindows64", "Win64" })
                System.IO.File.WriteAllText($"ProjectSettings/BurstAotSettings_{name}.json", json);

            // And through Burst's own (internal) settings object, if this Burst version has it.
            var settingsType = AppDomain.CurrentDomain.GetAssemblies()
                .Select(a => a.GetType("Unity.Burst.Editor.BurstPlatformAotSettings", false))
                .FirstOrDefault(t => t != null);
            if (settingsType == null) { Debug.Log("TurbineIQ: Burst settings type not found; using the JSON files only."); return; }
            const System.Reflection.BindingFlags any = System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.Instance |
                                                       System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic;
            foreach (var target in new[] { BuildTarget.StandaloneWindows64, BuildTarget.StandaloneWindows })
            {
                try
                {
                    var get = settingsType.GetMethods(any).FirstOrDefault(m => m.Name == "GetOrCreateSettings" && m.GetParameters().Length == 1);
                    var settings = get?.Invoke(null, new object[] { target });
                    if (settings == null) continue;
                    var field = settingsType.GetField("EnableBurstCompilation", any);
                    var property = settingsType.GetProperty("EnableBurstCompilation", any);
                    if (field != null) field.SetValue(settings, false);
                    else property?.SetValue(settings, false);
                    var save = settingsType.GetMethods(any).FirstOrDefault(m => m.Name == "Save" && m.GetParameters().Length == 1);
                    save?.Invoke(settings, new object[] { target });
                    Debug.Log($"TurbineIQ: Burst AOT off for {target} (field {(field != null ? "set" : property != null ? "set via property" : "missing")}).");
                }
                catch (Exception error)
                {
                    Debug.LogWarning($"TurbineIQ: could not turn Burst AOT off through its settings for {target}: {error.GetBaseException().Message}");
                }
            }
        }

        /// <summary>
        /// Browser build for the online version: WebGL 2, gzip with the loader's own decompression (the host page
        /// can't set Content-Encoding), so the files work from any static host. Plays the recorded twin stream.
        /// Batch mode: Unity -batchmode -projectPath . -buildTarget WebGL -executeMethod TurbineIQ.EditorTools.SceneBuilder.BuildWeb
        /// </summary>
        [MenuItem("TurbineIQ/5. Build web player", priority = 5)]
        public static void BuildWeb()
        {
            PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Gzip;
            PlayerSettings.WebGL.decompressionFallback = true;
            PlayerSettings.WebGL.nameFilesAsHashes = false;
            PlayerSettings.WebGL.dataCaching = false; // the host page fetches with the browser cache
            PlayerSettings.WebGL.exceptionSupport = WebGLExceptionSupport.ExplicitlyThrownExceptionsOnly;
            PlayerSettings.WebGL.memoryGrowthMode = WebGLMemoryGrowthMode.Geometric;
            PlayerSettings.WebGL.maximumMemorySize = 4096;
            PlayerSettings.SetManagedStrippingLevel(UnityEditor.Build.NamedBuildTarget.WebGL, ManagedStrippingLevel.Minimal);
            PlayerSettings.SetUseDefaultGraphicsAPIs(BuildTarget.WebGL, false);
            PlayerSettings.SetGraphicsAPIs(BuildTarget.WebGL, new[] { GraphicsDeviceType.OpenGLES3 });
            var options = new BuildPlayerOptions
            {
                scenes = new[] { ScenePath },
                locationPathName = "Build/Web",
                target = BuildTarget.WebGL,
                options = BuildOptions.None,
            };
            var report = BuildPipeline.BuildPlayer(options);
            var summary = report.summary;
            Debug.Log($"TurbineIQ: web build {summary.result}, {summary.totalErrors} errors, {summary.totalSize / (1024 * 1024)} MB, {summary.totalTime}");
            if (Application.isBatchMode) EditorApplication.Exit(summary.result == UnityEditor.Build.Reporting.BuildResult.Succeeded ? 0 : 1);
        }

        [MenuItem("TurbineIQ/3. Build Windows player", priority = 3)]
        public static void BuildPlayer()
        {
            DisableBurstAot();
            // Fewer build tools to launch (no managed code stripping); the player is a little larger.
            PlayerSettings.SetManagedStrippingLevel(UnityEditor.Build.NamedBuildTarget.Standalone, ManagedStrippingLevel.Disabled);
            // -tiq-out <path to .exe> builds somewhere else, for example while the usual player is open.
            var args = System.Environment.GetCommandLineArgs();
            int outArg = Array.IndexOf(args, "-tiq-out");
            var location = outArg >= 0 && outArg + 1 < args.Length ? args[outArg + 1] : "Build/TurbineIQ Worksite.exe";
            var options = new BuildPlayerOptions
            {
                scenes = new[] { ScenePath },
                locationPathName = location,
                target = BuildTarget.StandaloneWindows64,
                options = BuildOptions.None,
            };
            var report = BuildPipeline.BuildPlayer(options);
            var summary = report.summary;
            Debug.Log($"TurbineIQ: build {summary.result}, {summary.totalErrors} errors, {summary.totalSize / (1024 * 1024)} MB, {summary.totalTime}");
            if (Application.isBatchMode) EditorApplication.Exit(summary.result == UnityEditor.Build.Reporting.BuildResult.Succeeded ? 0 : 1);
        }
    }
}
#endif
