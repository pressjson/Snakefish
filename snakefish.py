#!/usr/bin/env python3

import itertools
import json
import os
import time
import typing
from collections import deque
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer


Point = typing.Tuple[int, int]
Move = str
MOVES: typing.Dict[Move, Point] = {
    "up": (0, 1),
    "down": (0, -1),
    "left": (-1, 0),
    "right": (1, 0),
}
INF = 10**9
OPPONENT_MOVE_LIMIT = int(os.environ.get("SNAKEFISH_OPPONENT_MOVE_LIMIT", "2"))
MAX_DEPTH = int(os.environ.get("SNAKEFISH_MAX_DEPTH", "22"))
LOCAL_RADIUS = int(os.environ.get("SNAKEFISH_LOCAL_RADIUS", "4"))
SEARCH_TIME_LIMIT = float(os.environ.get("SNAKEFISH_TIME_LIMIT", "0.35"))
SEARCH_SAFETY_MARGIN = float(os.environ.get("SNAKEFISH_TIME_SAFETY_MARGIN", "0.15"))
ADAPTIVE_RESERVE_MIN = float(os.environ.get("SNAKEFISH_ADAPTIVE_RESERVE_MIN", "0.0"))
ADAPTIVE_RESERVE_MAX = float(os.environ.get("SNAKEFISH_ADAPTIVE_RESERVE_MAX", "0.2"))
ADAPTIVE_HEADROOM_TARGET = float(os.environ.get("SNAKEFISH_HEADROOM_TARGET", "0.03"))
ADAPTIVE_RESERVE_STEP_UP = float(os.environ.get("SNAKEFISH_RESERVE_STEP_UP", "0.01"))
ADAPTIVE_RESERVE_STEP_DOWN = float(os.environ.get("SNAKEFISH_RESERVE_STEP_DOWN", "0.002"))

_adaptive_reserve = ADAPTIVE_RESERVE_MIN
_last_sent_move: typing.Dict[str, typing.Any] = {}


class SearchTimeout(Exception):
    pass


@dataclass(frozen=True)
class SnakeState:
    id: str
    name: str
    health: int
    body: typing.Tuple[Point, ...]
    alive: bool = True

    @property
    def head(self) -> Point:
        return self.body[0]

    @property
    def length(self) -> int:
        return len(self.body)


@dataclass(frozen=True)
class SearchState:
    width: int
    height: int
    food: typing.FrozenSet[Point]
    hazards: typing.FrozenSet[Point]
    snakes: typing.Tuple[SnakeState, ...]
    you_id: str
    wrapped: bool
    hazard_damage: int
    turn: int

    def you(self) -> SnakeState:
        return next(snake for snake in self.snakes if snake.id == self.you_id)

    def alive_snakes(self) -> typing.List[SnakeState]:
        return [snake for snake in self.snakes if snake.alive]

    def opponents(self) -> typing.List[SnakeState]:
        return [snake for snake in self.alive_snakes() if snake.id != self.you_id]


def info() -> typing.Dict[str, str]:
    return {
        "apiversion": "1",
        "author": "pressjson",
        "color": "#3D5A80",
        "head": "shades",
        "tail": "bolt",
    }


def start(game_state: typing.Dict) -> None:
    reset_last_sent_move(game_state["game"]["id"])
    usable_budget, raw_budget, reserve = resolve_time_budget(game_state)
    print(
        f"GAME START budget={usable_budget:.3f}s raw={raw_budget:.3f}s reserve={reserve:.3f}s"
    )


def end(game_state: typing.Dict) -> None:
    reset_last_sent_move(game_state["game"]["id"])
    print("GAME OVER")


