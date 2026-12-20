"""Synthetic search map and bounded advisory choices for the dashboard."""
from collections import deque

CASES = {
    "search_route": "Search demo · Route to an observation point",
    "search_blocked": "Search demo · Passage blocked",
}
MAP = (
    "#############",
    "#.....#.....#",
    "#.....#.#...#",
    "#.....#.#...#",
    "#.......#.#.#",
    "#.....#.....#",
    "#.....#.....#",
    "#############",
)
START, PERSON = (2, 2), (10, 3)
VIEWPOINTS = {"near_view": (10, 5), "wide_view": (10, 1)}

CHECKS = {
    "near_view": "Review the shorter simulated route to the south observation point.",
    "wide_view": "Review the simulated route to the clear north viewpoint.",
    "hold": "Hold position and ask the operator to review the map or camera evidence.",
    "inspect_box": "Ask the operator to verify the highlighted person candidate.",
    "rescan": "Capture a new, well-lit frame with the full search area visible.",
}
PROMPT = (
    "You advise a robot operator searching for a person. Return JSON only. "
    "On the simulated map choose wide_view when it has a clear view and near_view has an occluded view. "
    "Choose hold when there is no route. In camera mode treat boxes as unverified person candidates. "
    "Recommend inspect_box when there is a candidate; otherwise rescan or hold. "
    "A missed detection does not establish absence. No movement is authorized."
)


def shortest_path(grid, start, goal, occupied):
    width, height = len(grid[0]), len(grid)
    queue = deque([start])
    parent = {start: None}
    while queue:
        cell = queue.popleft()
        if cell == goal:
            route = []
            while cell is not None:
                route.append(cell)
                cell = parent[cell]
            return route[::-1]
        x, y = cell
        for nx, ny in ((x + 1, y), (x, y + 1), (x - 1, y), (x, y - 1)):
            nxt = nx, ny
            if (0 <= nx < width and 0 <= ny < height and grid[ny][nx] != "#"
                    and nxt not in occupied and nxt not in parent):
                parent[nxt] = cell
                queue.append(nxt)
    return []


def simulate(case):
    grid = list(MAP)
    if case == "search_blocked":
        grid[4] = grid[4][:6] + "#" + grid[4][7:]
    routes = {}
    for name, goal in VIEWPOINTS.items():
        path = shortest_path(grid, START, goal, {PERSON})
        if path:
            low, high = sorted((goal[1], PERSON[1]))
            clear_view = all(grid[y][goal[0]] != "#" for y in range(low + 1, high))
            routes[name] = {"path": path, "steps": len(path) - 1, "view": "clear" if clear_view else "occluded"}
    return {"source": "synthetic search map", "grid": grid, "start": START, "person": PERSON,
            "viewpoints": VIEWPOINTS, "routes": routes}


def advisory(mission):
    if "grid" in mission:
        routes = mission["routes"]
        status = "viewpoints_reachable" if routes else "route_blocked"
        actions = [name for name in ("wide_view", "near_view") if name in routes] + ["hold"]
        facts = {"source": mission["source"], "routes": {
            name: {"steps": r["steps"], "view": r["view"]} for name, r in routes.items()}}
    else:
        count = len(mission["boxes"])
        status = ("person_candidate" if count else "no_person_candidate") if mission["status"] == "ok" else "camera_uncertain"
        actions = (["inspect_box", "rescan"] if count else ["rescan"]) + ["hold"]
        facts = {"source": mission["source"], "detector_status": mission["status"], "candidate_count": count,
                 "positions": [b["position"] for b in mission["boxes"]]}
    return status, actions, {**facts, "allowed_checks": actions}
