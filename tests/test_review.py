import ast
from pathlib import Path
import chess
import pytest
from foxy import pgn_io
from foxy.analysis_job import AnalysisJob
from foxy.engine import StockfishEngine
from foxy.game import GameModel
from foxy.i18n import DEFAULT_LANGUAGE, LANGUAGES, get_language, is_rtl, load_all_keys, set_language
from foxy.paths import find_stockfish
from foxy.review import (
    BAD_CLASSES,
    CLASS_META,
    CLASS_ORDER,
    GamePhase,
    MoveClass,
    analyze_sacrifice,
    default_opening_book,
    detect_game_phase,
    detect_move_motif,
    detect_move_themes,
    is_sacrifice,
    review_game,
    static_exchange_eval,
)
from foxy.review.criteria import class_label

SF = find_stockfish()

USER_GAME_PGN = (
    "1. e4 c5 2. d4 cxd4 3. Nf3 Nc6 4. Nxd4 g6 5. Nxc6 bxc6 6. Bd2 Bg7 "
    "7. Bc3 Bxc3+ 8. Nxc3 Nf6 9. Be2 O-O 10. Bf3 Qb6 11. b3 Qb4 12. Qd2 Ba6 "
    "13. O-O-O Bb5 14. e5 Ne8 15. Ne2 Qa3+ 16. Kb1 Rd8 17. Qc3 Nc7 "
    "18. Nd4 Nd5 19. Bxd5 cxd5 20. Nxb5 Qa6 21. Nd4 Rb8 22. Nf3 Rfc8 "
    "23. Qb2 Qe2 24. Rxd5 e6 25. Rxd7 Qxf2 26. Rhd1 Qxg2 27. Nd2 Qxh2 "
    "28. Nc4 Qh4 29. R7d2 Rxc4 30. bxc4 Rxb2+ 31. Kxb2 Kg7 32. Kc1 Qf4 0-1"
)


@pytest.fixture(scope="module")
def sf_engine():
    if not SF:
        pytest.skip("Stockfish não encontrado")
    eng = StockfishEngine(SF, threads=4, hash_mb=128)
    try:
        yield eng
    finally:
        eng.close()


def _review_single_move(eng: StockfishEngine, fen: str, uci: str, depth: int = 14, multipv: int = 3, elo=None):
    b0 = chess.Board(fen)
    assert b0.is_valid(), f"FEN inválida: {fen}"
    mv = chess.Move.from_uci(uci)
    assert mv in b0.legal_moves, f"Lance ilegal {uci} em {fen}"
    b1 = b0.copy(stack=False)
    b1.push(mv)
    an = AnalysisJob(eng, [b0, b1], depth=depth, multipv=multipv, time_limit=10.0).run()
    assert an.completed
    rev = review_game([b0, b1], [mv], an.positions, white_elo=elo, black_elo=elo)
    mr = rev.move_at(1)
    assert mr is not None
    return mr, rev


def test_review_core_has_no_qt_and_complete_classes():
    review_dir = Path(__file__).resolve().parent.parent / "foxy" / "review"
    py_files = list(review_dir.glob("*.py"))
    assert len(py_files) >= 5
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", "") or ""
                names = [a.name for a in node.names]
                assert "PySide" not in mod and "Qt" not in mod, f"Import Qt proibido em {path}: {mod}"
                assert all("PySide" not in n and "Qt" not in n for n in names), f"Import Qt proibido em {path}: {names}"

    assert len(CLASS_ORDER) == 10
    assert set(CLASS_ORDER) == set(MoveClass)
    assert set(CLASS_META.keys()) == set(MoveClass)
    assert BAD_CLASSES == frozenset({
        MoveClass.IMPRECISAO,
        MoveClass.ERRO,
        MoveClass.PERDIDO,
        MoveClass.ERRO_GRAVE,
    })


