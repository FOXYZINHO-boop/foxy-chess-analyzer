# Foxy Chess Analyzer

**A free, lightweight, offline desktop chess game reviewer powered by Stockfish 19.**

> 🇧🇷 **[Leia este guia em Português (README.pt-BR.md)](README.pt-BR.md)**

![Foxy Chess Analyzer — Game Review](docs/screenshots/game_review.png)

## Why Foxy Chess Analyzer?

Studying your own chess games should be **free, fast, and unlimited**. Foxy Chess Analyzer is an **independent, open-source** desktop app designed to help chess players review their finished games and study positions locally on their own computer — with **no subscriptions, no daily review limits, no ads, and no paid AI APIs**.

> **Important disclaimer:** Foxy Chess Analyzer is an independent open-source project inspired by modern game review workflows. It is **not** affiliated with, endorsed by, or reproducing the proprietary algorithm of Chess.com. All move classifications, accuracy estimates, and tactical explanations are generated locally by our own open-source engine (`foxy/review/`). This tool is strictly for **post-game study and analysis** — never for live game assistance.

---

## Features

- **Full Game Review (10 Move Classes):** Brilliant (`!!`), Great (`!`), Best (`★`), Excellent (`✓`), Good (`•`), Book (`B`), Inaccuracy (`?!`), Mistake (`?`), Miss (`×`), and Blunder (`??`), each with custom vector icons.
- **Interactive Evaluation Bar & Graph:** Smooth evaluation bar, clickable evaluation graph with hover tooltips, and clickable category pills to jump directly to every Blunder, Miss, Great, or Brilliant move.
- **Tactical Explanations (Deterministic, No Paid LLM):** Detects forks, absolute/relative pins, skewers, discovered attacks/checks, deflection/overloading, removing the defender, trapped pieces, hanging pieces (via real Static Exchange Evaluation), passed pawns, and forced mates directly from `python-chess` and Stockfish's principal variation. When no motif is certain, it honestly shows the evaluation change and Stockfish's recommended line.
- **Clean 2D Board (cburnett SVG):** Drag-and-drop and click-to-move, smooth animations, **L-shaped arrows for knights**, right-click study arrows and square highlights, and crisp chess sound effects (move, capture, castle, check).
- **Zero-Friction Import & Local History:**
  - **1-click Sample Game** (*Opera Game*, 1858) to try Game Review immediately.
  - Dedicated **Paste PGN** tab (`Ctrl+V`) and `.pgn` file opener (`Ctrl+O`).
  - **Public Chess.com Import** (`Ctrl+I`) — uses only Chess.com's public API (**never asks for your password**), with filters by time control, result, and opponent.
  - **SQLite Local Database:** Reviewed games are saved locally; reopening a reviewed game loads instantly without re-running Stockfish.
  - **Visual Position Editor (FEN)** (`Ctrl+E`) and **Annotated PGN Export** (`Ctrl+S`).
- **3,865 ECO Openings:** Automatic opening detection using the CC0 `lichess-org/chess-openings` dataset.

---

## Easy Installation (No Programming Required — Windows)

If you just want to use the app without touching code or Python:

1. Go to the **[Releases page](https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases)** and download `FoxyChessAnalyzer-Windows.zip`.
2. Right-click the downloaded `.zip` file and choose **Extract All…**.
3. Open the extracted folder and double-click **`FoxyChessAnalyzer.exe`** (Stockfish 19, pieces, sounds, and opening book are already bundled!).

> *Windows SmartScreen note:* Because this is a free community build without a paid code-signing certificate, Windows may show a "Windows protected your PC" warning the first time. Click **More info → Run anyway** (or build it yourself from source below).

---

## Quick User Guide

1. **Try it right away:** Click **Exemplo** in the top toolbar to load Paul Morphy's *Opera Game*, then click **Analisar partida**.
2. **Analyze your own games:**
   - **Paste PGN:** Click **Colar PGN**, paste your game from Chess.com/Lichess, and click **Carregar e analisar**.
   - **Chess.com:** Click **Chess.com**, type your public username, choose a month, and double-click any game.