def move(game_state: typing.Dict) -> typing.Dict[str, typing.Any]:
    turn_start = time.perf_counter()
    state = parse_state(game_state)
    log_move_registration(state, game_state)
    time_budget, raw_budget, reserve = resolve_time_budget(game_state)
    deadline = time.perf_counter() + time_budget
    choice, score, diagnostics = choose_best_move(state, deadline)
    elapsed = time.perf_counter() - turn_start
    remaining = max(0.0, raw_budget - elapsed)
    update_adaptive_reserve(remaining)
    print(f"LEGAL {game_state['turn']}: {diagnostics['legal_moves']}")
    print(f"SAFE {game_state['turn']}: {diagnostics['safe_moves']}")
    print(f"SCORES {game_state['turn']}: {diagnostics['scores']}")
    searched_depth = diagnostics.get("searched_depth", 0)
    print(
        f"MOVE {game_state['turn']}: {choice} score={score:.1f} depth={searched_depth} "
        f"budget={time_budget:.3f}s raw={raw_budget:.3f}s reserve={reserve:.3f}s "
        f"elapsed={elapsed:.3f}s remaining={remaining:.3f}s"
    )
    remember_last_move(game_state, state, choice)
    return {
        "move": choice,
        "shout": f"depth {searched_depth} score {int(score)} budget {time_budget:.3f}s",
    }


def parse_state(game_state: typing.Dict) -> SearchState:
    board = game_state["board"]
    ruleset = game_state["game"].get("ruleset", {})
    settings = ruleset.get("settings", {})
    snakes = []

    for snake in board["snakes"]:
        body = tuple(as_point(segment) for segment in snake["body"])
        snakes.append(
            SnakeState(
                id=snake["id"],
                name=snake.get("name", snake["id"]),
                health=snake["health"],
                body=body,
                alive=True,
            )
        )

    return SearchState(
        width=board["width"],
        height=board["height"],
        food=frozenset(as_point(food) for food in board["food"]),
        hazards=frozenset(as_point(hazard) for hazard in board.get("hazards", [])),
        snakes=tuple(snakes),
        you_id=game_state["you"]["id"],
        wrapped=ruleset.get("name") == "wrapped",
        hazard_damage=settings.get("hazardDamagePerTurn", 0),
        turn=game_state["turn"],
    )


def as_point(node: typing.Dict[str, int]) -> Point:
    return (node["x"], node["y"])


def reset_last_sent_move(game_id: str) -> None:
    global _last_sent_move
    if _last_sent_move.get("game_id") == game_id:
        _last_sent_move = {}


def log_move_registration(state: SearchState, game_state: typing.Dict) -> None:
    if not _last_sent_move:
        return

    game_id = game_state["game"]["id"]
    if _last_sent_move.get("game_id") != game_id:
        return

    current_turn = game_state["turn"]
    last_turn = _last_sent_move.get("turn")
    if last_turn is None:
        return

    if current_turn <= last_turn:
        print(
            f"TURN ORDER {current_turn}: received after stored turn {last_turn}; "
            f"last move {_last_sent_move.get('move')} may be stale"
        )
        return

    if current_turn != last_turn + 1:
        print(
            f"TURN GAP {current_turn}: expected {last_turn + 1}; cannot verify "
            f"last move {_last_sent_move.get('move')}"
        )
        return

    expected_head = expected_next_head(
        _last_sent_move["head"],
        _last_sent_move["move"],
        _last_sent_move["width"],
        _last_sent_move["height"],
        _last_sent_move["wrapped"],
    )
    actual_head = state.you().head
    if actual_head == expected_head:
        print(f"REGISTERED {current_turn}: last move {_last_sent_move['move']} -> {actual_head}")
    else:
        print(
            f"NOT REGISTERED {current_turn}: sent {_last_sent_move['move']} from "
            f"{_last_sent_move['head']} expected {expected_head} but got {actual_head}"
        )


def remember_last_move(game_state: typing.Dict, state: SearchState, move_name: Move) -> None:
    global _last_sent_move
    _last_sent_move = {
        "game_id": game_state["game"]["id"],
        "turn": game_state["turn"],
        "move": move_name,
        "head": state.you().head,
        "width": state.width,
        "height": state.height,
        "wrapped": state.wrapped,
    }


