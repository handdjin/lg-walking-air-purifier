using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.Rendering;

namespace Airy
{
    public sealed class HouseDemo : MonoBehaviour
    {
        [SerializeField] private TextAsset houseMap;
        [SerializeField] private Shader surfaceShader;

        private readonly Dictionary<Color32, Material> materials = new Dictionary<Color32, Material>();
        private readonly List<RoomAirQuality> roomAirQuality = new List<RoomAirQuality>();
        private Camera overview;
        private Camera purifierView;
        private Transform purifierTransform;
        private Vector3 overviewPosition;
        private Vector3 followOffset;
        private bool followPurifier;
        private float projectedHalfWidth;
        private float projectedHalfHeight;

        private static readonly Color32 Ivory = new Color32(237, 231, 220, 255);
        private static readonly Color32 Oak = new Color32(198, 158, 117, 255);
        private static readonly Color32 Sage = new Color32(106, 143, 130, 255);
        private static readonly Color32 Slate = new Color32(47, 62, 65, 255);
        private static readonly Color32 Linen = new Color32(246, 242, 229, 255);
        private static readonly Color32 White = new Color32(250, 251, 250, 255);

        private void Start()
        {
            HouseGrid map = JsonUtility.FromJson<HouseGrid>(houseMap.text);
            SetUpView(map);
            BuildHouse(map);
            PurifierMotion purifier = BuildPurifier(map);
            purifierTransform = purifier.transform;
            SetUpPurifierView(purifierTransform);
            gameObject.AddComponent<LiveConnection>().Initialize(map, purifier, surfaceShader, roomAirQuality);
        }

        private void SetUpView(HouseGrid map)
        {
            Vector3 center = HouseGrid.ToWorld(Vector2Int.zero) +
                HouseGrid.ToWorld(new Vector2Int(map.Width - 1, map.Height - 1)) * 0.5f;
            overview = new GameObject("Overview Camera").AddComponent<Camera>();
            overview.transform.SetParent(transform, false);
            overview.transform.localPosition = center + new Vector3(-8f, 19f, -13f);
            overview.transform.LookAt(transform.TransformPoint(center + Vector3.up * 0.2f));
            overviewPosition = overview.transform.localPosition;
            followOffset = overviewPosition - center;
            overview.orthographic = true;
            overview.farClipPlane = 80f;
            overview.clearFlags = CameraClearFlags.SolidColor;
            overview.backgroundColor = new Color32(39, 52, 57, 255);
            overview.gameObject.tag = "MainCamera";

            // Fit the slab and wall height after projecting their corners into the camera plane.
            foreach (float x in new[] { -0.7f, map.Width - 0.3f })
            foreach (float y in new[] { -0.3f, 1.3f })
            foreach (float z in new[] { 0.7f, -map.Height + 0.3f })
            {
                Vector3 point = overview.transform.InverseTransformPoint(
                    transform.TransformPoint(new Vector3(x, y, z)));
                projectedHalfWidth = Mathf.Max(projectedHalfWidth, Mathf.Abs(point.x));
                projectedHalfHeight = Mathf.Max(projectedHalfHeight, Mathf.Abs(point.y));
            }
            UpdateThirdPersonCamera();

            Light key = new GameObject("Directional Light").AddComponent<Light>();
            key.transform.SetParent(transform, false);
            key.transform.localRotation = Quaternion.Euler(50f, -35f, 0f);
            key.type = LightType.Directional;
            key.intensity = 1.2f;
            key.shadows = LightShadows.Soft;
        }

        private void LateUpdate()
        {
            if (!purifierTransform.gameObject.activeSelf)
            {
                followPurifier = false;
                purifierView.enabled = false;
                overview.enabled = true;
                UpdateThirdPersonCamera();
                return;
            }

            if (LivePanel.IsEditingText)
                return;

            Keyboard keyboard = Keyboard.current;
            if (keyboard != null && keyboard.cKey.wasPressedThisFrame)
            {
                followPurifier = purifierView.enabled || !followPurifier;
                overview.enabled = true;
                purifierView.enabled = false;
            }
            else if (keyboard != null && keyboard.vKey.wasPressedThisFrame)
            {
                bool firstPerson = overview.enabled;
                overview.enabled = !firstPerson;
                purifierView.enabled = firstPerson;
            }

            UpdateThirdPersonCamera();
        }

        private void UpdateThirdPersonCamera()
        {
            if (followPurifier)
            {
                overview.transform.localPosition = purifierTransform.localPosition + followOffset;
                overview.orthographicSize = 2.8f;
                return;
            }

            overview.transform.localPosition = overviewPosition;
            overview.orthographicSize = Mathf.Max(projectedHalfHeight,
                projectedHalfWidth / Mathf.Max(0.01f, overview.aspect)) * 1.07f;
        }