def test_opening_book_identifies_ruy_lopez():
    book = default_opening_book()
    assert len(book) > 3000
    g = pgn_io.read_games("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 *")[0]
    m = GameModel(g)
    match = book.identify(m.boards)
    assert match is not None and match.eco.startswith("C") and match.last_book_ply >= 6


def test_see_and_sacrifice_mechanics_deterministic():
    # SEE corrigido: peça defendida em troca igual NÃO dá ganho positivo ao atacante
    # Cavalo c3 defendido por peão b2, atacado por bispo b4 -> SEE(c3) = 0
    b_def = chess.Board("4k3/8/8/8/1b6/2N5/1P6/4K3 b - - 0 1")
    assert static_exchange_eval(b_def, chess.C3) == 0

    # Bispo c3 defendido por cavalo b1, atacado por bispo g7 -> troca igual, SEE(c3) = 0
    b_eq = chess.Board("4k3/6b1/8/8/8/2B5/8/1N2K3 b - - 0 1")
    assert static_exchange_eval(b_eq, chess.C3) == 0

    # Torre c3 defendida por peão b2, atacada por bispo b4 -> ganho de qualidade (500 - 320 = 180)
    b_exch = chess.Board("4k3/8/8/8/1b6/2R5/1P6/4K3 b - - 0 1")
    assert static_exchange_eval(b_exch, chess.C3) == 180

    # SEE: 2 atacantes vs 1 defensor (peão e6 e bispo b3 vs cavalo d5 defendido por torre d1)
    b_see = chess.Board("4k3/8/4p3/3N4/8/1b6/8/3RK3 b - - 0 1")
    assert static_exchange_eval(b_see, chess.D5) == 300

    # Lances normais não são sacrifício
    b_sac = chess.Board("4k3/5p2/8/8/8/5N2/8/4K3 w - - 0 1")
    assert is_sacrifice(b_sac, chess.Move.from_uci("f3g5"), min_sac_cp=200) is False
    b_sac2 = chess.Board("4k3/5p2/6p1/8/8/5N2/8/4K3 w - - 0 1")
    assert is_sacrifice(b_sac2, chess.Move.from_uci("f3e5"), min_sac_cp=200) is False
    b_sac3 = chess.Board("4k3/4p3/8/8/8/4R3/8/4K3 w - - 0 1")
    assert is_sacrifice(b_sac3, chess.Move.from_uci("e3e6"), min_sac_cp=200) is False

    # Sacrifício ativo real: torre entra em e6 atacada por peão d7
    b_sac4 = chess.Board("4k3/3p4/8/8/8/4R3/8/4K3 w - - 0 1")
    assert is_sacrifice(b_sac4, chess.Move.from_uci("e3e6"), min_sac_cp=180) is True

    # Sacrifício de qualidade: torre captura cavalo defendido por peão (500 - 300 = 200 >= 180)
    b_qual = chess.Board("4k3/1p6/2n5/8/8/2R5/8/4K3 w - - 0 1")
    sac_q = analyze_sacrifice(b_qual, chess.Move.from_uci("c3c6"), min_sac_cp=180)
    assert sac_q.is_genuine is True and sac_q.kind == "qualidade"

    # Tensão/ameaça pré-existente sem contragolpe ativo (Nc3 já pendurado para Bb4 antes de e2e4) -> NÃO é sacrifício
    b_preexisting = chess.Board("4k3/8/8/8/1b6/2N5/4P3/4K3 w - - 0 1")
    assert is_sacrifice(b_preexisting, chess.Move.from_uci("e2e4"), min_sac_cp=180) is False

    # Sacrifício passivo genuíno: 5. Nxe5! no Mate de Légal expõe Qd1 (pre_see=0 -> post_see=900)
    b_legal = chess.Board("rn1qkbnr/ppp2p1p/3p2p1/4p3/2B1P1b1/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 5")
    sac_legal = analyze_sacrifice(b_legal, chess.Move.from_uci("f3e5"), min_sac_cp=180)
    assert sac_legal.is_genuine is True and sac_legal.kind == "passivo"