3. **Navigate & study:**
   - Use `←` / `→` / `Home` / `End` (or click the evaluation graph or move table) to step through the game.
   - Click any classification pill (e.g. *Erro grave* or *Ótimo*) to cycle through those moves.
   - **Right-click + drag** on the board to draw study arrows (automatically L-shaped for knights!). Hold `Ctrl` (blue), `Shift` (green), or `Alt` (red) for colors.
   - Press `F` to flip the board, `Space` to toggle live analysis, `Ctrl+,` for engine settings (Fast / Balanced / Deep / Custom), and `F1` for all shortcuts.

---

## How Move Classification Works

Instead of raw centipawn drops, Foxy evaluates each move using an **Expected Points (Win Probability)** model combined with **Stockfish 19 MultiPV**, **Static Exchange Evaluation (SEE)**, and **game phase** (*Opening / Middlegame / Endgame*):

| Class | Symbol | Criteria Summary |
| :--- | :---: | :--- |
| **Book** | `B` | Known opening theory from the CC0 ECO book (up to ply 24) |
| **Brilliant** | `!!` | Genuine material sacrifice verified by SEE (filtering pre-existing tension, trivial recaptures, and equal counter-captures), confirmed by Stockfish's PV and superior to calm alternatives |
| **Great** | `!` | Critical/only move significantly better than the 2nd-best MultiPV line (filtering trivial recaptures and free-piece captures) |
| **Best** | `★` | Top engine move or `≤ 0.2%` expected points loss |
| **Excellent** | `✓` | `≤ 2%` expected points loss |
| **Good** | `•` | `≤ 5%` expected points loss |
| **Inaccuracy** | `?!` | `5% – 10%` expected points loss |
| **Mistake** | `?` | `10% – 20%` expected points loss |
| **Miss** | `×` | Missed a clear winning advantage (`≥ 72%`) or forced mate while staying playable (`≥ 44%`) |
| **Blunder** | `??` | `> 20%` expected points loss or allowed a forced checkmate |

All thresholds live in [`foxy/review/criteria.py`](foxy/review/criteria.py) and are fully configurable.

---

## Known Limitations

We prefer to be upfront about what Foxy does **not** do yet:
- **No variation tree yet:** Playing a move off the main line while exploring replaces the remaining moves in the current view (the saved game in SQLite is not overwritten).
- **No direct Lichess API import yet:** You can analyze Lichess games by pasting their PGN or opening a `.pgn` file; direct Lichess import is planned.
- **Interface language:** Currently the UI is in Brazilian Portuguese (`pt-BR`); English UI localization is planned.
- **Prebuilt binaries:** Ready-to-run releases are currently built for **Windows 10/11 (64-bit)**. Linux and macOS users can run from source with Python 3.12.
- **Analysis only:** No "play vs bot" mode, and never intended for live games.

---

## Running from Source (Developers)

Requirements: **Python 3.12+**

```bash
git clone https://github.com/FOXYZINHO-boop/foxy-chess-analyzer.git
cd foxy-chess-analyzer
pip install -r requirements-dev.txt
python scripts/fetch_stockfish.py
python main.py
```

### Run the Test Suite
```powershell
# Windows PowerShell
$env:QT_QPA_PLATFORM="offscreen"
python -m pytest -q tests
```
```bash
# Linux / macOS
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
```

### Build Windows Package
```bash
python scripts/build_windows.py
```

---

## Contributing

Contributions, bug reports, tactical test positions, and translations are very welcome! Please read **[CONTRIBUTING.md](CONTRIBUTING.md)** to get started.

## Licenses

- **Foxy Chess Analyzer** is licensed under the **GNU General Public License v3.0 (GPLv3)** — see [`LICENSE`](LICENSE).
- Third-party components (Stockfish GPLv3, python-chess GPLv3, PySide6 LGPLv3, cburnett pieces, Lichess CC0 ECO openings) are documented in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