        private void SetUpPurifierView(Transform purifier)
        {
            purifierView = new GameObject("Purifier Camera").AddComponent<Camera>();
            purifierView.transform.SetParent(purifier, false);
            purifierView.transform.localPosition = new Vector3(0f, 1.06f, 0.14f);
            purifierView.transform.localRotation = Quaternion.Euler(9f, 0f, 0f);
            purifierView.fieldOfView = 72f;
            purifierView.nearClipPlane = 0.04f;
            purifierView.farClipPlane = overview.farClipPlane;
            purifierView.clearFlags = overview.clearFlags;
            purifierView.backgroundColor = overview.backgroundColor;
            purifierView.enabled = false;
            purifierView.gameObject.tag = "MainCamera";
        }

        private void BuildHouse(HouseGrid map)
        {
            Vector3 corner = HouseGrid.ToWorld(new Vector2Int(map.Width - 1, map.Height - 1));
            Box("Foundation", corner * 0.5f + Vector3.down * 0.16f,
                new Vector3(map.Width + 0.18f, 0.24f, map.Height + 0.18f), Slate, transform);
            foreach (HouseRoom room in map.rooms)
            {
                Transform roomRoot = new GameObject(room.name).transform;
                roomRoot.SetParent(transform, false);
                int[] b = room.bounds;
                Vector3 first = HouseGrid.ToWorld(new Vector2Int(b[0], b[1]));
                Vector3 last = HouseGrid.ToWorld(new Vector2Int(b[2], b[3]));
                Color32 floor = room.id == "kitchen" ? Ivory : Oak;
                Renderer floorRenderer = Box("Floor", (first + last) * 0.5f + Vector3.down * 0.04f,
                    new Vector3(b[2] - b[0] + 1, 0.08f, b[3] - b[1] + 1), floor, roomRoot);
                var labelCell = new Vector2Int(b[0] + 2, b[3]);
                if (room.id == "living_room")
                    labelCell += Vector2Int.down;
                TextMesh label = Label(room.name, HouseGrid.ToWorld(labelCell) + Vector3.up * 0.3f, 0.105f, roomRoot);
                roomAirQuality.Add(new RoomAirQuality(room, floorRenderer, label));
            }

            Vector2Int lastDoor = default;
            bool hasDoor = false;
            for (int y = 0; y < map.Height; y++)
            {
                for (int x = 0; x < map.Width; x++)
                {
                    var cell = new Vector2Int(x, y);
                    Vector3 point = HouseGrid.ToWorld(cell);
                    switch (map.grid[y][x])
                    {
                        case '#':
                            int begin = x;
                            while (x + 1 < map.Width && map.grid[y][x + 1] == '#')
                                x++;
                            float width = x - begin + 1;
                            float height = y == map.Height - 1 || begin == 0 && width == 1 ? 0.46f : 0.82f;
                            Box("Wall", point + new Vector3((width - 1f) * 0.5f, height * 0.5f, 0f),
                                new Vector3(width, height, 1f), Ivory, transform);
                            break;
                        case 'D':
                            Box("Hallway threshold", point + Vector3.down * 0.04f,
                                new Vector3(1f, 0.08f, 1f), Sage, transform);
                            lastDoor = cell;
                            hasDoor = true;
                            break;
                        case 'X':
                            FurnishObstacle(map, cell, point);
                            break;
                    }
                }
            }

            if (hasDoor)
                Label("Hallway", HouseGrid.ToWorld(lastDoor) + Vector3.up * 0.12f, 0.074f, transform);
        }