def expected_next_head(head: Point, move_name: Move, width: int, height: int, wrapped: bool) -> typing.Optional[Point]:
    dx, dy = MOVES[move_name]
    x = head[0] + dx
    y = head[1] + dy
    if wrapped:
        return (x % width, y % height)
    if 0 <= x < width and 0 <= y < height:
        return (x, y)
    return None


def resolve_time_budget(game_state: typing.Dict) -> typing.Tuple[float, float, float]:
    timeout_ms = game_state.get("game", {}).get("timeout")
    if timeout_ms is not None:
        raw_budget = float(timeout_ms) / 1000.0
    else:
        raw_budget = SEARCH_TIME_LIMIT

    reserve = SEARCH_SAFETY_MARGIN + _adaptive_reserve
    usable_budget = max(0.01, raw_budget - reserve)
    return (usable_budget, raw_budget, reserve)


def update_adaptive_reserve(remaining: float) -> None:
    global _adaptive_reserve
    if remaining < ADAPTIVE_HEADROOM_TARGET:
        _adaptive_reserve = min(ADAPTIVE_RESERVE_MAX, _adaptive_reserve + ADAPTIVE_RESERVE_STEP_UP)
        return
    if remaining > ADAPTIVE_HEADROOM_TARGET * 2:
        _adaptive_reserve = max(ADAPTIVE_RESERVE_MIN, _adaptive_reserve - ADAPTIVE_RESERVE_STEP_DOWN)


def choose_best_move(state: SearchState, deadline: float) -> typing.Tuple[Move, float, typing.Dict[str, typing.Any]]:
    you = state.you()
    raw_legal = legal_moves(state, you)
    legal = ordered_moves(state, you, raw_legal, target_food=True)
    if not legal:
        diagnostics = {"legal_moves": [], "safe_moves": [], "scores": {}, "searched_depth": 0}
        return ("down", -INF, diagnostics)

    best_move = legal[0]
    move_scores: typing.Dict[str, float] = {
        move_name: static_move_score(state, you, move_name, target_food=True) for move_name in legal
    }
    best_score = move_scores[best_move]
    search_order = list(legal)
    searched_depth = 0

    current_depth = 1
    try:
        while current_depth <= MAX_DEPTH:
            ensure_time(deadline)
            alpha = -INF
            beta = INF
            current_scores: typing.Dict[str, float] = {}
            current_best_move = search_order[0]
            current_best_score = -INF

            for candidate in search_order:
                ensure_time(deadline)
                score = min_value(state, current_depth, alpha, beta, candidate, deadline)
                current_scores[candidate] = score
                if score > current_best_score:
                    current_best_move = candidate
                    current_best_score = score
                alpha = max(alpha, current_best_score)

            move_scores.update(current_scores)
            best_move = current_best_move
            best_score = current_best_score
            searched_depth = current_depth
            search_order = sorted(
                search_order,
                key=lambda move_name: (move_scores[move_name], local_move_features(state, you, move_name)),
                reverse=True,
            )
            current_depth += 1
    except SearchTimeout:
        pass

    safe = safe_moves(state, you, legal)
    diagnostics = {
        "legal_moves": raw_legal,
        "safe_moves": [move_name for move_name in search_order if move_name in safe],
        "scores": {move_name: round(move_scores[move_name], 1) for move_name in legal},
        "searched_depth": searched_depth,
    }
    return (best_move, best_score, diagnostics)


def max_value(state: SearchState, depth: int, alpha: float, beta: float, deadline: float) -> float:
    ensure_time(deadline)
    if depth <= 0 or is_terminal(state):
        return evaluate(state)

    you = state.you()
    legal = ordered_moves(state, you, legal_moves(state, you), target_food=True)
    if not legal:
        return -INF

    value = -INF
    for candidate in legal:
        ensure_time(deadline)
        value = max(value, min_value(state, depth, alpha, beta, candidate, deadline))
        if value >= beta:
            return value
        alpha = max(alpha, value)
    return value


