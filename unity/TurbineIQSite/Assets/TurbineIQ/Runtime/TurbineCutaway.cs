using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace TurbineIQ
{
    /// <summary>
    /// Opens the gas turbine package from the site view: the enclosure fades to a see-through shell and stops casting
    /// shadows, so the machine inside (gas_turbine_internals.glb) shows in daylight. Closing reverses it. The machine is
    /// drawn while open, and also while <see cref="MachineShown"/> (the walking operator is at or inside the package,
    /// which stays solid). Which sections can be inspected is the app's call (<see cref="SiteBinder.SetPackageOpen"/>).
    /// </summary>
    public sealed class TurbineCutaway : MonoBehaviour
    {
        [Tooltip("Root of the instantiated gas_turbine_internals.glb.")]
        public Transform internals;
        [Tooltip("URP Lit, transparent (TurbineIQ/Settings/EnclosureGhost.mat). Referenced here so the player keeps its shader variant.")]
        public Material ghostMaterial;
        [Range(0f, 1f)] public float openAlpha = 0.14f;
        public float fadeSeconds = 0.45f;

        public bool IsOpen { get; private set; }
        /// <summary>The machine is drawn without the see-through shell (the operator is at or inside the package).</summary>
        public bool MachineShown { get; private set; }
        public bool Available => internals != null && shell.Count > 0;

        SiteBinder binder;
        readonly List<(Renderer renderer, Material[] original, Material[] ghost, ShadowCastingMode shadows)> shell =
            new List<(Renderer, Material[], Material[], ShadowCastingMode)>();
        float amount;          // 0 closed, 1 open
        bool target, swapped;

        static readonly int BaseColorId = Shader.PropertyToID("_BaseColor");
        static readonly int BaseMapId = Shader.PropertyToID("_BaseMap");
        static readonly string[] TextureNames = { "baseColorTexture", "_BaseMap", "_MainTex", "_BaseColorMap" };
        static readonly string[] ColorNames = { "baseColorFactor", "_BaseColor", "_Color" };

        public void Bind(SiteBinder siteBinder)
        {
            binder = siteBinder;
            if (internals == null)
            {
                var found = GameObject.Find("gas_turbine_internals");
                if (found != null) internals = found.transform;
            }
            if (internals == null || binder == null || !binder.Assets.TryGetValue(SiteModel.Package, out var package))
            {
                Debug.LogWarning("TurbineIQ: no turbine internals or package; the enclosure stays closed.");
                return;
            }
            binder.BindSections(internals);
            if (ghostMaterial == null) ghostMaterial = DefaultGhost();

            foreach (var renderer in package.Root.GetComponentsInChildren<Renderer>())
            {
                var original = renderer.sharedMaterials;
                var ghost = new Material[original.Length];
                for (int i = 0; i < original.Length; i++) ghost[i] = MakeGhost(original[i]);
                shell.Add((renderer, original, ghost, renderer.shadowCastingMode));
            }
            foreach (var renderer in internals.GetComponentsInChildren<Renderer>())
            {
                renderer.shadowCastingMode = ShadowCastingMode.On;
                renderer.receiveShadows = true;
            }
            internals.gameObject.SetActive(false);
        }

        Material MakeGhost(Material source)
        {
            var ghost = new Material(ghostMaterial) { name = (source != null ? source.name : "shell") + " (see-through)" };
            if (source == null) return ghost;
            foreach (var name in TextureNames)
                if (source.HasProperty(name) && source.GetTexture(name) != null) { ghost.SetTexture(BaseMapId, source.GetTexture(name)); break; }
            foreach (var name in ColorNames)
                if (source.HasProperty(name))
                {
                    var c = source.GetColor(name);
                    ghost.SetColor(BaseColorId, new Color(c.r, c.g, c.b, 1f));
                    break;
                }
            return ghost;
        }

        static Material DefaultGhost()
        {
            var shader = Shader.Find("Universal Render Pipeline/Lit");
            var material = new Material(shader) { name = "Enclosure see-through (runtime)" };
            MakeTransparent(material);
            return material;
        }

        /// <summary>URP Lit set to alpha-blended transparency, the same switches the material inspector makes.</summary>
        public static void MakeTransparent(Material material)
        {
            material.SetFloat("_Surface", 1f);
            material.SetFloat("_Blend", 0f);
            material.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
            material.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
            material.SetFloat("_SrcBlendAlpha", (float)BlendMode.One);
            material.SetFloat("_DstBlendAlpha", (float)BlendMode.OneMinusSrcAlpha);
            material.SetFloat("_ZWrite", 0f);
            material.SetFloat("_Cull", (float)CullMode.Back);
            material.SetFloat("_Smoothness", 0.35f);
            material.SetFloat("_Metallic", 0f);
            material.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
            material.DisableKeyword("_ALPHATEST_ON");
            material.SetOverrideTag("RenderType", "Transparent");
            material.renderQueue = (int)RenderQueue.Transparent;
            material.SetShaderPassEnabled("ShadowCaster", false);
            material.SetShaderPassEnabled("DepthOnly", false);
        }

        /// <summary>Asks for the package open or closed; the fade runs over the next frames.</summary>
        public void SetOpen(bool open)
        {
            if (!Available || open == target) return;
            target = open;
            if (open)
            {
                internals.gameObject.SetActive(true);
                Swap(true);
                IsOpen = true;
            }
            else IsOpen = false;
        }

        /// <summary>Draws the machine inside the solid enclosure, or stops drawing it once the shell is closed too.</summary>
        public void ShowMachine(bool show)
        {
            if (!Available || show == MachineShown) return;
            MachineShown = show;
            if (show) internals.gameObject.SetActive(true);
            else if (!target && amount <= 0f) internals.gameObject.SetActive(false);
        }

        void Swap(bool ghost)
        {
            if (swapped == ghost) return;
            swapped = ghost;
            foreach (var part in shell)
            {
                part.renderer.sharedMaterials = ghost ? part.ghost : part.original;
                part.renderer.shadowCastingMode = ghost ? ShadowCastingMode.Off : part.shadows;
            }
        }

        void Update()
        {
            if (!Available) return;
            float goal = target ? 1f : 0f;
            if (Mathf.Approximately(amount, goal)) return;
            amount = Mathf.MoveTowards(amount, goal, Time.unscaledDeltaTime / Mathf.Max(0.05f, fadeSeconds));
            float eased = amount * amount * (3f - 2f * amount);
            float alpha = Mathf.Lerp(1f, openAlpha, eased);
            foreach (var part in shell)
                foreach (var material in part.ghost)
                {
                    var c = material.GetColor(BaseColorId);
                    c.a = alpha;
                    material.SetColor(BaseColorId, c);
                }
            if (amount <= 0f && !target)
            {
                Swap(false);
                internals.gameObject.SetActive(MachineShown);
            }
        }
    }
}
