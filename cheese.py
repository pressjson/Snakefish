#!/usr/bin/env python3

import typing


Point = typing.Tuple[int, int]
MoveMap = {
    "up": (0, 1),
    "down": (0, -1),
    "left": (-1, 0),
    "right": (1, 0),
}


def info() -> typing.Dict:
    return {
        "apiversion": "1",
        "author": "pressjson",
        "color": "#F4D35E",
        "head": "sand-worm",
        "tail": "round-bum",
    }


def start(game_state: typing.Dict):
    print(f"GAME START: corner target is {choose_corner(game_state)}")


def end(game_state: typing.Dict):
    print("GAME OVER")


def move(game_state: typing.Dict) -> typing.Dict:
    head = as_point(game_state["you"]["body"][0])
    corner = choose_corner(game_state)
    loop = build_corner_loop(game_state, corner)
    loop_set = set(loop)

    safe_moves = legal_moves(game_state)
    if not safe_moves:
        return {"move": "down"}

    food_move = choose_food_move(game_state, safe_moves, loop_set)
    if food_move is not None:
        print(f"MOVE {game_state['turn']}: {food_move} for safe food")
        return {"move": food_move}

    if head in loop_set:
        next_point = next_loop_point(loop, head)
        preferred = direction_to(head, next_point)
        if preferred in safe_moves:
            print(f"MOVE {game_state['turn']}: {preferred} on {corner} loop")
            return {"move": preferred}

    target = closest_loop_point(head, loop)
    next_move = best_approach_move(head, safe_moves, target, loop_set)
    print(f"MOVE {game_state['turn']}: {next_move} toward {corner} loop")
    return {"move": next_move}


def as_point(segment: typing.Dict[str, int]) -> Point:
    return (segment["x"], segment["y"])


def choose_corner(game_state: typing.Dict) -> str:
    board = game_state["board"]
    width = board["width"]
    height = board["height"]
    head = as_point(game_state["you"]["body"][0])
    corners = {
        "top-left": (1, height - 2),
        "top-right": (width - 2, height - 2),
        "bottom-left": (1, 1),
        "bottom-right": (width - 2, 1),
    }
    return min(corners, key=lambda name: manhattan(head, corners[name]))


def build_corner_loop(game_state: typing.Dict, corner: str) -> typing.List[Point]:
    width = game_state["board"]["width"]
    height = game_state["board"]["height"]
    length = len(game_state["you"]["body"])
    max_loop_width = max(2, width - 2)
    max_loop_height = max(2, height - 2)
    loop_width, loop_height = find_loop_dimensions(max_loop_width, max_loop_height, length)

    if corner == "top-left":
        left = 1
        right = left + loop_width - 1
        top = height - 2
        bottom = top - loop_height + 1
        return rectangle_cycle(left, right, bottom, top, start="top-left")

    if corner == "top-right":
        right = width - 2
        left = right - loop_width + 1
        top = height - 2
        bottom = top - loop_height + 1
        return rectangle_cycle(left, right, bottom, top, start="top-right")

    if corner == "bottom-left":
        left = 1
        right = left + loop_width - 1
        bottom = 1
        top = bottom + loop_height - 1
        return rectangle_cycle(left, right, bottom, top, start="bottom-left")

    right = width - 2
    left = right - loop_width + 1
    bottom = 1
    top = bottom + loop_height - 1
    return rectangle_cycle(left, right, bottom, top, start="bottom-right")


def find_loop_dimensions(max_width: int, max_height: int, length: int) -> typing.Tuple[int, int]:
    best = None
    for width in range(2, max_width + 1):
        for height in range(2, max_height + 1):
            perimeter = 2 * (width + height) - 4
            if perimeter < length:
                continue
            score = (perimeter, width * height, abs(width - height))
            if best is None or score < best[0]:
                best = (score, (width, height))

    if best is not None:
        return best[1]

    return (max_width, max_height)


def rectangle_cycle(left: int, right: int, bottom: int, top: int, start: str) -> typing.List[Point]:
    if start == "top-left":
        path = [(x, top) for x in range(left, right + 1)]
        path += [(right, y) for y in range(top - 1, bottom - 1, -1)]
        path += [(x, bottom) for x in range(right - 1, left - 1, -1)]
        path += [(left, y) for y in range(bottom + 1, top)]
        return path

    if start == "top-right":
        path = [(right, y) for y in range(top, bottom - 1, -1)]
        path += [(x, bottom) for x in range(right - 1, left - 1, -1)]
        path += [(left, y) for y in range(bottom + 1, top + 1)]
        path += [(x, top) for x in range(left + 1, right)]
        return path

    if start == "bottom-left":
        path = [(x, bottom) for x in range(left, right + 1)]
        path += [(right, y) for y in range(bottom + 1, top + 1)]
        path += [(x, top) for x in range(right - 1, left - 1, -1)]
        path += [(left, y) for y in range(top - 1, bottom, -1)]
        return path

    path = [(right, bottom)]
    path += [(right, y) for y in range(bottom + 1, top + 1)]
    path += [(x, top) for x in range(right - 1, left - 1, -1)]
    path += [(left, y) for y in range(top - 1, bottom - 1, -1)]
    path += [(x, bottom) for x in range(left + 1, right)]
    return path