def min_value(state: SearchState, depth: int, alpha: float, beta: float, our_move: Move, deadline: float) -> float:
    ensure_time(deadline)
    opponents = relevant_opponents(state)
    if not opponents:
        next_state = apply_turn(state, {state.you_id: our_move})
        return max_value(next_state, depth - 1, alpha, beta, deadline)

    candidate_sets: typing.List[typing.List[Move]] = []
    for opponent in opponents:
        moves = ordered_moves(state, opponent, legal_moves(state, opponent), target_food=False)
        if not moves:
            moves = ["up"]
        candidate_sets.append(moves[:OPPONENT_MOVE_LIMIT])

    value = INF
    for combo in itertools.product(*candidate_sets):
        ensure_time(deadline)
        move_map = {state.you_id: our_move}
        for opponent, enemy_move in zip(opponents, combo):
            move_map[opponent.id] = enemy_move

        next_state = apply_turn(state, move_map)
        value = min(value, max_value(next_state, depth - 1, alpha, beta, deadline))
        if value <= alpha:
            return value
        beta = min(beta, value)

    return value


def legal_moves(state: SearchState, snake: SnakeState) -> typing.List[Move]:
    choices = []
    occupied = occupied_cells(state)
    movable_tails = moving_tails(state)
    occupied -= movable_tails

    for move_name, delta in MOVES.items():
        nxt = move_point(state, snake.head, delta)
        if nxt is None:
            continue
        if nxt in occupied:
            continue
        if loses_head_to_head(state, snake, nxt):
            continue
        choices.append(move_name)
    return choices


def safe_moves(state: SearchState, snake: SnakeState, moves: typing.List[Move]) -> typing.Set[Move]:
    safe = set()
    min_space = max(4, snake.length)

    for move_name in moves:
        nxt = move_point(state, snake.head, MOVES[move_name])
        if nxt is None:
            continue
        if nxt in state.hazards:
            continue
        if open_neighbors(state, nxt) <= 1:
            continue
        if projected_space(state, snake, nxt, limit=min_space) < min_space:
            continue
        safe.add(move_name)

    return safe


def ensure_time(deadline: float) -> None:
    if time.perf_counter() >= deadline:
        raise SearchTimeout()


def static_move_score(state: SearchState, snake: SnakeState, move_name: Move, target_food: bool) -> float:
    features = local_move_features(state, snake, move_name)
    nxt = move_point(state, snake.head, MOVES[move_name])
    if nxt is None:
        return -INF
    food_bonus = 180 if nxt in state.food else 0
    food_term = features[2] if target_food else features[3]
    return (
        features[0] * 6
        + features[1] * 30
        + food_term * 5
        + features[3] * 4
        + features[4] * 10
        + features[5]
        + food_bonus
    )


def relevant_opponents(state: SearchState) -> typing.List[SnakeState]:
    you = state.you()
    nearby = []
    for opponent in state.opponents():
        distance = manhattan(you.head, opponent.head)
        if distance <= LOCAL_RADIUS:
            nearby.append(opponent)
            continue
        if any(manhattan(food, opponent.head) <= 2 for food in state.food if manhattan(food, you.head) <= LOCAL_RADIUS):
            nearby.append(opponent)
    return nearby


def local_move_features(state: SearchState, snake: SnakeState, move_name: Move) -> typing.Tuple[float, float, float, float, float, float]:
    nxt = move_point(state, snake.head, MOVES[move_name])
    if nxt is None:
        return (-INF, -INF, -INF, -INF, -INF, -INF)
    space = projected_space(state, snake, nxt, limit=24)
    exits = open_neighbors(state, nxt)
    food_distance = nearest_food_distance(nxt, list(state.food))
    threat_distance = nearest_enemy_distance(nxt, relevant_snakes_for_point(state, nxt))
    wall_bias = wall_distance(state, nxt)
    return (
        space,
        exits,
        0 if nxt in state.food else -food_distance,
        min(threat_distance, LOCAL_RADIUS + 2),
        wall_bias,
        center_bias(state, nxt),
    )


