using System;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Walk mode: a field operator in PPE walking the site, seen over the shoulder. WASD or arrows move relative to
    /// the camera, Shift runs, left-drag looks around, scroll moves the camera in or out, E inspects the equipment
    /// in front. Collides with the equipment, pipe rack and fence; the camera pulls in rather than clip through them.
    ///
    /// The figure is a placeholder built from primitives with a simple procedural gait. If a prefab named
    /// "TurbineIQOperator" is in a Resources folder (a rigged character with an Animator that has a float
    /// parameter "Speed" in m/s), that is used instead.
    /// </summary>
    [RequireComponent(typeof(CharacterController))]
    public sealed class WalkController : MonoBehaviour
    {
        public float walkSpeed = 1.5f;
        public float runSpeed = 4.2f;
        public float acceleration = 9f;
        public float turnSpeed = 600f;
        public float gravity = -20f;
        public float reach = 3.2f;

        [Header("Camera")]
        public float lookSpeed = 0.2f;
        public float minCameraDistance = 1.6f;
        public float maxCameraDistance = 9f;
        public float shoulderOffset = 0.45f;
        public float eyeHeight = 1.62f;

        /// <summary>A click (not a drag) on the view while walking.</summary>
        public event Action<Vector2> Clicked;
        /// <summary>E pressed with equipment in reach.</summary>
        public event Action<string> Inspect;
        /// <summary>Return true when the pointer is over the HUD so walking ignores it.</summary>
        public Func<Vector2, bool> PointerBlocked;
        /// <summary>Return true while the keyboard belongs to the HUD (typing in a text field).</summary>
        public Func<bool> KeysBlocked;
        /// <summary>Return false for equipment that can't be in reach from where the operator is (behind a wall).</summary>
        public Func<string, bool> NearbyFilter;
        /// <summary>For the review screenshots: a move input that stands in for the keyboard when non-zero.</summary>
        public Vector2 ScriptedMove;

        public bool Active { get; private set; }
        public bool IsDragging => dragging && dragMoved;
        public string Nearby { get; private set; }
        public float Speed { get; private set; }
        public float Yaw => yaw;
        public float Pitch => pitch;
        public float CameraDistance => cameraDistance;

        const int IgnoreRaycastLayer = 2;
        static readonly int SpeedId = Animator.StringToHash("Speed");
        static readonly int OperateId = Animator.StringToHash("Operate");

        CharacterController body;
        SiteBinder binder;
        Camera viewCamera;
        Animator animator;
        Transform figure, leftLeg, rightLeg, leftArm, rightArm;
        Vector3 planar;
        float verticalSpeed, yaw, pitch = 10f, goalDistance = 4.2f, cameraDistance = 4.2f, gaitPhase, savedNearClip;
        bool dragging, dragMoved;
        Vector2 pressPosition, lastPointer;
        float pressTime;

        public static WalkController Create(Transform parent, SiteBinder binder, Camera camera)
        {
            var go = new GameObject("Field operator") { layer = IgnoreRaycastLayer };
            go.transform.SetParent(parent, false);
            var body = go.AddComponent<CharacterController>();
            body.height = 1.8f;
            body.radius = 0.3f;
            body.center = new Vector3(0f, 0.9f, 0f);
            body.stepOffset = 0.4f;
            body.slopeLimit = 50f;
            body.skinWidth = 0.03f;
            body.minMoveDistance = 0f;
            var walker = go.AddComponent<WalkController>();
            walker.body = body;
            walker.binder = binder;
            walker.viewCamera = camera;
            walker.BuildFigure();
            go.SetActive(false);
            return walker;
        }

        // ------------------------------------------------------------------ enter / leave

        /// <summary>Starts walking. With no position given, starts beside the control room facing the plant.</summary>
        public void Begin(Vector3? at = null, float? facing = null, float lookDown = 10f)
        {
            Vector3 position;
            float face;
            if (at.HasValue) { position = at.Value; face = facing ?? yaw; }
            else SpawnPoint(out position, out face);
            gameObject.SetActive(true);
            Teleport(position);
            transform.rotation = Quaternion.Euler(0f, face, 0f);
            yaw = face;
            pitch = lookDown;
            goalDistance = cameraDistance = 4.2f;
            planar = Vector3.zero;
            verticalSpeed = 0f;
            savedNearClip = viewCamera.nearClipPlane;
            viewCamera.nearClipPlane = 0.15f;
            Active = true;
            UpdateCamera(1f);
        }

        public void End()
        {
            if (!Active) return;
            Active = false;
            dragging = false;
            Nearby = null;
            viewCamera.nearClipPlane = savedNearClip > 0f ? savedNearClip : 0.3f;
            gameObject.SetActive(false);
        }

        /// <summary>Where the camera looks while walking (the operator's head, offset over the shoulder).</summary>
        public Vector3 FocusPoint => transform.position + Vector3.up * eyeHeight;

        void Teleport(Vector3 position)
        {
            body.enabled = false;
            transform.position = position;
            body.enabled = true;
        }

        void SpawnPoint(out Vector3 position, out float face)
        {
            var site = binder.PlantBounds.center;
            float groundY = 0f;
            Vector3 from = site + Vector3.back * 25f;
            float extent = 0f;
            if (binder.Assets.TryGetValue("control_room", out var room))
            {
                from = room.Bounds.center;
                extent = Mathf.Max(room.Bounds.extents.x, room.Bounds.extents.z);
                groundY = room.GroundY;
            }
            var toward = site - from;
            toward.y = 0f;
            if (toward.sqrMagnitude < 1f) toward = Vector3.forward;
            toward.Normalize();
            var spot = from + toward * (extent + 2.5f);
            position = new Vector3(spot.x, groundY + 0.05f, spot.z);
            // Settle on whatever is underneath (the pad), starting a little above it.
            if (Physics.Raycast(new Vector3(spot.x, groundY + 3f, spot.z), Vector3.down, out var hit, 12f))
                position.y = hit.point.y + 0.05f;
            face = Mathf.Atan2(toward.x, toward.z) * Mathf.Rad2Deg;
        }

        // ------------------------------------------------------------------ per frame

        void Update()
        {
            if (!Active) return;
            float dt = Mathf.Min(Time.unscaledDeltaTime, 0.05f);
            Look();

            var input = ScriptedMove;
            bool keys = KeysBlocked == null || !KeysBlocked();
            if (input == Vector2.zero && keys)
            {
                if (PointerInput.KeyHeld(KeyCode.W) || PointerInput.KeyHeld(KeyCode.UpArrow)) input.y += 1f;
                if (PointerInput.KeyHeld(KeyCode.S) || PointerInput.KeyHeld(KeyCode.DownArrow)) input.y -= 1f;
                if (PointerInput.KeyHeld(KeyCode.D) || PointerInput.KeyHeld(KeyCode.RightArrow)) input.x += 1f;
                if (PointerInput.KeyHeld(KeyCode.A) || PointerInput.KeyHeld(KeyCode.LeftArrow)) input.x -= 1f;
            }
            var wish = Quaternion.Euler(0f, yaw, 0f) * new Vector3(input.x, 0f, input.y);
            if (wish.sqrMagnitude > 1f) wish.Normalize();
            var target = wish * (keys && PointerInput.Shift ? runSpeed : walkSpeed);
            planar = Vector3.MoveTowards(planar, target, acceleration * dt);
            if (planar.sqrMagnitude > 0.02f)
            {
                var face = Quaternion.LookRotation(new Vector3(planar.x, 0f, planar.z));
                transform.rotation = Quaternion.RotateTowards(transform.rotation, face, turnSpeed * dt);
            }

            if (body.isGrounded && verticalSpeed < 0f) verticalSpeed = -2f;
            verticalSpeed += gravity * dt;
            var before = transform.position;
            body.Move((planar + Vector3.up * verticalSpeed) * dt);
            var moved = transform.position - before;
            moved.y = 0f;
            Speed = Mathf.Lerp(Speed, moved.magnitude / Mathf.Max(dt, 1e-4f), 1f - Mathf.Exp(-12f * dt));
            // Walking into a wall: don't keep pushing the stored velocity.
            if (moved.magnitude < planar.magnitude * dt * 0.3f) planar = Vector3.Lerp(planar, Vector3.zero, 0.5f);

            if (transform.position.y < -40f) { SpawnPoint(out var p, out var f); Teleport(p); yaw = f; }

            Animate(dt);
            FindNearby();
            if (keys && Nearby != null && PointerInput.KeyDown(KeyCode.E)) Inspect?.Invoke(Nearby);
        }

        void LateUpdate()
        {
            if (Active) UpdateCamera(Mathf.Min(Time.unscaledDeltaTime, 0.05f));
        }

        void Look()
        {
            var pointer = PointerInput.Position;
            bool overHud = PointerBlocked != null && PointerBlocked(pointer);
            if (!dragging && PointerInput.Pressed(0) && !overHud)
            {
                dragging = true;
                dragMoved = false;
                pressPosition = lastPointer = pointer;
                pressTime = Time.unscaledTime;
            }
            if (dragging)
            {
                var delta = pointer - lastPointer;
                lastPointer = pointer;
                if (!dragMoved && (pointer - pressPosition).sqrMagnitude > 36f) dragMoved = true;
                if (dragMoved)
                {
                    yaw += delta.x * lookSpeed;
                    pitch = Mathf.Clamp(pitch - delta.y * lookSpeed, -25f, 65f);
                }
                if (PointerInput.Released(0) || !PointerInput.Held(0))
                {
                    if (!dragMoved && Time.unscaledTime - pressTime < 0.4f) Clicked?.Invoke(pointer);
                    dragging = false;
                    dragMoved = false;
                }
            }
            float scroll = overHud ? 0f : PointerInput.Scroll;
            if (Mathf.Abs(scroll) > 0.01f)
                goalDistance = Mathf.Clamp(goalDistance * Mathf.Pow(0.88f, scroll), minCameraDistance, maxCameraDistance);
        }

        void UpdateCamera(float dt)
        {
            var rotation = Quaternion.Euler(pitch, yaw, 0f);
            var focus = FocusPoint + rotation * Vector3.right * shoulderOffset;
            // Pull the camera in when something is between it and the operator; ease back out when clear.
            float allowed = goalDistance;
            var back = -(rotation * Vector3.forward);
            if (Physics.SphereCast(focus, 0.22f, back, out var hit, goalDistance, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore))
                allowed = Mathf.Max(0.35f, hit.distance - 0.05f);
            cameraDistance = allowed < cameraDistance ? allowed : Mathf.Lerp(cameraDistance, allowed, 1f - Mathf.Exp(-6f * dt));
            var eye = focus + back * cameraDistance;
            viewCamera.transform.SetPositionAndRotation(eye, rotation);
        }

        void FindNearby()
        {
            string best = null, bestSection = null;
            float bestScore = float.MaxValue, bestSectionScore = float.MaxValue;
            var position = transform.position;
            var forward = transform.forward;
            foreach (var asset in binder.Assets.Values)
            {
                if (!asset.Enabled || (NearbyFilter != null && !NearbyFilter(asset.Id))) continue;
                var closest = asset.Bounds.ClosestPoint(position + Vector3.up);
                var offset = closest - position;
                offset.y = 0f;
                float distance = offset.magnitude;
                if (distance > reach) continue;
                float facing = distance < 0.4f ? 1f : Vector3.Dot(forward, offset / distance);
                if (facing < 0.2f) continue;
                float score = distance - facing;
                if (asset.Parent != null)
                {
                    if (score < bestSectionScore) { bestSectionScore = score; bestSection = asset.Id; }
                }
                else if (score < bestScore) { bestScore = score; best = asset.Id; }
            }
            // Beside the open package, the machine section in front wins over anything else in reach. Big equipment
            // overhead (the filter house and its ducting span the package) would otherwise claim the operator.
            Nearby = bestSection ?? best;
        }

        /// <summary>
        /// The operator turns to the equipment and plays the button-pushing animation (if the character has one),
        /// for an approved command. Movement keys cancel it.
        /// </summary>
        public void PlayOperate(Vector3? toward = null)
        {
            if (!Active) return;
            if (toward.HasValue)
            {
                var flat = toward.Value - transform.position;
                flat.y = 0f;
                if (flat.sqrMagnitude > 0.01f) transform.rotation = Quaternion.LookRotation(flat);
            }
            planar = Vector3.zero;
            if (animator == null) return;
            foreach (var parameter in animator.parameters)
                if (parameter.nameHash == OperateId) { animator.SetTrigger(OperateId); return; }
        }

        // ------------------------------------------------------------------ figure

        void Animate(float dt)
        {
            if (animator != null)
            {
                animator.SetFloat(SpeedId, Speed);
                return;
            }
            if (figure == null) return;
            // Stride about 1.4 m per full cycle at walking pace, a little longer when running.
            float stride = Mathf.Lerp(1.4f, 2.4f, Mathf.InverseLerp(walkSpeed, runSpeed, Speed));
            gaitPhase += Speed / stride * Mathf.PI * 2f * dt;
            float amount = Mathf.Clamp01(Speed / walkSpeed);
            float run = Mathf.InverseLerp(walkSpeed, runSpeed, Speed);
            float swing = Mathf.Sin(gaitPhase) * Mathf.Lerp(24f, 38f, run) * amount;
            leftLeg.localRotation = Quaternion.Euler(swing, 0f, 0f);
            rightLeg.localRotation = Quaternion.Euler(-swing, 0f, 0f);
            leftArm.localRotation = Quaternion.Euler(-swing * 0.75f, 0f, 3f);
            rightArm.localRotation = Quaternion.Euler(swing * 0.75f, 0f, -3f);
            float bob = Mathf.Abs(Mathf.Sin(gaitPhase)) * Mathf.Lerp(0.025f, 0.06f, run) * amount;
            figure.localPosition = new Vector3(0f, bob, 0f);
            figure.localRotation = Quaternion.Euler(Mathf.Lerp(0f, 8f, run) * amount, 0f, 0f);
        }

        void BuildFigure()
        {
            var prefab = Resources.Load<GameObject>("TurbineIQOperator");
            if (prefab != null)
            {
                var character = Instantiate(prefab, transform, false);
                SetLayer(character.transform);
                foreach (var c in character.GetComponentsInChildren<Collider>()) DestroyImmediate(c);
                animator = character.GetComponentInChildren<Animator>();
                return;
            }

            figure = BuildPlaceholder(transform, out leftLeg, out rightLeg, out leftArm, out rightArm);
        }

        /// <summary>The placeholder figure, built from primitives. Also stands in for the maintenance crews (CrewMarkers).</summary>
        public static Transform BuildPlaceholder(Transform parent, out Transform leftLeg, out Transform rightLeg, out Transform leftArm, out Transform rightArm)
        {
            // Placeholder field operator: FR coveralls with reflective bands, hard hat, glasses, gloves, boots, radio.
            var coverall = Mat(new Color(0.90f, 0.40f, 0.08f), 0.25f);
            var reflective = Mat(new Color(0.86f, 0.88f, 0.90f), 0.75f, 0.3f);
            var skin = Mat(new Color(0.72f, 0.53f, 0.42f), 0.35f);
            var helmet = Mat(new Color(0.95f, 0.95f, 0.93f), 0.6f);
            var dark = Mat(new Color(0.08f, 0.08f, 0.09f), 0.3f);
            var glove = Mat(new Color(0.85f, 0.72f, 0.20f), 0.2f);

            var figure = new GameObject("Operator figure").transform;
            figure.SetParent(parent, false);

            Part(PrimitiveType.Capsule, figure, new Vector3(0f, 1.2f, 0f), new Vector3(0.44f, 0.36f, 0.27f), coverall);   // torso
            Part(PrimitiveType.Cylinder, figure, new Vector3(0f, 1.05f, 0f), new Vector3(0.455f, 0.018f, 0.285f), reflective);
            Part(PrimitiveType.Cylinder, figure, new Vector3(0f, 1.3f, 0f), new Vector3(0.455f, 0.018f, 0.285f), reflective);
            Part(PrimitiveType.Cube, figure, new Vector3(0.1f, 1.36f, 0.135f), new Vector3(0.05f, 0.1f, 0.03f), dark);       // radio
            Part(PrimitiveType.Sphere, figure, new Vector3(0f, 1.66f, 0f), new Vector3(0.21f, 0.23f, 0.22f), skin);          // head
            Part(PrimitiveType.Sphere, figure, new Vector3(0f, 1.745f, -0.005f), new Vector3(0.25f, 0.17f, 0.28f), helmet);  // hard hat
            Part(PrimitiveType.Cylinder, figure, new Vector3(0f, 1.715f, 0.02f), new Vector3(0.29f, 0.006f, 0.32f), helmet); // brim
            Part(PrimitiveType.Cube, figure, new Vector3(0f, 1.67f, 0.1f), new Vector3(0.17f, 0.04f, 0.025f), dark);         // glasses

            leftLeg = Limb(figure, new Vector3(-0.11f, 0.92f, 0f), 0.88f, 0.17f, coverall, dark, reflective, true);
            rightLeg = Limb(figure, new Vector3(0.11f, 0.92f, 0f), 0.88f, 0.17f, coverall, dark, reflective, true);
            leftArm = Limb(figure, new Vector3(-0.27f, 1.45f, 0f), 0.64f, 0.12f, coverall, glove, reflective, false);
            rightArm = Limb(figure, new Vector3(0.27f, 1.45f, 0f), 0.64f, 0.12f, coverall, glove, reflective, false);
            return figure;
        }

        static Transform Limb(Transform parent, Vector3 pivot, float length, float thickness, Material cloth, Material end, Material band, bool leg)
        {
            var joint = new GameObject(leg ? "Leg" : "Arm").transform;
            joint.SetParent(parent, false);
            joint.localPosition = pivot;
            Part(PrimitiveType.Capsule, joint, new Vector3(0f, -length * 0.5f, 0f), new Vector3(thickness, length * 0.5f, thickness), cloth);
            Part(PrimitiveType.Cylinder, joint, new Vector3(0f, -length * (leg ? 0.68f : 0.7f), 0f),
                new Vector3(thickness * 1.06f, 0.012f, thickness * 1.06f), band);
            if (leg) Part(PrimitiveType.Cube, joint, new Vector3(0f, -length + 0.02f, 0.04f), new Vector3(0.14f, 0.12f, 0.27f), end); // boot
            else Part(PrimitiveType.Sphere, joint, new Vector3(0f, -length, 0f), Vector3.one * 0.11f, end);                       // glove
            return joint;
        }

        static void Part(PrimitiveType type, Transform parent, Vector3 position, Vector3 scale, Material material)
        {
            var part = GameObject.CreatePrimitive(type);
            DestroyImmediate(part.GetComponent<Collider>());
            part.layer = IgnoreRaycastLayer;
            part.transform.SetParent(parent, false);
            part.transform.localPosition = position;
            part.transform.localScale = scale;
            var renderer = part.GetComponent<MeshRenderer>();
            renderer.sharedMaterial = material;
            renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.On;
        }

        static Material Mat(Color color, float smoothness, float metallic = 0f)
        {
            var shader = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
            var material = new Material(shader) { color = color };
            if (material.HasProperty("_BaseColor")) material.SetColor("_BaseColor", color);
            if (material.HasProperty("_Smoothness")) material.SetFloat("_Smoothness", smoothness);
            if (material.HasProperty("_Metallic")) material.SetFloat("_Metallic", metallic);
            return material;
        }

        public static void SetLayer(Transform root)
        {
            root.gameObject.layer = IgnoreRaycastLayer;
            foreach (Transform child in root) SetLayer(child);
        }
    }
}
