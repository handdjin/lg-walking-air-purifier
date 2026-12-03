using System;
using UnityEngine;

namespace Airy
{
    [Serializable]
    public sealed class HouseRoom
    {
        public string id;
        public string name;
        public int[] bounds;
        public int[] target;

        public bool Contains(Vector2Int cell) =>
            cell.x >= bounds[0] && cell.x <= bounds[2] &&
            cell.y >= bounds[1] && cell.y <= bounds[3];
    }

    [Serializable]
    public sealed class HouseGrid
    {
        public const float CellSize = 1f;

        public string[] grid;
        public HouseRoom[] rooms;
        public int[] start;

        public int Width => grid[0].Length;
        public int Height => grid.Length;

        public static Vector2Int Cell(int[] xy) => new Vector2Int(xy[0], xy[1]);

        // The simulator's row increases southward, along Unity's negative Z axis.
        public static Vector3 ToWorld(Vector2Int cell) =>
            new Vector3(cell.x * CellSize, 0f, -cell.y * CellSize);

        public bool IsWalkable(Vector2Int cell) =>
            cell.x >= 0 && cell.x < Width && cell.y >= 0 && cell.y < Height &&
            (grid[cell.y][cell.x] == '.' || grid[cell.y][cell.x] == 'D');

    }
}