def relevant_snakes_for_point(state: SearchState, point: Point) -> typing.List[SnakeState]:
    return [snake for snake in state.opponents() if manhattan(point, snake.head) <= LOCAL_RADIUS]


def ordered_moves(
    state: SearchState,
    snake: SnakeState,
    moves: typing.List[Move],
    target_food: bool,
) -> typing.List[Move]:
    def key(move_name: Move) -> typing.Tuple[float, float, float, float, float, float, float, float, float]:
        nxt = move_point(state, snake.head, MOVES[move_name])
        if nxt is None:
            return (-INF, -INF, -INF, -INF, -INF, -INF, -INF, -INF, -INF)
        features = local_move_features(state, snake, move_name)
        food_distance = nearest_food_distance(nxt, list(state.food))
        return (
            1 if nxt in state.food else 0,
            features[0],
            features[1],
            -food_distance if target_food else min(features[3], LOCAL_RADIUS + 2),
            features[4],
            -1 if nxt in state.hazards else 0,
            features[5],
            features[2],
            features[3],
        )

    return sorted(moves, key=key, reverse=True)


def apply_turn(state: SearchState, move_map: typing.Dict[str, Move]) -> SearchState:
    next_heads: typing.Dict[str, typing.Optional[Point]] = {}

    for snake in state.snakes:
        if not snake.alive:
            next_heads[snake.id] = None
            continue
        chosen_move = move_map.get(snake.id)
        if chosen_move is None:
            fallback_moves = ordered_moves(
                state,
                snake,
                legal_moves(state, snake),
                target_food=snake.id == state.you_id,
            )
            chosen_move = fallback_moves[0] if fallback_moves else "up"
        delta = MOVES.get(chosen_move, MOVES["up"])
        next_heads[snake.id] = move_point(state, snake.head, delta)

    eaten_food = {snake_id for snake_id, head in next_heads.items() if head in state.food}
    new_food = set(state.food)
    new_food -= {head for head in next_heads.values() if head in state.food}

    intermediate: typing.Dict[str, SnakeState] = {}
    for snake in state.snakes:
        if not snake.alive:
            intermediate[snake.id] = snake
            continue

        head = next_heads[snake.id]
        alive = head is not None
        health = snake.health - 1
        if alive and head in state.hazards:
            health -= state.hazard_damage

        if alive and snake.id in eaten_food:
            body = (head,) + snake.body
            health = 100
        elif alive:
            body = (head,) + snake.body[:-1]
        else:
            body = snake.body

        if health <= 0:
            alive = False

        intermediate[snake.id] = SnakeState(
            id=snake.id,
            name=snake.name,
            health=health,
            body=body,
            alive=alive,
        )

    collisions = detect_collisions(state, tuple(intermediate.values()))
    finalized = []
    for snake in state.snakes:
        candidate = intermediate[snake.id]
        if snake.id in collisions:
            candidate = SnakeState(
                id=candidate.id,
                name=candidate.name,
                health=candidate.health,
                body=candidate.body,
                alive=False,
            )
        finalized.append(candidate)

    return SearchState(
        width=state.width,
        height=state.height,
        food=frozenset(new_food),
        hazards=state.hazards,
        snakes=tuple(finalized),
        you_id=state.you_id,
        wrapped=state.wrapped,
        hazard_damage=state.hazard_damage,
        turn=state.turn + 1,
    )


