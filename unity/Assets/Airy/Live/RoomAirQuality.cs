using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace Airy
{
    internal sealed class RoomAirQuality
    {
        private static readonly int BaseColor = Shader.PropertyToID("_BaseColor");
        private readonly HouseRoom room;
        private readonly Renderer floor;
        private readonly TextMesh label;
        private readonly Color originalColor;
        private readonly MaterialPropertyBlock properties = new MaterialPropertyBlock();
        private double? lastReading;

        internal string Summary { get; private set; }

        internal RoomAirQuality(HouseRoom room, Renderer floor, TextMesh label)
        {
            this.room = room;
            this.floor = floor;
            this.label = label;
            originalColor = floor.sharedMaterial.color;
            Apply(null);
        }

        internal void Apply(Dictionary<string, LiveProtocol.Observation> observations)
        {
            double? pm25 = null;
            if (observations != null && observations.TryGetValue(room.id, out var observation) &&
                observation?.pm25 is double value && value >= 0 && !double.IsInfinity(value))
                pm25 = value;

            if (Summary != null && lastReading == pm25)
                return;

            lastReading = pm25;
            string reading = pm25.HasValue
                ? pm25.Value.ToString("F1", CultureInfo.InvariantCulture) + " µg/m³"
                : "Unknown";
            string grade = "";
            Color tint = originalColor;
            if (pm25 is double measured)
            {
                // Use the AirKorea band ceilings as display thresholds for decimal readings.
                (grade, tint) = measured switch
                {
                    <= 15 => ("Good", new Color32(128, 209, 177, 255)),
                    <= 35 => ("Moderate", new Color32(240, 215, 129, 255)),
                    <= 75 => ("Unhealthy", new Color32(236, 151, 100, 255)),
                    _ => ("Very Unhealthy", new Color32(224, 127, 128, 255))
                };
            }

            properties.SetColor(BaseColor, Color.Lerp(originalColor, tint, 0.65f));
            floor.SetPropertyBlock(properties);
            label.text = room.name + "\n" + reading;
            Summary = room.name + "  ·  " + reading + (grade.Length == 0 ? "" : "  ·  " + grade);
        }
    }
}
