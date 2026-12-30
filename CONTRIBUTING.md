# Contributing to Foxy Chess Analyzer

Thank you for your interest in contributing to **Foxy Chess Analyzer**! Whether you are a chess player reporting a misclassified move or a developer improving the UI or engine layer, every contribution helps keep chess study free and open.

## Ways to Contribute
- **Report bugs or weird move classifications:** Open an Issue with the game PGN, move number, expected class, and what Foxy reported.
- **Improve the move classifier (`foxy/review/`):** Add tactical motifs, refine sacrifice edge cases, or contribute real test positions to `tests/test_review.py`.
- **UI & Translations:** Help improve or expand the 6 built-in languages (`en`, `pt`, `es`, `ru`, `zh`, `ar`, including RTL layout) or polish UX.
- **Linux / macOS packaging:** Help test and automate builds on other platforms.

## Architecture Rules
1. **Keep the core Qt-free:** `foxy/engine.py`, `foxy/analysis_job.py`, `foxy/evalutil.py`, `foxy/game.py`, `foxy/pgn_io.py`, `foxy/storage.py`, `foxy/chesscom.py`, `foxy/sound.py`, and everything inside `foxy/review/` must **never** import Qt (`PySide6`). Qt lives only in `foxy/ui/` and `foxy/analysis_service.py`.
2. **Real Stockfish tests:** Never mock Stockfish evaluations as if they were real engine results. Engine/review tests use the real Stockfish binary (and skip cleanly if absent).
3. **Honest tactical explanations:** Only report a tactical motif when deterministically confirmed by `python-chess` / Stockfish PV. Never invent explanations.
4. **Independent identity:** Never claim the classifier reproduces Chess.com's proprietary algorithm.

## Local Setup & Testing
```bash
pip install -r requirements-dev.txt
python scripts/fetch_stockfish.py
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
```
On Windows PowerShell:
```powershell
$env:QT_QPA_PLATFORM="offscreen"
python -m pytest -q tests
```

## Pull Requests
1. Fork the repository and create a focused branch (`fix/...` or `feat/...`).
2. Make sure `pytest -q tests` passes cleanly.
3. Open a Pull Request describing what changed and why.

## License
Foxy Chess Analyzer is licensed under the **GNU General Public License v3.0 (GPLv3)** — see [`LICENSE`](LICENSE). By submitting a contribution, you agree that your work will be licensed under the same GNU GPLv3 terms.
