import io
import json
import os
import random
import time
from contextlib import redirect_stdout
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import snakebrain
from tests.transform import transform_json


class Battlesnake:
    game_id = ""
    turn = -1

    def index(self):
        return {
            "apiversion": "1",
            "author": "altersaddle",
            "color": "#306448",
            "head": "tongue",
            "tail": "sharp",
            "version": "unwinder",
        }

    def start(self, data):
        self.turn = data["turn"]
        self.game_id = data["game"]["id"]
        self.log("START")
        return "ok"

    def move(self, data):
        begin_time = time.perf_counter()
        parse_time = time.perf_counter() - begin_time

        self.turn = data["turn"]
        self.game_id = data["game"]["id"]
        body = data["you"]["body"]

        possible_moves = ["up", "down", "left", "right"]
        snakebrain.set_globals(data["game"], data["board"])
        safe_moves = snakebrain.get_safe_moves(possible_moves, body, data["board"])
        safe_time = time.perf_counter() - begin_time
        smart_moves = snakebrain.get_smart_moves(possible_moves, body, data["board"], data["you"])
        smart_time = time.perf_counter() - begin_time

        move = random.choice(possible_moves)

        if smart_moves:
            self.log(f"Smart! {smart_moves}")
            move = random.choice(smart_moves)
        elif safe_moves:
            self.log(f"Safe! {safe_moves}")
            move = random.choice(safe_moves)

        total_time = time.perf_counter() - begin_time
        self.log(
            f"MOVE: {move} parse_time {parse_time} safe_time {safe_time} "
            f"smart_time {smart_time} total_time {total_time}"
        )
        return {"move": move, "shout": f"wrap {snakebrain.is_wrapped()}"}

    def end(self, data):
        self.turn = data["turn"]
        self.game_id = data["game"]["id"]
        self.log("END")
        return "ok"

    def debug(self, boardstate=None, boardwidth="11", boardheight="11"):
        result = ""
        output = ""

        html_begin = (
            '<html><body><form method="POST">Width:<input type="text" '
            f'name="boardwidth" value="{boardwidth}"> Height:<input type="text" '
            f'name="boardheight" value="{boardheight}"><br>Boardstate:<br><textarea '
            'name="boardstate" rows="16" cols="120">'
        )
        html_middle = '</textarea><br><input type="submit"> <input type="reset"></form>'
        html_end = "</body></html>"
        if boardstate:
            transform_output = io.StringIO()
            with redirect_stdout(transform_output):
                transform_json(boardstate, boardwidth, boardheight)
            move_param = transform_output.getvalue()
            move_data = json.loads(move_param)

            move_output = io.StringIO()
            with redirect_stdout(move_output):
                result = self.move(move_data)
            output = move_output.getvalue()

        return (
            f"{html_begin}{boardstate or ''}{html_middle}<hr>{result}<br>"
            f'<textarea rows="16" cols="120">{output}</textarea>{html_end}'
        )

    def log(self, message):
        print(f"{self.game_id} [{self.turn}] {message}")


class BattlesnakeHandler(BaseHTTPRequestHandler):
    server_version = "Battlesnake/1.0"
    snake = Battlesnake()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.write_json(self.snake.index())
            return
        if parsed.path == "/debug":
            query = parse_qs(parsed.query)
            self.write_html(
                self.snake.debug(
                    boardstate=query.get("boardstate", [None])[0],
                    boardwidth=query.get("boardwidth", ["11"])[0],
                    boardheight=query.get("boardheight", ["11"])[0],
                )
            )
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/start":
            payload = self.read_json()
            if payload is None:
                return
            self.write_text(self.snake.start(payload))
            return
        if parsed.path == "/move":
            payload = self.read_json()
            if payload is None:
                return
            self.write_json(self.snake.move(payload))
            return
        if parsed.path == "/end":
            payload = self.read_json()
            if payload is None:
                return
            self.write_text(self.snake.end(payload))
            return
        if parsed.path == "/debug":
            payload = self.read_form()
            self.write_html(
                self.snake.debug(
                    boardstate=payload.get("boardstate", [None])[0],
                    boardwidth=payload.get("boardwidth", ["11"])[0],
                    boardheight=payload.get("boardheight", ["11"])[0],
                )
            )
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def read_json(self):
        content_length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            self.send_error(HTTPStatus.BAD_REQUEST, "Invalid JSON")
            return None

    def read_form(self):
        content_length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(content_length).decode("utf-8")
        return parse_qs(raw)

    def write_json(self, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def write_text(self, payload):
        body = payload.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def write_html(self, payload):
        body = payload.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", "8080"))
    print(f"Starting Battlesnake Server on http://{host}:{port}")
    ThreadingHTTPServer((host, port), BattlesnakeHandler).serve_forever()
