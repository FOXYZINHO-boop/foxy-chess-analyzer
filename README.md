# Foxy Chess Analyzer

**A free, lightweight, offline desktop chess game reviewer powered by Stockfish 19.**

> 🇧🇷 **[Leia este guia em Português (README.pt-BR.md)](README.pt-BR.md)**

> **Free & Non-Commercial License:** Foxy Chess Analyzer is **100% free** for personal, educational, and non-commercial use under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**. It **may not be used commercially or resold** without written permission. Third-party components remain under their own licenses — see [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).

![Foxy Chess Analyzer — Game Review](docs/screenshots/game_review.png)

## Why Foxy Chess Analyzer?

Studying your own chess games should be **free, fast, and unlimited**. Foxy Chess Analyzer is an **independent, source-available** desktop app designed to help chess players review their finished games and study positions locally on their own computer — with **no subscriptions, no daily review limits, no ads, and no paid AI APIs**.

> **Important disclaimer:** Foxy Chess Analyzer is an independent project inspired by modern game review workflows. It is **not** affiliated with, endorsed by, or reproducing the proprietary algorithm of Chess.com. All move classifications, accuracy estimates, and tactical explanations are generated locally by our own review engine (`foxy/review/`). This tool is strictly for **post-game study and analysis** — never for live game assistance.

---

## Features

- **Premium Dark UI Redesign:** Clean, distraction-free dark workspace tailored for long study sessions, with crisp typography, clear evaluation feedback, and intuitive controls.
- **6 Languages Built-In:** **English** (default on first launch), **Português**, **Español**, **Русский**, **简体中文**, and **العربية** (with full right-to-left / RTL layout support). Switch languages anytime right from the app.
- **5 Chess Piece Sets & 5 Board Color Themes:** Choose your favorite look in the live **Board & Pieces** preview selector — 5 piece sets (**Classic cburnett**, **Neo Tournament**, **Carved Wood**, **Minimalist Modern**, **Editorial Ink**) and 5 board color themes (**Classic Wood**, **Tournament Green**, **Ocean Slate**, **Walnut Dark**, **Obsidian Night**).
- **Wooden Chess Sound Effects:** Tactile wooden board audio for moves, captures, castling, check, promotion, and game end, complete with **volume slider and mute controls**.
- **Built-In Quick Guide:** Click the **book icon** in the top bar anytime for an interactive overview of controls, move badges, and study shortcuts.
- **Full Game Review (10 Move Classes):** Brilliant (`!!`), Great (`!`), Best (`★`), Excellent (`✓`), Good (`•`), Book (`B`), Inaccuracy (`?!`), Mistake (`?`), Miss (`×`), and Blunder (`??`), each with custom vector icons.
- **Non-Destructive Variation Exploration:** Play side-lines directly on the board to test "what if?" ideas without losing the main game or overwriting your cached Game Review — return to the main line anytime in one click.
- **Review My Mistakes Flashcard Trainer (`Ctrl+M`):** Turn your own blunders, mistakes, and misses from analyzed games into interactive puzzles with hints, solutions, and score tracking.
- **Performance & Opening Stats Dashboard (`Ctrl+T`):** Track your accuracy across **Opening / Middlegame / Endgame**, move quality breakdown, and top openings across all your analyzed games.
- **Interactive Evaluation Bar & Graph:** Smooth evaluation bar, clickable evaluation graph with hover tooltips, and clickable category pills to jump directly to every Blunder, Miss, Great, or Brilliant move.
- **Tactical Explanations (Deterministic, No Paid LLM):** Detects forks, absolute/relative pins, skewers, discovered attacks/checks, deflection/overloading, removing the defender, trapped pieces, hanging pieces (via real Static Exchange Evaluation), passed pawns, and forced mates directly from `python-chess` and Stockfish's principal variation. When no motif is certain, it honestly shows the evaluation change and Stockfish's recommended line.
- **Interactive 2D Board:** Drag-and-drop and click-to-move, smooth animations, **L-shaped arrows for knights**, and right-click study arrows and square highlights.
- **Zero-Friction Import & Local History:**
  - **1-click Sample Game** (*Opera Game*, 1858) to try Game Review immediately.
  - Dedicated **Paste PGN** tab (`Ctrl+V`) and `.pgn` file opener (`Ctrl+O`).
  - **Public Lichess API Import (`Ctrl+L`)** — import recent games by username or paste any Lichess game URL/ID with speed/result filters (**no login required**).
  - **Public Chess.com Import (`Ctrl+I`)** — uses only Chess.com's public API (**never asks for your password**), with filters by time control, result, and opponent.
  - **SQLite Local Database:** Reviewed games are saved locally; reopening a reviewed game loads instantly without re-running Stockfish.
  - **Visual Position Editor (FEN)** (`Ctrl+E`) and **Annotated PGN Export** (`Ctrl+S`).