        private void FurnishObstacle(HouseGrid map, Vector2Int cell, Vector3 point)
        {
            string roomId = null;
            foreach (HouseRoom room in map.rooms)
            {
                if (room.Contains(cell))
                {
                    roomId = room.id;
                    break;
                }
            }

            // Each furniture piece stays within its original occupied tile.
            switch (roomId)
            {
                case "living_room":
                    if (map.grid[cell.y][cell.x - 1] == 'X' || map.grid[cell.y][cell.x + 1] == 'X')
                    {
                        Box("Sofa seat", point + Vector3.up * 0.23f, new Vector3(1f, 0.46f, 0.8f), Sage, transform);
                        Box("Sofa back", point + new Vector3(0f, 0.56f, 0.32f),
                            new Vector3(1f, 0.32f, 0.15f), Sage, transform);
                        Box("Cushion", point + new Vector3(0.1f, 0.5f, 0.21f),
                            new Vector3(0.31f, 0.22f, 0.15f), Linen, transform);
                    }
                    else
                    {
                        Box("Coffee table base", point + Vector3.up * 0.18f,
                            new Vector3(0.52f, 0.36f, 0.49f), Slate, transform);
                        Box("Coffee table top", point + Vector3.up * 0.4f,
                            new Vector3(0.87f, 0.08f, 0.84f), Oak, transform);
                    }
                    break;
                case "kitchen":
                    Box("Kitchen cabinet", point + Vector3.up * 0.41f,
                        new Vector3(1f, 0.82f, 0.84f), Sage, transform);
                    Box("Stone countertop", point + Vector3.up * 0.86f,
                        new Vector3(1f, 0.08f, 0.93f), Linen, transform);
                    Box("Cooktop", point + Vector3.up * 0.91f,
                        new Vector3(0.45f, 0.02f, 0.43f), Slate, transform);
                    break;
                case "bedroom":
                    Box("Bed frame", point + Vector3.up * 0.16f,
                        new Vector3(1f, 0.32f, 0.93f), Oak, transform);
                    Box("Mattress", point + Vector3.up * 0.37f,
                        new Vector3(1f, 0.2f, 0.88f), Linen, transform);
                    Box("Duvet", point + new Vector3(0f, 0.49f, -0.13f),
                        new Vector3(1f, 0.07f, 0.58f), Sage, transform);
                    Box("Pillow", point + new Vector3(0f, 0.51f, 0.28f),
                        new Vector3(0.57f, 0.1f, 0.26f), White, transform);
                    break;
                default:
                    Box("Obstacle", point + Vector3.up * 0.35f,
                        new Vector3(0.9f, 0.7f, 0.9f), Slate, transform);
                    break;
            }
        }

        private PurifierMotion BuildPurifier(HouseGrid map)
        {
            Transform purifier = new GameObject("LG Airy Purifier").transform;
            purifier.SetParent(transform, false);
            Cylinder("Base", 0.065f, 0.13f, 0.49f, Slate, purifier);
            Cylinder("White housing", 0.48f, 0.79f, 0.58f, White, purifier);
            Cylinder("Top rim", 0.89f, 0.08f, 0.57f, White, purifier);
            Cylinder("Air outlet", 0.939f, 0.024f, 0.44f, Slate, purifier);
            Cylinder("Status light", 0.956f, 0.018f, 0.11f,
                new Color32(110, 226, 209, 255), purifier);
            PurifierMotion motion = purifier.gameObject.AddComponent<PurifierMotion>();
            motion.PlaceAt(HouseGrid.Cell(map.start));
            purifier.localRotation = Quaternion.Euler(0f, 90f, 0f);
            return motion;
        }

        private TextMesh Label(string title, Vector3 position, float size, Transform parent)
        {
            var label = new GameObject(title + " label").AddComponent<TextMesh>();
            label.transform.SetParent(parent, false);
            label.transform.localPosition = position;
            label.transform.rotation = overview.transform.rotation;
            label.anchor = TextAnchor.MiddleCenter;
            label.alignment = TextAlignment.Center;
            label.fontSize = 64;
            label.characterSize = size;
            label.color = Slate;
            label.text = title;
            return label;
        }

        private Renderer Box(string title, Vector3 position, Vector3 size, Color32 color, Transform parent) =>
            Primitive(PrimitiveType.Cube, title, position, size, color, parent);

        private void Cylinder(string title, float y, float height, float diameter, Color32 color, Transform parent) =>
            Primitive(PrimitiveType.Cylinder, title, Vector3.up * y,
                new Vector3(diameter, height * 0.5f, diameter), color, parent);

        private Renderer Primitive(PrimitiveType type, string title, Vector3 position,
            Vector3 size, Color32 color, Transform parent)
        {
            GameObject item = GameObject.CreatePrimitive(type);
            item.name = title;
            item.transform.SetParent(parent, false);
            item.transform.localPosition = position;
            item.transform.localScale = size;
            // Movement uses occupancy checks. Visual geometry needs no physics colliders.
            Destroy(item.GetComponent<Collider>());
            if (!materials.TryGetValue(color, out Material material))
            {
                material = new Material(surfaceShader);
                material.color = color;
                materials.Add(color, material);
            }

            var renderer = item.GetComponent<Renderer>();
            renderer.sharedMaterial = material;
            return renderer;
        }

        private void OnDestroy()
        {
            foreach (Material material in materials.Values)
                Destroy(material);
        }
    }
}