def detect_collisions(state: SearchState, snakes: typing.Tuple[SnakeState, ...]) -> typing.Set[str]:
    collisions: typing.Set[str] = set()
    heads: typing.Dict[Point, typing.List[SnakeState]] = {}

    for snake in snakes:
        if not snake.alive:
            collisions.add(snake.id)
            continue
        if not state.wrapped and not in_bounds(state, snake.head):
            collisions.add(snake.id)
            continue
        heads.setdefault(snake.head, []).append(snake)

    occupied = []
    for snake in snakes:
        if snake.alive:
            occupied.extend((segment, snake.id) for segment in snake.body[1:])
    occupied_map = {}
    for segment, owner in occupied:
        occupied_map.setdefault(segment, set()).add(owner)

    for snake in snakes:
        if not snake.alive or snake.id in collisions:
            continue
        if snake.head in occupied_map:
            collisions.add(snake.id)

    for contenders in heads.values():
        if len(contenders) <= 1:
            continue
        max_length = max(snake.length for snake in contenders)
        winners = [snake for snake in contenders if snake.length == max_length]
        if len(winners) > 1:
            collisions.update(snake.id for snake in contenders)
        else:
            collisions.update(snake.id for snake in contenders if snake.id != winners[0].id)

    return collisions


def move_point(state: SearchState, point: Point, delta: Point) -> typing.Optional[Point]:
    x = point[0] + delta[0]
    y = point[1] + delta[1]
    if state.wrapped:
        return (x % state.width, y % state.height)
    if 0 <= x < state.width and 0 <= y < state.height:
        return (x, y)
    return None


def in_bounds(state: SearchState, point: Point) -> bool:
    return 0 <= point[0] < state.width and 0 <= point[1] < state.height


def occupied_cells(state: SearchState) -> typing.Set[Point]:
    occupied = set()
    for snake in state.alive_snakes():
        occupied.update(snake.body)
    return occupied


def moving_tails(state: SearchState) -> typing.Set[Point]:
    tails = set()
    for snake in state.alive_snakes():
        if snake.length > 1 and snake.body[-1] == snake.body[-2]:
            continue
        tails.add(snake.body[-1])
    return tails


def projected_space(state: SearchState, snake: SnakeState, next_head: Point, limit: int) -> int:
    blocked = occupied_cells(state)
    blocked -= moving_tails(state)
    blocked -= {snake.head}
    seen = {next_head}
    queue = deque([next_head])

    while queue and len(seen) < limit:
        current = queue.popleft()
        for delta in MOVES.values():
            nxt = move_point(state, current, delta)
            if nxt is None or nxt in seen or nxt in blocked:
                continue
            seen.add(nxt)
            queue.append(nxt)

    return len(seen)


def open_neighbors(state: SearchState, point: Point) -> int:
    blocked = occupied_cells(state) - moving_tails(state)
    open_count = 0
    for delta in MOVES.values():
        nxt = move_point(state, point, delta)
        if nxt is None or nxt in blocked:
            continue
        open_count += 1
    return open_count


def loses_head_to_head(state: SearchState, snake: SnakeState, nxt: Point) -> bool:
    for enemy in state.alive_snakes():
        if enemy.id == snake.id:
            continue
        if enemy.length >= snake.length and manhattan(enemy.head, nxt) == 1:
            return True
    return False


def is_terminal(state: SearchState) -> bool:
    you = state.you()
    if not you.alive:
        return True
    return len(state.opponents()) == 0


