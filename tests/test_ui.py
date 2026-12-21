import os, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import chess, pytest
from PySide6.QtWidgets import QApplication
from foxy.config import Settings
from foxy.paths import find_stockfish
from foxy import pgn_io

PGN = '[White "A"]\n[Black "B"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n'


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(app, cond, timeout=15):
    t = time.time()
    while time.time() - t < timeout and not cond():
        app.processEvents(); time.sleep(0.02)
    return cond()


def test_window_navigation_and_render(app, tmp_path):
    from foxy.ui.mainwindow import MainWindow
    w = MainWindow(Settings(live_analysis=False))
    w.show()
    w.load_game(pgn_io.read_games(PGN)[0])
    assert w.table.rowCount() == 2 and w.model.ply == 0
    w._goto(3); assert w.model.board.fullmove_number == 2
    w._flip(); assert w.board.flipped
    w.board.grab().save(str(tmp_path / "b.png"))
    assert (tmp_path / "b.png").stat().st_size > 2000
    w.close()


@pytest.mark.skipif(not find_stockfish(), reason="sem Stockfish")
def test_live_analysis_updates_ui(app):
    from foxy.ui.mainwindow import MainWindow
    w = MainWindow(Settings(preset="rapida", live_analysis=True, multipv=2, time_limit_s=10))
    w.show()
    w.load_game(pgn_io.read_games(PGN)[0])
    assert _wait(app, lambda: "prof. 14/14" in w.engine_status.text())
    assert w.board.arrows and "<b" in w.engine_lines.text()
    w._goto(4)                                  # navegar cancela e reinicia
    assert _wait(app, lambda: "prof. 14/14" in w.engine_status.text())
    w.close()


def test_settings_dialog_apply(app):
    from foxy.ui.settings_dialog import SettingsDialog
    s = Settings(preset="rapida", custom=False, multipv=3, time_limit_s=20.0)
    dlg = SettingsDialog(s)
    assert not dlg.depth_sp.isEnabled()
    dlg.custom_chk.setChecked(True)
    assert dlg.depth_sp.isEnabled()
    dlg.depth_sp.setValue(20)
    dlg.threads_sp.setValue(4)
    dlg.hash_sp.setValue(256)
    dlg.multipv_sp.setValue(4)
    dlg.time_sp.setValue(0.0)
    dlg.apply_to(s)
    assert s.custom and s.effective() == (20, 4, 256) and s.multipv == 4 and s.time_limit_s == 0.0
    dlg.close()


@pytest.mark.skipif(not find_stockfish(), reason="sem Stockfish")
def test_full_game_analysis_ui(app, tmp_path):
    from foxy.storage import Storage
    from foxy.ui.mainwindow import MainWindow
    s = Settings(custom=True, depth=10, threads=2, hash_mb=64, multipv=2, time_limit_s=10.0, live_analysis=False)
    w = MainWindow(s, storage=Storage(tmp_path / "full.db"))
    w.show()
    w.load_game(pgn_io.read_games(PGN)[0])
    w.toggle_game_analysis()
    assert _wait(app, lambda: w.game_analysis is not None and w.game_analysis.completed, timeout=20)
    assert len(w._pos_analyses) == len(w.model.boards)
    assert w.job_bar.value() == len(w.model.boards)
    assert w.game_review is not None and w.review_panel.isVisible()
    w._goto(2)
    assert "<b" in w.engine_lines.text() and w.board.arrows
    w.close()


def test_badges_and_evalgraph_render(app, tmp_path):
    from foxy.review.criteria import CLASS_ORDER, MoveClass
    from foxy.ui.badges import badge_pixmap
    from foxy.ui.evalgraph import EvalGraph

    for mc in CLASS_ORDER:
        pm = badge_pixmap(mc, 24)
        assert not pm.isNull() and pm.width() == 24

    g = EvalGraph()
    g.resize(320, 96)
    g.set_data([(0, 0.5, 0, None), (1, 0.65, 120, None), (2, 0.35, -120, None)], {2: MoveClass.ERRO_GRAVE})
    g.set_current_ply(1)
    g.grab().save(str(tmp_path / "graph.png"))
    assert (tmp_path / "graph.png").stat().st_size > 500
    g.close()


