using System;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem.UI;
using UnityEngine.UI;

namespace Airy
{
    internal sealed class LivePanel : IDisposable
    {
        private static readonly Color32 Background = new Color32(30, 42, 46, 244);
        private static readonly Color32 Foreground = new Color32(249, 251, 249, 255);
        private static readonly Color32 Field = new Color32(55, 70, 75, 255);
        private static readonly Color32 Accent = new Color32(46, 114, 105, 255);

        private readonly GameObject canvasObject;
        private readonly GameObject ownedEventSystem;
        private readonly Font font;
        private readonly RectTransform panel;
        private readonly Text heading;
        private readonly Text message;
        private readonly Text details;
        private readonly InputField email;
        private readonly InputField password;
        private readonly Text passwordHint;
        private readonly Button submit;
        private readonly Text submitLabel;
        private readonly Button signOut;
        private readonly Button cancelChallenge;

        internal LivePanel(Transform parent, Action<string, string> login, Action logout)
        {
            if (EventSystem.current == null)
            {
                ownedEventSystem = new GameObject("Airy Event System", typeof(EventSystem));
                ownedEventSystem.transform.SetParent(parent, false);
                ownedEventSystem.AddComponent<InputSystemUIInputModule>();
            }

            canvasObject = new GameObject("Airy Connection", typeof(RectTransform), typeof(Canvas),
                typeof(CanvasScaler), typeof(GraphicRaycaster));
            canvasObject.transform.SetParent(parent, false);
            var canvas = canvasObject.GetComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = canvasObject.GetComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1100, 700);
            scaler.matchWidthOrHeight = 0f;

            font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            panel = Place("Connection Panel", canvas.transform, 12, 12, 336, 226);
            panel.gameObject.AddComponent<Image>().color = Background;
            heading = Label("LG Airy", panel, 16, 10, 304, 28, 20);
            heading.fontStyle = FontStyle.Bold;
            email = CreateInput("Email", 48, InputField.ContentType.EmailAddress, out _);
            password = CreateInput("Password", 90, InputField.ContentType.Password, out passwordHint);
            submit = CreateButton("Sign In", 16, 132, 148, out submitLabel);
            cancelChallenge = CreateButton("Cancel", 174, 132, 76, out _);
            message = Label("", panel, 16, 170, 304, 46, 15);
            details = Label("", panel, 16, 69, 304, 152, 15);
            details.alignment = TextAnchor.UpperLeft;
            signOut = CreateButton("Sign Out", 236, 10, 84, out _);
            submit.onClick.AddListener(() =>
            {
                string secret = password.text;
                password.SetTextWithoutNotify("");
                login(email.text, secret);
            });
            signOut.onClick.AddListener(() => logout());
            cancelChallenge.onClick.AddListener(() => logout());
            ShowLogin(false, "Sign in with your existing LG Airy account.");
        }

        internal static bool IsEditingText =>
            EventSystem.current?.currentSelectedGameObject?.GetComponent<InputField>()?.isFocused == true;

        internal void ShowLogin(bool newPassword, string text)
        {
            panel.sizeDelta = new Vector2(336, 226);
            details.gameObject.SetActive(false);
            Move(message.rectTransform, 16, 170);
            message.alignment = TextAnchor.MiddleLeft;
            email.gameObject.SetActive(!newPassword);
            email.interactable = true;
            password.gameObject.SetActive(true);
            password.interactable = true;
            password.SetTextWithoutNotify("");
            passwordHint.text = newPassword ? "New Password" : "Password";
            submit.gameObject.SetActive(true);
            submit.interactable = true;
            submitLabel.text = newPassword ? "Set Password" : "Sign In";
            signOut.gameObject.SetActive(false);
            cancelChallenge.gameObject.SetActive(newPassword);
            cancelChallenge.interactable = true;
            ShowMessage(text);
        }

        internal void SetBusy()
        {
            email.interactable = false;
            password.interactable = false;
            submit.interactable = false;
            cancelChallenge.interactable = false;
            ShowMessage("Signing in...");
        }

        internal void ShowConnection(string text)
        {
            panel.sizeDelta = new Vector2(336, 96);
            details.gameObject.SetActive(false);
            Move(message.rectTransform, 16, 43);
            message.alignment = TextAnchor.MiddleLeft;
            email.gameObject.SetActive(false);
            password.gameObject.SetActive(false);
            submit.gameObject.SetActive(false);
            cancelChallenge.gameObject.SetActive(false);
            signOut.gameObject.SetActive(true);
            ShowMessage(text);
        }