def legal_moves(game_state: typing.Dict) -> typing.List[str]:
    board = game_state["board"]
    you = game_state["you"]
    width = board["width"]
    height = board["height"]
    head = as_point(you["body"][0])
    body = [as_point(segment) for segment in you["body"]]
    tail = body[-1]

    occupied = set()
    for snake in board["snakes"]:
        segments = [as_point(segment) for segment in snake["body"]]
        occupied.update(segments)

    occupied.discard(tail)

    danger = set()
    my_length = len(body)
    for snake in board["snakes"]:
        if snake["id"] == you["id"]:
            continue
        enemy_head = as_point(snake["body"][0])
        if len(snake["body"]) >= my_length:
            for dx, dy in MoveMap.values():
                x = enemy_head[0] + dx
                y = enemy_head[1] + dy
                if 0 <= x < width and 0 <= y < height:
                    danger.add((x, y))

    moves = []
    for name, (dx, dy) in MoveMap.items():
        nxt = (head[0] + dx, head[1] + dy)
        if nxt[0] < 0 or nxt[0] >= width or nxt[1] < 0 or nxt[1] >= height:
            continue
        if nxt in occupied:
            continue
        if nxt in danger:
            continue
        moves.append(name)
    return moves


def choose_food_move(
    game_state: typing.Dict,
    safe_moves: typing.List[str],
    loop_set: typing.Set[Point],
) -> typing.Optional[str]:
    board = game_state["board"]
    you = game_state["you"]
    head = as_point(you["body"][0])
    health = you["health"]
    food_points = [as_point(food) for food in board["food"]]
    if not food_points:
        return None

    threatened = enemy_threat_squares(game_state, include_shorter=False)
    opponents = [snake for snake in board["snakes"] if snake["id"] != you["id"]]

    candidates = []
    for food in food_points:
        my_distance = manhattan(head, food)
        if food in threatened:
            continue

        if any(manhattan(as_point(snake["body"][0]), food) <= my_distance for snake in opponents):
            continue

        if health > 50 and food not in loop_set and my_distance > 3:
            continue

        candidates.append(food)

    if not candidates:
        return None

    target = min(candidates, key=lambda food: (manhattan(head, food), 0 if food in loop_set else 1))

    def score(move_name: str) -> typing.Tuple[int, int, int]:
        dx, dy = MoveMap[move_name]
        nxt = (head[0] + dx, head[1] + dy)
        return (
            manhattan(nxt, target),
            0 if nxt in loop_set else 1,
            0 if nxt == target else 1,
        )

    best_move = min(safe_moves, key=score)
    dx, dy = MoveMap[best_move]
    next_point = (head[0] + dx, head[1] + dy)
    if manhattan(next_point, target) >= manhattan(head, target):
        return None
    return best_move


def enemy_threat_squares(game_state: typing.Dict, include_shorter: bool) -> typing.Set[Point]:
    board = game_state["board"]
    you = game_state["you"]
    width = board["width"]
    height = board["height"]
    my_length = len(you["body"])

    danger = set()
    for snake in board["snakes"]:
        if snake["id"] == you["id"]:
            continue
        if not include_shorter and len(snake["body"]) < my_length:
            continue

        enemy_head = as_point(snake["body"][0])
        for dx, dy in MoveMap.values():
            x = enemy_head[0] + dx
            y = enemy_head[1] + dy
            if 0 <= x < width and 0 <= y < height:
                danger.add((x, y))

    return danger


def next_loop_point(loop: typing.List[Point], head: Point) -> Point:
    index = loop.index(head)
    return loop[(index + 1) % len(loop)]


def closest_loop_point(head: Point, loop: typing.List[Point]) -> Point:
    return min(loop, key=lambda point: manhattan(head, point))


def best_approach_move(
    head: Point,
    safe_moves: typing.List[str],
    target: Point,
    loop_set: typing.Set[Point],
) -> str:
    def score(move_name: str) -> typing.Tuple[int, int]:
        dx, dy = MoveMap[move_name]
        nxt = (head[0] + dx, head[1] + dy)
        on_loop_bonus = 0 if nxt in loop_set else 1
        return (
            on_loop_bonus,
            manhattan(nxt, target),
        )

    return min(safe_moves, key=score)


def direction_to(start: Point, end: Point) -> str:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    for name, delta in MoveMap.items():
        if delta == (dx, dy):
            return name
    raise ValueError(f"No move from {start} to {end}")


def manhattan(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


if __name__ == "__main__":
    from server import run_server

    run_server({"info": info, "start": start, "move": move, "end": end})
