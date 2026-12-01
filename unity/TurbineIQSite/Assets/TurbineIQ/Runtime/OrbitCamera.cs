using System;
using UnityEngine;

namespace TurbineIQ
{
    /// <summary>
    /// Orbit camera for the worksite: eased orbit with momentum, zoom toward the cursor, pan, timed fly-to,
    /// and an idle tour. Left-drag orbits, right- or middle-drag pans, scroll zooms, WASD/QE move.
    /// </summary>
    [RequireComponent(typeof(Camera))]
    public sealed class OrbitCamera : MonoBehaviour
    {
        public Vector3 pivot = new Vector3(0f, 4f, 0f);
        [Range(-180, 180)] public float yaw = -35f;
        [Range(2, 88)] public float pitch = 24f;
        public float distance = 120f;

        [Header("Limits")]
        public float minDistance = 7f;
        public float maxDistance = 650f;
        public float minPitch = 3f;
        public float maxPitch = 86f;
        public float pivotRadius = 400f;
        public float minEyeHeight = 1.6f;

        [Header("Feel")]
        public float orbitSpeed = 0.22f;
        public float damping = 11f;
        public float momentumDecay = 4.5f;
        public float flyDuration = 1.25f;

        [Header("Tour")]
        public float idleBeforeTour = 45f;
        public float tourYawSpeed = 3.5f;

        /// <summary>A click (not a drag) on the view: screen position and whether it was a double click.</summary>
        public event Action<Vector2, bool> Clicked;
        /// <summary>Return true when the pointer is over the HUD so the camera ignores it.</summary>
        public Func<Vector2, bool> PointerBlocked;
        /// <summary>Return true while the keyboard belongs to the HUD (typing in a text field).</summary>
        public Func<bool> KeysBlocked;

        public bool Touring { get; private set; }
        public bool IsDragging => dragButton >= 0 && dragMoved;

        Vector3 goalPivot;
        float goalYaw, goalPitch, goalDistance;
        Vector2 momentum;
        int dragButton = -1;
        bool dragMoved;
        Vector2 pressPosition, lastPointer;
        float pressTime, lastClickTime = -1f, idle;

        // Timed fly-to
        bool flying;
        float flyT;
        Vector3 fromPivot, toPivot;
        float fromYaw, toYaw, fromPitch, toPitch, fromDistance, toDistance;

        Camera cam;

        void Awake()
        {
            cam = GetComponent<Camera>();
            goalPivot = pivot;
            goalYaw = yaw;
            goalPitch = pitch;
            goalDistance = distance;
        }

        public void SnapTo(Vector3 newPivot, float newYaw, float newPitch, float newDistance)
        {
            flying = false;
            pivot = goalPivot = newPivot;
            yaw = goalYaw = newYaw;
            pitch = goalPitch = newPitch;
            distance = goalDistance = newDistance;
            Apply();
        }

        /// <summary>Distance at which a sphere of this radius fills the view comfortably.</summary>
        public float FitDistance(float radius, float margin = 1.35f)
        {
            float vertical = cam.fieldOfView * 0.5f * Mathf.Deg2Rad;
            float horizontal = Mathf.Atan(Mathf.Tan(vertical) * cam.aspect);
            return Mathf.Clamp(radius * margin / Mathf.Sin(Mathf.Min(vertical, horizontal)), minDistance, maxDistance);
        }

        public void Frame(Bounds bounds, float? newPitch = null, float margin = 1.35f) =>
            FlyTo(bounds.center, goalYaw, newPitch ?? Mathf.Clamp(goalPitch, 16f, 40f), FitDistance(bounds.extents.magnitude, margin));

        public void FlyTo(Vector3 target, float targetYaw, float targetPitch, float targetDistance)
        {
            fromPivot = pivot; fromYaw = yaw; fromPitch = pitch; fromDistance = distance;
            toPivot = target;
            toYaw = fromYaw + Mathf.DeltaAngle(fromYaw, targetYaw);
            toPitch = Mathf.Clamp(targetPitch, minPitch, maxPitch);
            toDistance = Mathf.Clamp(targetDistance, minDistance, maxDistance);
            flyT = 0f;
            flying = true;
            momentum = Vector2.zero;
        }

