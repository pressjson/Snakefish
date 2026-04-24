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


def end(game_state: typing.Dict):
    print("GAME OVER")