@pytest.fixture
def pt_lang():
    prev = get_language()
    set_language("pt")
    try:
        yield
    finally:
        set_language(prev)


def test_tactical_motifs_deterministic(pt_lang):
    # Garfo de cavalo: Nc7+ ataca rei e8 e torre a8
    b_fork = chess.Board("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1")
    assert "garfo" in (detect_move_motif(b_fork, chess.Move.from_uci("d5c7")) or "")

    # Cravada absoluta: Bb5 crava cavalo c6 contra rei e8
    b_pin = chess.Board("4k3/8/2n5/8/8/8/4B3/4K3 w - - 0 1")
    assert "crava" in (detect_move_motif(b_pin, chess.Move.from_uci("e2b5")) or "")

    # Cravada relativa: Rd1 crava cavalo d5 na linha da dama d8
    b_rel_pin = chess.Board("3q2k1/8/8/3n4/8/8/8/R5K1 w - - 0 1")
    assert "crava" in (detect_move_motif(b_rel_pin, chess.Move.from_uci("a1d1")) or "")

    # Espeto: Re1+ ataca rei e5 com torre e8 atrás
    b_skewer = chess.Board("4r3/8/8/4k3/8/8/8/R3K3 w - - 0 1")
    assert "espeto" in (detect_move_motif(b_skewer, chess.Move.from_uci("a1e1")) or "")

    # Xeque descoberto: cavalo sai de e4 revelando torre e1 dando xeque em e8
    b_disc = chess.Board("4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1")
    assert "descoberto" in (detect_move_motif(b_disc, chess.Move.from_uci("e4f6")) or "")

    # Remoção real do defensor vs troca normal (sem falso positivo em Nxc6 / Bxb3)
    b_rem = chess.Board("4k3/5pp1/5n2/3q4/8/5R2/8/3R2K1 w - - 0 1")
    assert "defensor" in (detect_move_motif(b_rem, chess.Move.from_uci("f3f6")) or "")

    b_trade_nxc6 = chess.Board("r1bqk2r/pppp1ppp/2n2n2/2b1p3/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq - 0 6")
    assert detect_move_motif(b_trade_nxc6, chess.Move.from_uci("d4c6")) is None
    assert "eliminação do defensor" not in detect_move_themes(b_trade_nxc6, chess.Move.from_uci("d4c6"))

    # Peão passado no final e fase da partida
    b_end = chess.Board("6k1/8/8/4P3/8/8/8/4K3 w - - 0 40")
    assert detect_game_phase(b_end, ply=80) == GamePhase.FINAL
    assert "peão passado" in (detect_move_motif(b_end, chess.Move.from_uci("e5e6"), phase=GamePhase.FINAL) or "")