- **3,865 ECO Openings:** Automatic opening detection using the CC0 `lichess-org/chess-openings` dataset.

---

## Easy Installation (No Programming Required — Windows)

If you just want to use the app without touching code or Python:

1. Go to the **[Latest Release page](https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/latest)** and download `FoxyChessAnalyzer-Windows.zip`.
2. Right-click the downloaded `.zip` file and choose **Extract All…**.
3. Open the extracted folder and double-click **`FoxyChessAnalyzer.exe`** (Stockfish 19, all 5 piece sets, wooden sounds, and the opening book are already bundled!).

> *Windows SmartScreen note:* Because this is a free community build without a paid code-signing certificate, Windows may show a "Windows protected your PC" warning the first time. Click **More info → Run anyway** (or build it yourself from source below).

---

## Quick User Guide

1. **Open the Built-In Quick Guide:** Click the **book icon** in the top bar anytime for a quick visual walkthrough of the interface.
2. **Try it right away:** Click **Sample** in the top toolbar to load Paul Morphy's *Opera Game*, then click **Analyze Game**.
3. **Analyze your own games:**
   - **Paste PGN:** Click **Paste PGN**, paste your game from Chess.com/Lichess, and click **Load & Analyze**.
   - **Lichess (`Ctrl+L`):** Click **Lichess**, type any public username or paste a Lichess game URL/ID (no login required), filter by speed/result, and double-click to import.
   - **Chess.com (`Ctrl+I`):** Click **Chess.com**, type your public username, choose a month, and double-click any game.
4. **Customize your board, language & audio:**
   - Switch between **6 languages** (English, Português, Español, Русский, 简体中文, العربية).
   - Pick from **5 piece sets** and **5 board color themes** (Classic Wood, Tournament Green, Ocean Slate, Walnut Dark, Obsidian Night) in the **Board & Pieces** selector.
   - Adjust wooden sound effects with the **volume and mute controls**.
5. **Navigate, explore & train:**
   - Use `←` / `→` / `Home` / `End` (or click the evaluation graph or move table) to step through the game.
   - Play moves off the main line directly on the board to explore **non-destructive variations** without losing your game or analysis, then click **Back to Main Line** anytime.
   - Open **Mistakes (`Ctrl+M`)** to practice flashcards built from your own blunders and mistakes, or **Stats (`Ctrl+T`)** to view accuracy by phase and top openings.
   - Click any classification pill (e.g. *Blunder*, *Miss*, *Great*, or *Brilliant*) to cycle through those moves.
   - **Right-click + drag** on the board to draw study arrows (automatically L-shaped for knights!). Hold `Ctrl` (blue), `Shift` (green), or `Alt` (red) for colors.
   - Press `F` to flip the board, `Space` to toggle live analysis, `Ctrl+,` for engine & audio settings (Fast / Balanced / Deep / Custom), and `F1` for all shortcuts.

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
- **Single-level variation exploration:** Playing off the main line opens a non-destructive side-line (preserving your main game and analysis), though nested multi-branch PGN variation trees are not yet persisted.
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

- **Foxy Chess Analyzer (original source code & original assets):** Licensed under the **PolyForm Noncommercial License 1.0.0** — see [`LICENSE`](LICENSE). Completely free for personal, educational, and non-commercial use; **commercial use and resale are prohibited**.
- **Third-party components:** Stockfish (GPLv3), python-chess (GPLv3), PySide6 (LGPLv3), requests (Apache-2.0), cburnett pieces (BSD/GPL/GFDL), and Lichess ECO openings (CC0) remain under their own respective licenses — see [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
