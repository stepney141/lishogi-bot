import importlib
import json
import time
import types

import shogi

import engine_wrapper
from engine_ctrl import usi

lishogi_bot = importlib.import_module("lishogi-bot")


class WireUSI(usi.Engine):
    """The real go command builder of engine_ctrl.usi.Engine, with the engine process replaced by a recorder."""

    def __init__(self):
        self.info = {}
        self.lines = []

    def set_variant_options(self, variant):
        pass

    def send(self, line):
        self.lines.append(line)

    def recv_usi(self):
        return "bestmove", "6e5f"

    def stop(self):
        pass

    def quit(self):
        pass

    def kill_process(self):
        pass


def make_engine():
    engine = object.__new__(engine_wrapper.USIEngine)
    engine.go_commands = {}
    engine.engine = WireUSI()
    return engine


def make_game(moves, byo, binc=0, winc=0):
    state = {"moves": " ".join(moves), "binc": binc, "winc": winc, "byo": byo}
    return types.SimpleNamespace(id="cvhZnb5v", variant_name="Chushogi", initial_sfen="startpos", state=state)


def make_board(moves):
    board = shogi.Board()
    for _ in moves:
        board.push(shogi.Move.null())
    return board


def midgame_go_line(monkeypatch, moves, btime, wtime, byo, move_overhead=1900, elapsed_ms=0):
    start_ns = 10_000_000_000
    monkeypatch.setattr(time, "perf_counter_ns", lambda: start_ns + elapsed_ms * 1_000_000)
    engine = make_engine()
    game = make_game(moves, byo)
    board = make_board(moves)
    lishogi_bot.play_midgame_move(engine, board, btime, wtime, move_overhead, start_ns, lishogi_bot.logger, game)
    go_lines = [line for line in engine.engine.lines if line.startswith("go ")]
    assert len(go_lines) == 1
    return go_lines[0]


def test_midgame_caps_byoyomi_to_remaining_time_for_gote(monkeypatch):
    # Reconnecting mid-byoyomi reports the remaining byoyomi in wtime (64500 ms < 180000 ms).
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e", "6h6f"], btime=6358720, wtime=64500, byo=180000, elapsed_ms=1100)
    assert " wtime 0 " in go_line
    assert go_line.endswith(" byoyomi 63400")


def test_midgame_caps_byoyomi_to_remaining_time_for_sente(monkeypatch):
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e"], btime=64500, wtime=6358720, byo=180000, elapsed_ms=1100)
    assert go_line.startswith("go btime 0 ")
    assert go_line.endswith(" byoyomi 63400")


def test_midgame_does_not_subtract_move_overhead_from_full_byoyomi(monkeypatch):
    # At the start of a normal byoyomi turn, move_overhead must not be double-counted with ByoyomiMargin.
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e", "6h6f"], btime=6358720, wtime=180000, byo=180000, move_overhead=1900, elapsed_ms=0)
    assert go_line == "go btime 6178720 wtime 0 byoyomi 180000"


def test_midgame_keeps_full_byoyomi_when_main_time_remains(monkeypatch):
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e", "6h6f"], btime=6358720, wtime=300000, byo=180000, move_overhead=1900, elapsed_ms=0)
    assert go_line == "go btime 6178720 wtime 118100 byoyomi 180000"


def test_midgame_clamps_expired_byoyomi_to_one_ms(monkeypatch):
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e", "6h6f"], btime=6358720, wtime=1000, byo=180000, elapsed_ms=2000)
    assert " wtime 0 " in go_line
    assert go_line.endswith(" byoyomi 1")


def test_midgame_leaves_zero_byoyomi_unset(monkeypatch):
    go_line = midgame_go_line(monkeypatch, ["7j6h", "5d5e", "6h6f"], btime=60000, wtime=60000, byo=0, move_overhead=1900, elapsed_ms=0)
    assert go_line == "go btime 60000 wtime 58100"


def test_reconnect_counts_engine_startup_time_against_initial_byoyomi(monkeypatch):
    now_ns = [10_000_000_000]
    monkeypatch.setattr(time, "perf_counter_ns", lambda: now_ns[0])

    engine = make_engine()

    def slow_create_engine(config):
        now_ns[0] += 1_100_000_000
        return engine

    monkeypatch.setattr(engine_wrapper, "create_engine", slow_create_engine)

    game_full = {
        "id": "cvhZnb5v",
        "variant": {"key": "chushogi", "name": "Chushogi"},
        "clock": {"initial": 10800000, "increment": 0, "byoyomi": 180000, "periods": 1},
        "speed": "classical",
        "perf": {"name": "Chushogi"},
        "rated": False,
        "createdAt": 1797269476554,
        "sente": {"id": "dissidente", "name": "Dissidente", "title": None, "rating": 1500},
        "gote": {"id": "minase-bot", "name": "minase-bot", "title": "BOT", "rating": 2508},
        "initialSfen": "startpos",
        "type": "gameFull",
        "state": {
            "type": "gameState",
            "moves": "7j6h 5d5e 6h6f",
            "btime": 6358720,
            "wtime": 64500,
            "binc": 0,
            "winc": 0,
            "byo": 180000,
            "sdraw": False,
            "gdraw": False,
            "status": "started",
        },
    }
    finished_state = dict(game_full["state"], status="outoftime", winner="sente")

    class FakeResponse:
        def iter_lines(self):
            yield json.dumps(game_full).encode("utf-8")
            yield json.dumps(finished_state).encode("utf-8")

        def close(self):
            pass

    class FakeLishogi:
        baseUrl = "https://lishogi.org/"

        def __init__(self):
            self.moves_sent = []

        def get_game_stream(self, game_id):
            return FakeResponse()

        def make_move(self, game_id, move):
            self.moves_sent.append((game_id, move))

        def chat(self, game_id, room, text):
            pass

    class FakeQueue:
        def __init__(self):
            self.items = []

        def put_nowait(self, item):
            self.items.append(item)

    li = FakeLishogi()
    control_queue = FakeQueue()
    config = {
        "engine": {"protocol": "usi", "ponder": False},
        "move_overhead": 1900,
        "abort_time": 30,
        "rate_limiting_delay": 0,
        "greeting": {},
    }
    lishogi_bot.run_game(li, "cvhZnb5v", control_queue, {"username": "minase-bot"}, config, FakeQueue(), FakeQueue())

    go_lines = [line for line in engine.engine.lines if line.startswith("go ")]
    assert len(go_lines) == 1
    assert " wtime 0 " in go_lines[0]
    assert go_lines[0].endswith(" byoyomi 63400")
    assert li.moves_sent == [("cvhZnb5v", "6e5f")]