def test_user_real_game_no_false_brilliants_with_real_stockfish(sf_engine, pt_lang):
    """Partida completa Siciliana Acelerada (32 lances): elimina chuva de Brilhantes e valida análise profunda."""
    g = pgn_io.read_games(USER_GAME_PGN)[0]
    m = GameModel(g)
    an = AnalysisJob(sf_engine, m.boards, depth=14, multipv=3, time_limit=10.0).run()
    assert an.completed

    rev = review_game(m.boards, m.moves, an.positions)
    assert rev.opening is not None and rev.opening.eco == "B34"
    assert len(rev.moves) == 64

    # 0 Brilhantes (no máximo 1 se houvesse sacrifício tático genuíno, mas nenhum lance normal pode virar Brilhante)
    brilliants = [r for r in rev.moves if r.move_class == MoveClass.BRILHANTE]
    assert len(brilliants) == 0, f"Falsos Brilhantes encontrados: {[(r.ply, r.san, r.explanation) for r in brilliants]}"

    # Nenhum dos 6 antigos falsos positivos das Brancas pode ser Brilhante
    for ply in (13, 23, 25, 27, 47, 53):
        mr = rev.move_at(ply)
        assert mr is not None and mr.move_class != MoveClass.BRILHANTE

    # 29. R7d2?? (ply 57) entrega +6.9 -> -1.6: deve ser Erro grave (não Perdido)
    r7d2 = rev.move_at(57)
    assert r7d2 is not None and r7d2.move_class == MoveClass.ERRO_GRAVE
    assert "Rxc4" in r7d2.explanation

    # 29... Rxc4! (ply 58) desvia/atrai b3 abrindo coluna b contra Qb2: Ótimo (!)
    rxc4 = rev.move_at(58)
    assert rxc4 is not None and rxc4.move_class == MoveClass.OTIMO
    assert "desvia" in rxc4.explanation.lower() or "atrai" in rxc4.explanation.lower()

    # 19. Bxd5! (ply 37) desvia c6 da defesa de Bb5: Ótimo (!)
    bxd5 = rev.move_at(37)
    assert bxd5 is not None and bxd5.move_class == MoveClass.OTIMO
    assert "desvia" in bxd5.explanation.lower() or "sobrecarrega" in bxd5.explanation.lower()

    # 5. Nxc6 (ply 9) é lance de livro e NÃO pode marcar falso tema de eliminação do defensor
    nxc6 = rev.move_at(9)
    assert nxc6 is not None and nxc6.move_class == MoveClass.LIVRO
    assert "eliminação do defensor" not in nxc6.tactical_themes

    # Precisão calibrada: Brancas entregaram +7 e perderam, não pode ficar inflada (>80%)
    assert 40.0 <= rev.white_accuracy <= 78.0
    assert 40.0 <= rev.black_accuracy <= 82.0
    assert len(rev.key_moments) >= 3


def test_control_games_normal_moves_zero_brilliants_with_real_stockfish(sf_engine, pt_lang):
    """Partidas de controle (desenvolvimento, roque, trocas iguais, recapturas, tensão mútua): 0 Brilhantes."""
    control_pgns = {
        "RuyLopez": (
            "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 "
            "7. Bb3 d6 8. c3 O-O 9. h3 Na5 10. Bc2 c5 11. d4 Qc7 12. Nbd2 cxd4 13. cxd4"
        ),
        "SicilianNajdorf": (
            "1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 6. Be3 e5 "
            "7. Nb3 Be6 8. f3 Be7 9. Qd2 O-O 10. O-O-O Nbd7 11. g4 b5 "
            "12. g5 b4 13. Ne2 Ne8 14. f4 a5 15. f5 a4 16. Nbd4 exd4 17. Nxd4"
        ),
        "ItalianTrades": (
            "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d3 d6 6. O-O a6 "
            "7. Bb3 Ba7 8. Re1 O-O 9. h3 h6 10. Nbd2 Re8 11. Nf1 Be6 "
            "12. Ng3 Bxb3 13. Qxb3 Qd7 14. Be3 Bxe3 15. Rxe3"
        ),
    }

    for name, pgn in control_pgns.items():
        g = pgn_io.read_games(pgn)[0]
        m = GameModel(g)
        an = AnalysisJob(sf_engine, m.boards, depth=12, multipv=3, time_limit=8.0).run()
        assert an.completed
        rev = review_game(m.boards, m.moves, an.positions)

        brilliants = [r for r in rev.moves if r.move_class == MoveClass.BRILHANTE]
        assert len(brilliants) == 0, f"{name} teve falsos Brilhantes: {[(r.ply, r.san) for r in brilliants]}"

        if name == "SicilianNajdorf":
            # 17. Nxd4 (ply 33) é recaptura trivial -> nunca Brilhante nem Ótimo
            nxd4 = rev.move_at(33)
            assert nxd4 is not None and nxd4.move_class not in (MoveClass.BRILHANTE, MoveClass.OTIMO)

        if name == "ItalianTrades":
            # 12... Bxb3 (ply 24) é troca normal -> sem explicação falsa de eliminação do defensor
            bxb3 = rev.move_at(24)
            assert bxb3 is not None
            assert "elimina o defensor" not in bxb3.explanation.lower()
            assert "eliminação do defensor" not in bxb3.tactical_themes


