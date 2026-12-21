import chess
from foxy import evalutil, pgn_io
from foxy.game import GameModel

PGN = """[Event "t"]
[White "A"]
[Black "B"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0

[Event "t2"]

1. d4 d5 *
"""


def test_evalutil():
    assert abs(evalutil.win_prob(0) - 0.5) < 1e-9
    assert evalutil.win_prob(300) > 0.7 > evalutil.win_prob(100) > 0.5
    assert evalutil.format_score(123, None) == "+1.23" and evalutil.format_score(None, -3) == "-M3"
    assert evalutil.bar_fraction(None, 2) == 1.0 and evalutil.bar_fraction(None, -2) == 0.0
    assert evalutil.to_cp(None, 1) > evalutil.to_cp(None, 5) > 5000


def test_pgn_and_model():
    games = pgn_io.read_games(PGN)
    assert len(games) == 2
    m = GameModel(games[0])
    assert len(m.moves) == 6 and m.sans[:3] == ["e4", "e5", "Nf3"]
    assert m.move_number_label(0) == "1. e4" and m.move_number_label(1) == "1... e5"
    m.go(2)
    m.push_user(chess.Move.from_uci("g1f3"))
    assert m.ply == 3 and len(m.moves) == 6          # seguiu a linha principal
    m.push_user(chess.Move.from_uci("b1c3"))          # desvia
    assert len(m.moves) == 4 and m.ply == 4 and m.board.fullmove_number == 3
    m.go(-5); assert m.ply == 0
    m.go(99); assert m.ply == 4


def test_fen():
    g = pgn_io.game_from_fen("8/8/8/8/8/k7/8/K6R w - - 0 1")
    assert g.board().turn == chess.WHITE
    import pytest
    with pytest.raises(ValueError):
        pgn_io.game_from_fen("lixo")
    with pytest.raises(ValueError):
        pgn_io.game_from_fen("8/8/8/8/8/8/8/8 w - - 0 1")


def test_sound_classification_and_assets():
    from foxy.sound import sound_kind_for_move, sounds_dir

    d = sounds_dir()
    for name in ("move", "capture", "castle", "check"):
        assert (d / f"{name}.wav").is_file()

    b = chess.Board()
    assert sound_kind_for_move(b, chess.Move.from_uci("e2e4")) == "move"
    b_cap = chess.Board("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
    assert sound_kind_for_move(b_cap, chess.Move.from_uci("e4d5")) == "capture"
    b_chk = chess.Board("4k3/8/8/8/8/8/8/4R1K1 w - - 0 1")
    assert sound_kind_for_move(b_chk, chess.Move.from_uci("e1e7")) == "check"
    b_cas = chess.Board("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    assert sound_kind_for_move(b_cas, chess.Move.from_uci("e1g1")) == "castle"
