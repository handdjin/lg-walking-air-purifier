using System;
using System.Collections.Generic;
using UnityEngine;

namespace Airy
{
    internal sealed class LiveTracking : IDisposable
    {
        private readonly HouseGrid map;
        private readonly PurifierMotion motion;
        private readonly LineRenderer line;
        private readonly Material material;
        private readonly IReadOnlyList<RoomAirQuality> rooms;
        private readonly PurifierEffects effects;
        private LiveProtocol.Status previous;
        private Vector2Int confirmedCell;
        private Vector2Int[] previousRoute;

        internal LiveTracking(HouseGrid map, PurifierMotion motion, Shader lineShader, IReadOnlyList<RoomAirQuality> rooms)
        {
            this.map = map;
            this.motion = motion;
            this.rooms = rooms;
            effects = motion.gameObject.AddComponent<PurifierEffects>();
            effects.Initialize(lineShader);
            line = new GameObject("Server Route").AddComponent<LineRenderer>();
            line.transform.SetParent(motion.transform.parent, false);
            line.useWorldSpace = false;
            line.widthMultiplier = 0.065f;
            line.numCornerVertices = 3;
            line.numCapVertices = 3;
            line.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            line.receiveShadows = false;
            material = new Material(lineShader) { color = new Color32(30, 171, 175, 255) };
            line.sharedMaterial = material;
            line.positionCount = 0;
            motion.gameObject.SetActive(false);
        }

        internal bool MatchesMap(string json)
        {
            HouseGrid remote;
            try { remote = JsonUtility.FromJson<HouseGrid>(json); }
            catch (ArgumentException) { return false; }

            if (remote?.grid == null || remote.grid.Length != map.Height ||
                remote.rooms == null || remote.rooms.Length != map.rooms.Length ||
                !Same(remote.start, map.start))
                return false;

            for (int row = 0; row < map.Height; row++)
                if (remote.grid[row] != map.grid[row])
                    return false;

            foreach (var room in map.rooms)
            {
                var match = Array.Find(remote.rooms, candidate => candidate?.id == room.id);
                if (match == null || !Same(match.bounds, room.bounds) || !Same(match.target, room.target))
                    return false;
            }

            return true;
        }

        private static bool Same(int[] first, int[] second) =>
            first != null && second != null && first.AsSpan().SequenceEqual(second);

        internal bool Apply(LiveProtocol.Status snapshot)
        {
            if (snapshot?.position?.Length != 2 || snapshot.remaining_path == null || snapshot.tick_seconds < 1 ||
                snapshot.remaining_path.Length > map.Width * map.Height)
                return false;

            var origin = HouseGrid.Cell(snapshot.position);
            if (!map.IsWalkable(origin))
                return false;

            var route = new Vector2Int[snapshot.remaining_path.Length];
            Vector2Int last = origin;
            for (int index = 0; index < route.Length; index++)
            {
                int[] point = snapshot.remaining_path[index];
                if (point?.Length != 2)
                    return false;

                Vector2Int cell = HouseGrid.Cell(point);
                Vector2Int delta = cell - last;
                if (!map.IsWalkable(cell) || Mathf.Abs(delta.x) + Mathf.Abs(delta.y) != 1)
                    return false;

                route[index] = last = cell;
            }

            if (CanContinue(snapshot))
            {
                if (origin != confirmedCell)
                {
                    // Replay only the prefix the server has confirmed since the last poll.
                    int reached = Array.IndexOf(previousRoute, origin);
                    if (reached >= 0 && reached < (snapshot.simulation_time_seconds -
                        previous.simulation_time_seconds) / snapshot.tick_seconds)
                    {
                        IReadOnlyList<Vector2Int> advanced = new ArraySegment<Vector2Int>(previousRoute, 0, reached + 1);
                        motion.AnimateConfirmedSteps(confirmedCell, advanced, 0.8f);
                    }
                    else if ((origin - confirmedCell).sqrMagnitude == 1 &&
                        snapshot.simulation_time_seconds > previous.simulation_time_seconds)
                    {
                        motion.AnimateConfirmedSteps(confirmedCell, new[] { origin }, 0.8f);
                    }
                    else
                    {
                        motion.PlaceAt(origin);
                    }
                }
            }
            else
            {
                motion.PlaceAt(origin);
            }

            motion.gameObject.SetActive(true);
            line.positionCount = route.Length == 0 ? 0 : route.Length + 1;
            if (route.Length != 0)
            {
                Vector3 lift = Vector3.up * 0.04f;
                line.SetPosition(0, HouseGrid.ToWorld(origin) + lift);
                for (int index = 0; index < route.Length; index++)
                    line.SetPosition(index + 1, HouseGrid.ToWorld(route[index]) + lift);
            }

            foreach (RoomAirQuality room in rooms)
                room.Apply(snapshot.observations);
            effects.Show(snapshot.is_running && snapshot.is_measuring, snapshot.is_running && snapshot.is_purifying);

            confirmedCell = origin;
            previous = snapshot;
            previousRoute = route;
            return true;
        }

        private bool CanContinue(LiveProtocol.Status snapshot) =>
            previous != null && snapshot.simulation_day == previous.simulation_day &&
            snapshot.tick_seconds == previous.tick_seconds &&
            snapshot.simulation_time_seconds >= previous.simulation_time_seconds;

        internal string DestinationName(string destination)
        {
            if (string.IsNullOrEmpty(destination))
                return "None";

            return Array.Find(map.rooms, room => room.id == destination)?.name ?? "Unknown";
        }

        internal void Disconnect(bool hidePurifier)
        {
            previous = null;
            previousRoute = null;
            line.positionCount = 0;
            effects.Show(false, false);
            if (hidePurifier)
            {
                foreach (RoomAirQuality room in rooms)
                    room.Apply(null);
                motion.gameObject.SetActive(false);
            }
        }

        public void Dispose()
        {
            UnityEngine.Object.Destroy(line.gameObject);
            UnityEngine.Object.Destroy(material);
        }
    }
}