def test_classic_genuine_sacrifices_are_brilliant_with_real_stockfish(sf_engine, pt_lang):
    """Sacrifícios clássicos verdadeiros devem ser reconhecidos como Brilhante (!!)."""
    cases = [
        # Presente Grego autêntico (9. Bxh7+! Kxh7 10. Ng5+)
        ("Greek Gift", "r1bq1rk1/pp2nppp/2n1p3/2ppP3/3P4/P1PB1N2/2P2PPP/R1BQK2R w KQ - 1 9", "d3h7", 14, 1200),
        # Opera Game (16. Qb8+! Nxb8 17. Rd8#)
        ("Opera Game", "4kb1r/p2n1ppp/4q3/4p1B1/4P3/1Q6/PPP2PPP/2KR4 w k - 0 16", "b3b8", 14, None),
        # Mate de Légal (5. Nxe5! sacrifício passivo de dama)
        ("Legal Mate", "rn1qkbnr/ppp2p1p/3p2p1/4p3/2B1P1b1/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 5", "f3e5", 14, None),
        # Mate afogado clássico (Qg8+! M2 mesmo com Nf7+ M4)
        ("Smothered Mate", "5r1k/6pp/7N/8/8/1Q2q3/6PP/R6K w - - 0 1", "b3g8", 14, None),
        # Mate de Anastasia (Qxh7+! Kxh7 Rh3#)
        ("Anastasia Mate", "r4r1k/pp2Nppp/8/q7/8/3QR3/PPP2PPP/6K1 w - - 0 1", "d3h7", 14, None),
    ]

    for label, fen, uci, depth, elo in cases:
        mr, _ = _review_single_move(sf_engine, fen, uci, depth=depth, multipv=3, elo=elo)
        assert mr.move_class == MoveClass.BRILHANTE, f"{label}: esperado BRILHANTE, veio {mr.move_class} ({mr.explanation})"
        assert mr.is_sacrifice is True
        assert "sacrifício brilhante" in mr.explanation.lower()

    # Partida do Século (Byrne-Fischer 1956, 17... Be6!! — sacrifício tático genuíno sem mate imediato)
    bf_pgn = (
        "1. Nf3 Nf6 2. c4 g6 3. Nc3 Bg7 4. d4 O-O 5. Bf4 d5 6. Qb3 dxc4 7. Qxc4 c6 "
        "8. e4 Nbd7 9. Rd1 Nb6 10. Qc5 Bg4 11. Bg5 Na4 12. Qa3 Nxc3 13. bxc3 Nxe4 "
        "14. Bxe7 Qb6 15. Bc4 Nxc3 16. Bc5 Rfe8+ 17. Kf1"
    )
    bf_m = GameModel(pgn_io.read_games(bf_pgn)[0])
    mr_bf, _ = _review_single_move(sf_engine, bf_m.boards[-1].fen(), "g4e6", depth=15, multipv=3)
    assert mr_bf.move_class == MoveClass.BRILHANTE
    assert mr_bf.is_sacrifice is True