        public void SetTour(bool on)
        {
            Touring = on;
            idle = on ? idleBeforeTour : 0f;
        }

        void CancelAutomation()
        {
            if (flying)
            {
                flying = false;
                goalPivot = pivot; goalYaw = yaw; goalPitch = pitch; goalDistance = distance;
            }
            Touring = false;
            idle = 0f;
        }

        static float EaseInOutCubic(float t) => t < 0.5f ? 4f * t * t * t : 1f - Mathf.Pow(-2f * t + 2f, 3f) / 2f;

        void LateUpdate()
        {
            float dt = Mathf.Min(Time.unscaledDeltaTime, 0.05f);
            HandleInput(dt);

            if (flying)
            {
                flyT += dt / flyDuration;
                float e = EaseInOutCubic(Mathf.Clamp01(flyT));
                pivot = Vector3.LerpUnclamped(fromPivot, toPivot, e);
                yaw = Mathf.LerpUnclamped(fromYaw, toYaw, e);
                pitch = Mathf.LerpUnclamped(fromPitch, toPitch, e);
                // Zoom in log space so long and short flights feel the same, with a gentle lift mid-flight.
                float lift = Mathf.Sin(e * Mathf.PI) * 0.18f * Vector3.Distance(fromPivot, toPivot) / Mathf.Max(1f, fromDistance);
                distance = Mathf.Exp(Mathf.Lerp(Mathf.Log(fromDistance), Mathf.Log(toDistance), e)) * (1f + lift);
                goalPivot = pivot; goalYaw = yaw; goalPitch = pitch; goalDistance = distance;
                if (flyT >= 1f) flying = false;
            }
            else
            {
                if (Touring) goalYaw += tourYawSpeed * dt;
                if (dragButton < 0 && momentum.sqrMagnitude > 1e-4f)
                {
                    goalYaw += momentum.x * dt;
                    goalPitch = Mathf.Clamp(goalPitch - momentum.y * dt, minPitch, maxPitch);
                    momentum *= Mathf.Exp(-momentumDecay * dt);
                }
                float k = 1f - Mathf.Exp(-damping * dt);
                pivot = Vector3.Lerp(pivot, goalPivot, k);
                yaw = Mathf.Lerp(yaw, goalYaw, k);
                pitch = Mathf.Lerp(pitch, goalPitch, k);
                distance = Mathf.Exp(Mathf.Lerp(Mathf.Log(distance), Mathf.Log(goalDistance), k));
            }
            Apply();
        }

        void Apply()
        {
            var rotation = Quaternion.Euler(pitch, yaw, 0f);
            var eye = pivot - rotation * Vector3.forward * distance;
            if (eye.y < minEyeHeight) eye.y = minEyeHeight;
            transform.SetPositionAndRotation(eye, Quaternion.LookRotation(pivot - eye, Vector3.up));
        }