@pytest.mark.skipif(not find_stockfish(), reason="sem Stockfish")
def test_retry_bad_move_does_not_alter_mainline(app, tmp_path):
    from foxy.storage import Storage
    from foxy.ui.mainwindow import MainWindow
    blunder_pgn = "1. e4 e5 2. Nf3 Nc6 3. Nc3 Qg5 4. Nxg5 *"
    st = Storage(tmp_path / "ui.db")
    s = Settings(custom=True, depth=10, threads=2, hash_mb=64, multipv=2, time_limit_s=10.0, live_analysis=False)
    w = MainWindow(s, storage=st)
    w.show()
    w.load_game(pgn_io.read_games(blunder_pgn)[0])
    w.toggle_game_analysis()
    assert _wait(app, lambda: w.game_review is not None, timeout=25)
    orig_moves = list(w.model.moves)
    w._goto(6)  # 3... Qg5??
    w._start_retry(6)
    assert w._retry_ply == 6 and w.model.ply == 5
    best = w.game_review.move_at(6).best_move
    assert best is not None
    w._on_user_move(best)
    assert "Excelente" in w.review_panel.move_expl.text()
    assert w.model.moves == orig_moves
    w._exit_retry()
    assert w._retry_ply is None and w.model.ply == 6
    w.close()

    # Reabrir mesma partida em nova janela carrega do SQLite sem rodar Stockfish
    w2 = MainWindow(Settings(live_analysis=False), storage=st)
    w2.load_game(pgn_io.read_games(blunder_pgn)[0])
    assert w2.game_analysis is not None and w2.game_review is not None
    w2.close()


def test_position_editor_and_history_dialog(app, tmp_path):
    from foxy.storage import Storage
    from foxy.ui.history_dialog import HistoryDialog
    from foxy.ui.position_editor import PositionEditorDialog

    ed = PositionEditorDialog()
    assert ed._validate() is True
    ed._set_empty()
    assert ed._validate() is False
    ed.fen_edit.setText("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
    ed._load_from_fen_edit()
    assert ed._validate() is True
    ed.close()

    st = Storage(tmp_path / "hist.db")
    hd = HistoryDialog(st)
    assert hd.table.rowCount() == 0
    hd.close()


def test_knight_l_arrows_and_app_icon(app, tmp_path):
    from foxy.ui.app_icon import create_app_icon
    from foxy.ui.board import BoardWidget, is_knight_delta

    assert is_knight_delta(chess.G1, chess.F3) is True
    assert is_knight_delta(chess.E4, chess.G5) is True
    assert is_knight_delta(chess.E2, chess.E4) is False
    assert is_knight_delta(chess.F1, chess.C4) is False

    bw = BoardWidget()
    bw.resize(400, 400)
    bw.set_arrows([
        (chess.G1, chess.F3, "#6aa84f"),  # seta em L (vertical longo)
        (chess.E4, chess.G5, "#f28c28"),  # seta em L (horizontal longo)
        (chess.E2, chess.E4, "#5c8bb0"),  # seta reta
    ])
    bw.grab().save(str(tmp_path / "arrows.png"))
    assert (tmp_path / "arrows.png").stat().st_size > 2000
    assert not create_app_icon().isNull()
    bw.close()


def test_paste_pgn_tab_auto_flip_and_evalbar(app, tmp_path):
    from foxy.storage import Storage
    from foxy.ui.mainwindow import MainWindow

    user_pgn = (
        '[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.12.17"]\n'
        '[White "PlayerA"]\n[Black "PlayerB"]\n[Result "0-1"]\n'
        '[WhiteElo "699"]\n[BlackElo "677"]\n\n'
        '1. e4 c5 2. d4 cxd4 3. Nf3 Nc6 4. Nxd4 g6 5. Nxc6 bxc6 6. Bd2 Bg7 '
        '7. Bc3 Bxc3+ 8. Nxc3 Nf6 9. Be2 O-O 10. Bf3 Qb6 11. b3 Qb4 12. Qd2 Ba6 '
        '13. O-O-O Bb5 14. e5 Ne8 15. Ne2 Qa3+ 16. Kb1 Rd8 17. Qc3 Nc7 18. Nd4 Nd5 '
        '19. Bxd5 cxd5 20. Nxb5 Qa6 21. Nd4 Rb8 22. Nf3 Rfc8 23. Qb2 Qe2 24. Rxd5 e6 '
        '25. Rxd7 Qxf2 26. Rhd1 Qxg2 27. Nd2 Qxh2 28. Nc4 Qh4 29. R7d2 Rxc4 30. bxc4 '
        'Rxb2+ 31. Kxb2 Kg7 32. Kc1 Qf4 0-1\n'
    )
    w = MainWindow(Settings(live_analysis=False, chesscom_user="PlayerB"), storage=Storage(tmp_path / "p.db"))
    w.show()
    w.paste_pgn()
    assert w.tabs.currentIndex() == 1
    w.pgn_input.setPlainText(user_pgn)
    w.load_pasted_pgn(auto_analyze=False)
    assert w.tabs.currentIndex() == 0
    assert len(w.model.moves) == 64
    assert w.board.flipped is True and w.evalbar._flipped is True
    assert "PlayerA (699)" in w.title.text() and "PlayerB (677)" in w.title.text()

    w.evalbar.set_score(-250, None)
    assert w.evalbar._text == "2.5" and "Brancas" in w.evalbar.toolTip()
    w.evalbar.grab().save(str(tmp_path / "evalbar.png"))
    assert (tmp_path / "evalbar.png").stat().st_size > 200
    w.close()
