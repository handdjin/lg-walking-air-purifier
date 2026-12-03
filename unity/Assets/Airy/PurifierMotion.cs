using System.Collections.Generic;
using UnityEngine;

namespace Airy
{
    public sealed class PurifierMotion : MonoBehaviour
    {
        private readonly Queue<Vector2Int> steps = new Queue<Vector2Int>();
        private float metersPerSecond;

        public void PlaceAt(Vector2Int cell)
        {
            steps.Clear();
            transform.localPosition = HouseGrid.ToWorld(cell);
        }

        // The supplied cells are a sequence already confirmed and validated by LiveTracking.
        internal void AnimateConfirmedSteps(Vector2Int origin, IReadOnlyList<Vector2Int> route, float duration)
        {
            PlaceAt(origin);
            foreach (Vector2Int cell in route)
                steps.Enqueue(cell);
            metersPerSecond = route.Count * HouseGrid.CellSize / duration;
        }

        private void Update()
        {
            float remaining = metersPerSecond * Time.unscaledDeltaTime;
            while (steps.Count > 0 && remaining > 0f)
            {
                Vector3 target = HouseGrid.ToWorld(steps.Peek());
                Vector3 direction = target - transform.localPosition;
                float distance = direction.magnitude;
                if (distance > 0f)
                {
                    Quaternion facing = Quaternion.LookRotation(direction);
                    transform.localRotation = Quaternion.RotateTowards(
                        transform.localRotation, facing, 540f * Time.unscaledDeltaTime);
                }

                transform.localPosition = Vector3.MoveTowards(transform.localPosition, target, remaining);
                if (distance > remaining)
                    return;

                remaining -= distance;
                steps.Dequeue();
            }
        }
    }
}
