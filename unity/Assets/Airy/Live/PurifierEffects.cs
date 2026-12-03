using UnityEngine;
using UnityEngine.Rendering;

namespace Airy
{
    internal sealed class PurifierEffects : MonoBehaviour
    {
        private const int Segments = 36;
        private LineRenderer[] pulses;
        private LineRenderer airflow;
        private Material sensorMaterial;
        private Material airMaterial;
        private bool measuring;
        private bool purifying;

        internal void Initialize(Shader shader)
        {
            sensorMaterial = CreateMaterial(shader, new Color32(252, 204, 80, 255));
            airMaterial = CreateMaterial(shader, new Color32(65, 158, 255, 255));
            pulses = new[]
            {
                CreateLine("Sensor Pulse", sensorMaterial, true),
                CreateLine("Sensor Echo", sensorMaterial, true)
            };
            airflow = CreateLine("Blue Airflow", airMaterial, false);
            Show(false, false);
        }

        internal void Show(bool measuring, bool purifying)
        {
            this.measuring = measuring;
            this.purifying = purifying;
            foreach (var pulse in pulses)
                pulse.enabled = measuring;
            airflow.enabled = purifying;
            if (measuring || purifying)
                Draw();
        }

        private void LateUpdate()
        {
            if (measuring || purifying)
                Draw();
        }

        private void Draw()
        {
            float time = Time.unscaledTime;
            if (measuring)
            {
                for (int index = 0; index < pulses.Length; index++)
                {
                    float phase = Mathf.Repeat(time * 1.3f + index * 0.5f, 1f);
                    float radius = Mathf.Lerp(0.3f, 0.9f, phase);
                    pulses[index].widthMultiplier = Mathf.Lerp(0.047f, 0.009f, phase);
                    for (int point = 0; point < Segments; point++)
                    {
                        float angle = point * (2f * Mathf.PI / Segments);
                        pulses[index].SetPosition(point, new Vector3(
                            Mathf.Cos(angle) * radius, 0.055f, Mathf.Sin(angle) * radius));
                    }
                }
            }

            if (purifying)
            {
                for (int point = 0; point <= Segments; point++)
                {
                    float fraction = (float)point / Segments;
                    float angle = fraction * 4f * Mathf.PI - time * 4.5f;
                    float radius = Mathf.Lerp(0.33f, 0.53f, fraction);
                    airflow.SetPosition(point, new Vector3(
                        Mathf.Cos(angle) * radius, 0.28f + fraction * 0.92f, Mathf.Sin(angle) * radius));
                }
            }
        }

        private static Material CreateMaterial(Shader shader, Color color)
        {
            var material = new Material(shader) { color = color };
            material.EnableKeyword("_EMISSION");
            material.SetColor("_EmissionColor", color * 0.65f);
            return material;
        }

        private LineRenderer CreateLine(string name, Material material, bool loop)
        {
            var line = new GameObject(name).AddComponent<LineRenderer>();
            line.transform.SetParent(transform, false);
            line.useWorldSpace = false;
            line.loop = loop;
            line.positionCount = loop ? Segments : Segments + 1;
            line.widthMultiplier = 0.041f;
            line.numCapVertices = 2;
            line.shadowCastingMode = ShadowCastingMode.Off;
            line.receiveShadows = false;
            line.sharedMaterial = material;
            return line;
        }

        private void OnDestroy()
        {
            Destroy(sensorMaterial);
            Destroy(airMaterial);
        }
    }
}
