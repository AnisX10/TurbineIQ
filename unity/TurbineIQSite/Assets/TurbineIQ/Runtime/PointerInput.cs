using UnityEngine;
#if TURBINEIQ_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif

namespace TurbineIQ
{
    /// <summary>Mouse and keyboard through whichever input backend the project has enabled.</summary>
    public static class PointerInput
    {
#if TURBINEIQ_INPUT_SYSTEM && ENABLE_INPUT_SYSTEM
        public static Vector2 Position => Mouse.current != null ? Mouse.current.position.ReadValue() : Vector2.zero;
        /// <summary>Scroll in "notches" (positive = away from the user).</summary>
        public static float Scroll => Mouse.current != null ? Mouse.current.scroll.ReadValue().y / 120f : 0f;
        public static bool Held(int button) => Button(button)?.isPressed ?? false;
        public static bool Pressed(int button) => Button(button)?.wasPressedThisFrame ?? false;
        public static bool Released(int button) => Button(button)?.wasReleasedThisFrame ?? false;
        public static bool KeyDown(KeyCode key) => Keyboard.current != null && Map(key) is Key k && Keyboard.current[k].wasPressedThisFrame;
        public static bool KeyHeld(KeyCode key) => Keyboard.current != null && Map(key) is Key k && Keyboard.current[k].isPressed;
        public static bool Shift => Keyboard.current != null && Keyboard.current.shiftKey.isPressed;

        static UnityEngine.InputSystem.Controls.ButtonControl Button(int button)
        {
            var mouse = Mouse.current;
            if (mouse == null) return null;
            return button == 0 ? mouse.leftButton : button == 1 ? mouse.rightButton : mouse.middleButton;
        }

        static Key? Map(KeyCode key)
        {
            switch (key)
            {
                case KeyCode.W: return Key.W;
                case KeyCode.A: return Key.A;
                case KeyCode.S: return Key.S;
                case KeyCode.D: return Key.D;
                case KeyCode.Q: return Key.Q;
                case KeyCode.E: return Key.E;
                case KeyCode.F: return Key.F;
                case KeyCode.T: return Key.T;
                case KeyCode.H: return Key.H;
                case KeyCode.V: return Key.V;
                case KeyCode.X: return Key.X;
                case KeyCode.G: return Key.G;
                case KeyCode.Escape: return Key.Escape;
                case KeyCode.Tab: return Key.Tab;
                case KeyCode.LeftArrow: return Key.LeftArrow;
                case KeyCode.RightArrow: return Key.RightArrow;
                case KeyCode.UpArrow: return Key.UpArrow;
                case KeyCode.DownArrow: return Key.DownArrow;
                default: return null;
            }
        }
#else
        public static Vector2 Position => Input.mousePosition;
        public static float Scroll => Input.mouseScrollDelta.y;
        public static bool Held(int button) => Input.GetMouseButton(button);
        public static bool Pressed(int button) => Input.GetMouseButtonDown(button);
        public static bool Released(int button) => Input.GetMouseButtonUp(button);
        public static bool KeyDown(KeyCode key) => Input.GetKeyDown(key);
        public static bool KeyHeld(KeyCode key) => Input.GetKey(key);
        public static bool Shift => Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift);
#endif
    }
}