def test_bad_sacrifices_and_blunders_never_brilliant_with_real_stockfish(sf_engine, pt_lang):
    """Sacrifícios ruins e penduras sem compensação viram Erro grave (??), nunca Brilhante."""
    # 4. Bxf7+?? na Italiana sem compensação
    mr_bad_sac, _ = _review_single_move(
        sf_engine,
        "rnbqk2r/pppp1ppp/5n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
        "c4f7",
        depth=12,
        multipv=3,
    )
    assert mr_bad_sac.move_class == MoveClass.ERRO_GRAVE
    assert mr_bad_sac.is_sacrifice is False

    # Partida curta com pendura clara de dama das pretas (3... Qg5?? 4. Nxg5)
    pgn = "1. e4 e5 2. Nf3 Nc6 3. Nc3 Qg5 4. Nxg5 *"
    g = pgn_io.read_games(pgn)[0]
    m = GameModel(g)
    an = AnalysisJob(sf_engine, m.boards, depth=10, multipv=3, time_limit=5.0).run()
    assert an.completed

    rev = review_game(m.boards, m.moves, an.positions)
    assert rev.opening is not None
    assert len(rev.moves) == len(m.moves)
    assert len(rev.eval_points) == len(m.boards)
    assert 0.0 <= rev.white_accuracy <= 100.0 and 0.0 <= rev.black_accuracy <= 100.0
    assert rev.white_accuracy > rev.black_accuracy

    qg5 = rev.move_at(6)
    assert qg5 is not None and qg5.move_class in BAD_CLASSES
    assert qg5.move_class == MoveClass.ERRO_GRAVE
    assert qg5.is_sacrifice is False
    assert "dama" in qg5.explanation.lower()
    assert 6 in rev.key_moments

    # 4. Nxg5 captura dama completamente pendurada (0 defensores) -> NÃO deve inflar para Ótimo/Brilhante
    nxg5 = rev.move_at(7)
    assert nxg5 is not None and nxg5.move_class == MoveClass.MELHOR


def test_missed_win_and_only_move_classes_with_real_stockfish(sf_engine):
    """Valida classificação de Perdido (×) e Ótimo (!) em posições táticas reais."""
    # Oportunidade perdida (Perdido ×): tinha mate forçado com Bxh7+, joga Rxh7?? que ainda empata (+0.00, wp=0.50 >= 0.44)
    mr_missed, _ = _review_single_move(
        sf_engine,
        "r2q1rk1/ppp2ppp/2n5/3p4/6Q1/3B4/PPP2PP1/R4K1R w - - 0 1",
        "h1h7",
        depth=14,
        multipv=3,
    )
    assert mr_missed.move_class == MoveClass.PERDIDO
    assert "Bxh7+" in mr_missed.explanation


def test_i18n_review_english_default_and_catalog_parity():
    prev = get_language()
    try:
        set_language(DEFAULT_LANGUAGE)
        assert DEFAULT_LANGUAGE == "en"
        assert get_language() == "en"
        assert is_rtl("en") is False
        assert is_rtl("ar") is True
        assert class_label(MoveClass.BRILHANTE) == "Brilliant"
        assert class_label(MoveClass.ERRO_GRAVE) == "Blunder"

        b_fork = chess.Board("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 1")
        assert "fork" in (detect_move_motif(b_fork, chess.Move.from_uci("d5c7")) or "").lower()

        b_pin = chess.Board("4k3/8/2n5/8/8/8/4B3/4K3 w - - 0 1")
        assert "pins" in (detect_move_motif(b_pin, chess.Move.from_uci("e2b5")) or "").lower()

        all_keys = load_all_keys()
        assert list(all_keys.keys()) == list(LANGUAGES.keys()) == ["en", "pt", "es", "ru", "zh", "ar"]
        en_keys = all_keys["en"]
        assert len(en_keys) > 100
        for code, keys in all_keys.items():
            assert keys == en_keys, f"Key mismatch for {code}: missing={en_keys - keys}, extra={keys - en_keys}"

        set_language("pt")
        assert class_label(MoveClass.BRILHANTE) == "Brilhante"
        set_language("es")
        assert class_label(MoveClass.BRILHANTE) == "Brillante"
        set_language("ru")
        assert class_label(MoveClass.BRILHANTE) == "Блестящий"
        set_language("zh")
        assert class_label(MoveClass.BRILHANTE) == "妙手"
        set_language("ar")
        assert class_label(MoveClass.BRILHANTE) == "عبقرية"
    finally:
        set_language(prev)