        void HandleInput(float dt)
        {
            var pointer = PointerInput.Position;
            bool overHud = PointerBlocked != null && PointerBlocked(pointer);
            bool active = false;

            for (int button = 0; button < 3; button++)
            {
                if (dragButton < 0 && PointerInput.Pressed(button) && !overHud)
                {
                    dragButton = button;
                    dragMoved = false;
                    pressPosition = lastPointer = pointer;
                    pressTime = Time.unscaledTime;
                    momentum = Vector2.zero;
                }
            }

            if (dragButton >= 0)
            {
                var delta = pointer - lastPointer;
                lastPointer = pointer;
                if (!dragMoved && (pointer - pressPosition).sqrMagnitude > 36f) { dragMoved = true; CancelAutomation(); }
                if (dragMoved)
                {
                    active = true;
                    bool pan = dragButton != 0 || PointerInput.Shift;
                    if (pan) Pan(delta);
                    else
                    {
                        goalYaw += delta.x * orbitSpeed;
                        goalPitch = Mathf.Clamp(goalPitch - delta.y * orbitSpeed, minPitch, maxPitch);
                        var velocity = new Vector2(delta.x, delta.y) * orbitSpeed / Mathf.Max(dt, 1e-3f);
                        momentum = Vector2.Lerp(momentum, velocity, 0.5f);
                    }
                }
                if (PointerInput.Released(dragButton) || !PointerInput.Held(dragButton))
                {
                    if (!dragMoved && dragButton == 0 && Time.unscaledTime - pressTime < 0.4f)
                    {
                        bool isDouble = Time.unscaledTime - lastClickTime < 0.32f;
                        lastClickTime = isDouble ? -1f : Time.unscaledTime;
                        Clicked?.Invoke(pointer, isDouble);
                    }
                    if (dragButton != 0 || Time.unscaledTime - lastPointerMoveTime > 0.08f) momentum = Vector2.zero;
                    dragButton = -1;
                    dragMoved = false;
                }
                if ((pointer - lastPointerMovePos).sqrMagnitude > 0.5f) { lastPointerMoveTime = Time.unscaledTime; lastPointerMovePos = pointer; }
            }

            float scroll = overHud ? 0f : PointerInput.Scroll;
            if (Mathf.Abs(scroll) > 0.01f)
            {
                CancelAutomation();
                active = true;
                ZoomTowards(pointer, Mathf.Pow(0.86f, scroll));
            }

            var move = Vector2.zero;
            bool keys = KeysBlocked == null || !KeysBlocked();
            if (keys && (PointerInput.KeyHeld(KeyCode.W) || PointerInput.KeyHeld(KeyCode.UpArrow))) move.y += 1f;
            if (keys && (PointerInput.KeyHeld(KeyCode.S) || PointerInput.KeyHeld(KeyCode.DownArrow))) move.y -= 1f;
            if (keys && (PointerInput.KeyHeld(KeyCode.D) || PointerInput.KeyHeld(KeyCode.RightArrow))) move.x += 1f;
            if (keys && (PointerInput.KeyHeld(KeyCode.A) || PointerInput.KeyHeld(KeyCode.LeftArrow))) move.x -= 1f;
            float turn = keys ? (PointerInput.KeyHeld(KeyCode.E) ? 1f : 0f) - (PointerInput.KeyHeld(KeyCode.Q) ? 1f : 0f) : 0f;
            if (move != Vector2.zero || turn != 0f)
            {
                CancelAutomation();
                active = true;
                var flatYaw = Quaternion.Euler(0f, goalYaw, 0f);
                goalPivot += (flatYaw * new Vector3(move.x, 0f, move.y)).normalized * (goalDistance * 0.9f * dt);
                goalYaw += turn * 70f * dt;
                ClampPivot();
            }

            if (active) idle = 0f;
            else if (!Touring && !flying)
            {
                idle += dt;
                if (idle > idleBeforeTour) Touring = true;
            }
        }

        float lastPointerMoveTime;
        Vector2 lastPointerMovePos;

        void Pan(Vector2 delta)
        {
            // Move the pivot so the ground point under the cursor stays under the cursor (approximately).
            float worldPerPixel = 2f * goalDistance * Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad) / Mathf.Max(1, Screen.height);
            var right = Quaternion.Euler(0f, goalYaw, 0f) * Vector3.right;
            var forward = Quaternion.Euler(0f, goalYaw, 0f) * Vector3.forward;
            float forwardScale = 1f / Mathf.Max(0.35f, Mathf.Sin(goalPitch * Mathf.Deg2Rad));
            goalPivot -= (right * delta.x + forward * delta.y * forwardScale) * worldPerPixel;
            ClampPivot();
        }

        void ZoomTowards(Vector2 screen, float factor)
        {
            float newDistance = Mathf.Clamp(goalDistance * factor, minDistance, maxDistance);
            float applied = newDistance / goalDistance;
            // Slide the pivot toward the point under the cursor on the pivot's horizontal plane.
            var ray = cam.ScreenPointToRay(screen);
            var plane = new Plane(Vector3.up, new Vector3(0f, goalPivot.y, 0f));
            if (plane.Raycast(ray, out float enter) && enter < maxDistance * 2f)
            {
                var point = ray.GetPoint(enter);
                goalPivot = Vector3.Lerp(point, goalPivot, applied);
                ClampPivot();
            }
            goalDistance = newDistance;
        }

        void ClampPivot()
        {
            var flat = new Vector2(goalPivot.x, goalPivot.z);
            if (flat.magnitude > pivotRadius) flat = flat.normalized * pivotRadius;
            goalPivot = new Vector3(flat.x, Mathf.Clamp(goalPivot.y, 0f, 40f), flat.y);
        }
    }
}