        internal void ShowStatus(LiveProtocol.Status snapshot, string destination, IReadOnlyList<RoomAirQuality> rooms)
        {
            if (!details.gameObject.activeSelf)
            {
                ShowConnection("Connected");
                panel.sizeDelta = new Vector2(336, 226);
                details.gameObject.SetActive(true);
            }

            ShowMessage($"Connected  |  {snapshot.room_name ?? "Hallway"}");
            message.alignment = TextAnchor.UpperLeft;
            string state = snapshot.finished ? "Finished"
                : !snapshot.is_running ? "Paused"
                : snapshot.is_measuring && snapshot.is_purifying ? "Measuring + Purifying"
                : snapshot.is_measuring ? "Measuring"
                : snapshot.is_purifying ? "Purifying"
                : snapshot.status == "moving" ? "Moving" : "Idle";
            string mode = FormatMode(snapshot.active_mode ?? snapshot.mode);
            if (snapshot.mode != null && snapshot.active_mode != null && snapshot.mode != snapshot.active_mode)
                mode += $" ({FormatMode(snapshot.mode)} pending)";

            var info = new StringBuilder()
                .AppendLine($"Mode: {mode}")
                .AppendLine($"Destination: {destination}")
                .AppendLine($"Status: {state}")
                .AppendLine()
                .Append("Last measured PM2.5");
            foreach (RoomAirQuality room in rooms)
                info.AppendLine().Append(room.Summary);

            string text = info.ToString();
            if (details.text != text)
                details.text = text;
        }

        private static string FormatMode(string mode) => mode switch
        {
            "auto" => "Auto",
            "manual" => "Manual",
            _ => "Unknown"
        };

        internal void ShowMessage(string text)
        {
            if (message.text != text)
                message.text = text;
        }

        private InputField CreateInput(string placeholder, int y, InputField.ContentType type, out Text hint)
        {
            RectTransform rect = Place(placeholder, panel, 16, y, 304, 34);
            rect.gameObject.AddComponent<Image>().color = Field;
            Text text = Label("", rect, 8, 0, 288, 34, 16);
            hint = Label(placeholder, rect, 8, 0, 288, 34, 16);
            hint.color = new Color32(189, 206, 204, 255);
            var input = rect.gameObject.AddComponent<InputField>();
            input.targetGraphic = rect.GetComponent<Image>();
            input.textComponent = text;
            input.placeholder = hint;
            input.contentType = type;
            input.characterLimit = 256;
            return input;
        }

        private Button CreateButton(string title, int x, int y, int width, out Text label)
        {
            RectTransform rect = Place(title, panel, x, y, width, 30);
            var image = rect.gameObject.AddComponent<Image>();
            image.color = Accent;
            var button = rect.gameObject.AddComponent<Button>();
            button.targetGraphic = image;
            label = Label(title, rect, 0, 0, width, 30, 15);
            label.alignment = TextAnchor.MiddleCenter;
            return button;
        }

        private Text Label(string value, Transform parent, int x, int y, int width, int height, int fontSize)
        {
            var text = Place("Text", parent, x, y, width, height).gameObject.AddComponent<Text>();
            text.font = font;
            text.fontSize = fontSize;
            text.color = Foreground;
            text.alignment = TextAnchor.MiddleLeft;
            text.raycastTarget = false;
            text.text = value;
            return text;
        }

        private static RectTransform Place(string title, Transform parent, int x, int y, int width, int height)
        {
            var rect = new GameObject(title, typeof(RectTransform)).GetComponent<RectTransform>();
            rect.SetParent(parent, false);
            rect.anchorMin = rect.anchorMax = rect.pivot = new Vector2(0, 1);
            rect.sizeDelta = new Vector2(width, height);
            Move(rect, x, y);
            return rect;
        }

        private static void Move(RectTransform rect, int x, int y) => rect.anchoredPosition = new Vector2(x, -y);

        public void Dispose()
        {
            UnityEngine.Object.Destroy(canvasObject);
            if (ownedEventSystem != null)
                UnityEngine.Object.Destroy(ownedEventSystem);
        }
    }
}