def evaluate(state: SearchState) -> float:
    you = state.you()
    if not you.alive:
        return -INF + state.turn
    if len(state.opponents()) == 0:
        return INF - state.turn

    local_opponents = relevant_opponents(state)
    enemy_lengths = [snake.length for snake in local_opponents]
    longest_enemy = max(enemy_lengths) if enemy_lengths else 0
    enemy_mobility = sum(len(legal_moves(state, enemy)) for enemy in local_opponents)
    enemy_exits = sum(open_neighbors(state, enemy.head) for enemy in local_opponents)
    enemy_space = sum(
        flood_fill_space(state, enemy.head, enemy.id, limit=state.width * state.height)
        for enemy in local_opponents
    )
    trapped_enemies = sum(1 for enemy in local_opponents if len(legal_moves(state, enemy)) <= 1)
    cramped_enemies = sum(1 for enemy in local_opponents if open_neighbors(state, enemy.head) <= 1)
    mobility = len(legal_moves(state, you))
    space = flood_fill_space(state, you.head, you.id, limit=state.width * state.height)
    food_distance = nearest_food_distance(you.head, list(state.food))
    head_gap = nearest_enemy_distance(you.head, local_opponents)
    hazard_penalty = 25 if you.head in state.hazards else 0
    wall_gap = wall_distance(state, you.head)
    exits = open_neighbors(state, you.head)
    cramped_penalty = max(0, (you.length + 2) - space) * 18

    score = 0.0
    score += you.length * 20
    score -= longest_enemy * 12
    score += mobility * 35
    score += space * 3.5
    score -= enemy_mobility * 18
    score -= enemy_exits * 12
    score -= enemy_space * 1.8
    score += trapped_enemies * 160
    score += cramped_enemies * 120
    score += min(you.health, 100) * 0.8
    score += min(head_gap, 8) * 6
    score += wall_gap * 6
    score += exits * 28
    score -= hazard_penalty * 2
    score -= cramped_penalty * 2.5

    if mobility <= 1:
        score -= 350

    if exits <= 1:
        score -= 250

    if wall_gap == 0:
        score -= 320
    elif wall_gap == 1:
        score -= 120

    if food_distance < INF:
        hunger_weight = max(0, 75 - you.health)
        score -= food_distance * (1.2 + hunger_weight / 18.0)

    return score


def flood_fill_space(state: SearchState, start: Point, snake_id: str, limit: int) -> int:
    blocked = occupied_cells(state)
    snake = next(snake for snake in state.alive_snakes() if snake.id == snake_id)
    blocked -= {snake.head}
    blocked -= moving_tails(state)
    seen = {start}
    queue = deque([start])

    while queue and len(seen) < limit:
        current = queue.popleft()
        for delta in MOVES.values():
            nxt = move_point(state, current, delta)
            if nxt is None or nxt in seen or nxt in blocked:
                continue
            seen.add(nxt)
            queue.append(nxt)

    return len(seen)


def nearest_food_distance(head: Point, foods: typing.List[Point]) -> int:
    if not foods:
        return INF
    return min(manhattan(head, food) for food in foods)


def nearest_enemy_distance(head: Point, enemies: typing.List[SnakeState]) -> int:
    if not enemies:
        return INF
    return min(manhattan(head, enemy.head) for enemy in enemies)


def wall_distance(state: SearchState, point: Point) -> int:
    return min(point[0], point[1], state.width - 1 - point[0], state.height - 1 - point[1])


def center_bias(state: SearchState, point: Point) -> float:
    center_x = (state.width - 1) / 2.0
    center_y = (state.height - 1) / 2.0
    return -abs(point[0] - center_x) - abs(point[1] - center_y)


def manhattan(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


class SnakefishHandler(BaseHTTPRequestHandler):
    server_version = "Snakefish/1.0"

    def do_GET(self):
        if self.path != "/":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.write_json(info())

    def do_POST(self):
        routes = {
            "/start": self.handle_start,
            "/move": self.handle_move,
            "/end": self.handle_end,
        }
        handler = routes.get(self.path)
        if handler is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        payload = self.read_json()
        if payload is None:
            return
        handler(payload)

    def handle_start(self, payload: typing.Dict[str, typing.Any]) -> None:
        start(payload)
        self.write_text("ok")

    def handle_move(self, payload: typing.Dict[str, typing.Any]) -> None:
        self.write_json(move(payload))

    def handle_end(self, payload: typing.Dict[str, typing.Any]) -> None:
        end(payload)
        self.write_text("ok")

    def read_json(self) -> typing.Optional[typing.Dict[str, typing.Any]]:
        content_length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            self.send_error(HTTPStatus.BAD_REQUEST, "Invalid JSON")
            return None

    def write_json(self, payload: typing.Dict[str, typing.Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def write_text(self, payload: str) -> None:
        body = payload.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: typing.Any) -> None:
        return


if __name__ == "__main__":
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", "8080"))
    print(f"Starting Snakefish on http://{host}:{port}")
    HTTPServer((host, port), SnakefishHandler).serve_forever()
