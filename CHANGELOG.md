# Changelog

All notable changes to **Foxy Chess Analyzer** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Changed
- **Main Window UI & Board Polish:**
  - **Docked Evaluation Bar:** Moved the vertical evaluation bar directly beside the left edge of the board (~10 px gap, aligned vertically to ranks 8 and 1 across window resizes and Arabic RTL) with a slightly wider (`40 px`) layout and bolder `11 px` readout for easier glancing.
  - **Outer Board Coordinates:** Moved rank (`1–8`) and file (`a–h`) labels into subtle outer gutters around the 64 squares (`foxy/ui/board.py`), eliminating overlap with piece SVGs (including black pieces on the bottom rank and in Flip mode).
  - **Analysis Progress & Cancel Hierarchy:** Made the full-game progress bar taller (`24 px`, formatted cleanly as `87% · 119/137 · 00:09`) as the primary highlight during analysis, paired with a compact secondary outlined **Cancel Analysis** button beside it.
  - **PV Evaluation Badges:** Styled Stockfish principal-variation scores inside high-contrast color-tinted pills before each move sequence (green for White+, red for Black+, neutral for equal).
  - **Navigation Buttons, Arrows & Toolbar Grouping:** Increased footer navigation button height (`34 px`) with crisp 2× HiDPI vector transport icons, balanced best-move arrow opacity and proportions, and added a subtle vertical divider in the top toolbar separating import actions from review/export actions.

---

## [2.4.3] - 2026-12-31

### Changed
- **Game Review Panel Redesign:** Rebuilt the Review panel (`foxy/ui/review_panel.py` and `foxy/ui/theme.py`) with a cleaner, modern layout inspired by Chess.com Game Review while preserving 100% of Foxy's identity and features:
  - Placed the interactive **Evaluation Graph** at the very top of the panel (LTR-pinned with colored move markers).
  - Aligned **Players**, **Accuracy**, and **Foxy Rating** in a unified 4-column header (`Label | White | Center | Black`) featuring elided player names with crisp SVG pawn avatars, high-contrast light/dark accuracy pills, and LTR-isolated Foxy Rating intervals with tooltips.
  - Kept the compact **Foxy Coach** card visible above the fold at `1280×720` with Blind Retry and Reveal controls intact.
  - Replaced the bordered 2-column classification grid with a clean, boxless single-column vertical list of all 10 move categories, featuring category-colored counts, centered circular SVG badges, subtle hover highlights, and 0 px column alignment with the header above.
- **Full 6-Language i18n & RTL Support:** Added `"review.players"` and `"review.accuracy"` across all 6 locales (`en`, `pt`, `es`, `ru`, `zh`, `ar` — 708 synchronized keys) and verified `1280×720` layout parity in English, Portuguese, and Arabic RTL.

---

## [2.4.2] - 2026-12-31

### Changed
- **Foxy Game Rating V2 (Hybrid Poly-Ridge + Shallow GBDT):** Upgraded the offline rating estimator from the 7-feature linear Ridge model (V1) to a compact (~32.6 KB) pure-Python **Hybrid Poly-Ridge + Shallow GBDT** model (`schema_version: 2`) using **41 single-side features** (error severity percentiles and blunder tiers, opening/middlegame/endgame phase performance and ECO book depth, move consistency, and MultiPV critical/competitive position accuracy), calibrated on the 1,280-game Stockfish 19 dataset (`depth=14`, `multipv=3`, zero player/game leakage).
  - **Unseen-Player Accuracy (`N=640` sides, 428 unseen players):** Overall MAE improved from `337.1 → 282.3` (`−54.8 Elo`), RMSE `401.4 → 343.6` (`−57.8 Elo`), Pearson `r` `0.461 → 0.651`, `R²` `0.212 → 0.422` (2×), and empirical coverage `71.6% → 77.2%` with narrower uncertainty intervals (`±449.5 → ±419.0`), while cutting tail bias by `−118 Elo` (`<1200`) and `−126 Elo` (`>=1800`).
  - Stays 100% offline and pure Python with zero new runtime dependencies, and remains fully compatible with existing SQLite cached games.

### Fixed
- **Piece-Drag Frame Rate Optimization:** Added a DPR-aware static board backing cache, dirty-rect partial repaints during piece drags and animations (~18–22× faster steady drag frames on high-polling-rate mice), legal-target caching, and skipped redundant synchronous SQLite writes and full move-tree rebuilds when replaying an existing move.
- **Board Interaction & Drag Stability:** Right-click, `Escape`, window focus loss, and position changes now cleanly cancel an active piece drag (preventing stuck floating pieces); deduplicated promotion target dots and fixed en-passant capture rings.
- **Analysis & Engine Stability:** Fixed full-game analysis cancellation dropping `job_cancelled` (which could leave the progress bar visible) and prevented silent drops when Stockfish fails to start; fixed a thread-safety race in `StockfishEngine` `Threads`/`Hash` option updates; prevented duplicate `EvalGraph` drag signals; cleared stale Blind Retry state on UI refreshes; and stopped lingering debounce/animation timers on dialog close.

---

## [2.4.1] - 2026-12-31

### Added
- **Foxy Game Rating (100% Offline):** Added per-side statistical game rating estimates with an uncertainty interval (e.g., `1520 (1070–1970)`) for White and Black inside the Review panel.
  - Calibrated offline on 1,280 public rated games across `bullet`, `blitz`, `rapid`, and `classical` using Stockfish 19 (`depth=14`, `multipv=3`), excluding ECO opening book moves and forced single-legal moves.
  - Automatically hides the estimate (`N/A`) when a side has fewer than 10 informative moves, and safely falls back to Blitz when a PGN omits the `TimeControl` header.
  - Includes a transparent tooltip noting that Foxy Game Rating is Foxy Chess Analyzer's own independent statistical estimate (not Chess.com's proprietary formula).
- **Full 6-Language i18n & RTL Support:** Expanded all 6 locales (`en`, `pt`, `es`, `ru`, `zh`, `ar`) to 706 synchronized keys, with Unicode LTR isolation so rating intervals stay properly formatted in Arabic RTL.
- **Zero-Migration Compatibility:** Previously analyzed games saved in SQLite automatically display Foxy Game Rating from cached evaluations without re-running Stockfish.

---

## [2.3.0] - 2026-12-30

### Added
- **Blind Retry ("Try Again" before spoiler):** On bad moves (`Inaccuracy`, `Mistake`, `Miss`, `Blunder`), Foxy Coach now hides the best move, the green board arrow, and Stockfish PV lines until you find the move yourself via **Try again** or click **Reveal solution**.
- **Concrete Opponent Refutations:** Explanations for weak moves now cite the opponent's concrete punishing reply from Stockfish's PV (e.g., showing `4. dxe5` against `3...Bg4`) alongside a spoiler-free blind explanation (`MoveReview.blind_explanation`).
- **Spaced Repetition (SRS) & Tactical Theme Filters (`Ctrl+M`):**
  - Added a backwards-compatible `mistake_srs` SQLite table with lightweight SM-2 scheduling (`solved`, `hint`, `failed`), automatic due-first prioritization, streak tracking, and next-review intervals.
  - Added tactical theme classification and filtering (*Hanging piece, Fork, Pin, Skewer, Discovered attack, Checkmate/Mate threat, Deflection/Sacrifice, Positional/Other*) plus a **Due only (SRS)** toggle and debounced player search.
- **Accuracy Over Time Chart & Date Period Filters (`Ctrl+T`):**
  - Added a custom `QPainter` `AccuracyChart` showing chronological accuracy trends, win/draw/loss color-coded game markers, dashed period average line, hover tooltips, and LTR pinning in Arabic RTL.
  - Added date range filters (*All time, Last 7 days, Last 30 days, Last 90 days, Last year*) with PGN `Date` and SQLite `created_at` fallback.
- **Full 6-Language i18n Parity:** Expanded all 6 locales (`en`, `pt`, `es`, `ru`, `zh`, `ar`) to 697 synchronized keys.

### Changed
- **Foxy Coach Typography:** Increased `#coach_text` to `15px`, regular weight (`400`), and high-contrast `#f1f5f9` with a wrap-safe `_WrappingLabel` so multi-line explanations never clip at 1280×720.
- **Brilliant (`!!`) Calibration:** Refined active piece-for-pawns sacrifice detection (e.g., Paul Morphy's `10. Nxb5!` alongside `16. Qb8+!!` in the Opera Game) while keeping zero false positives across control games.

### Fixed
- **Skewer False Positives:** `_detect_skewer` no longer flags a skewer when the attacking piece can be captured profitably or when all legal replies capture it (such as `16. Qb8+ Nxb8`); forced-capture checkmate sacrifices are now prioritized and explained accurately even without MultiPV.

---

## [2.2.0] - 2026-12-30

### Added
- **Foxy Coach (100% Offline Move Explainer):** Minimalist fox mascot with 4 mood SVGs (*happy, calm, thinking, surprised*) and natural multi-variant move explanations across all 6 languages — diagnosing hung pieces with exact squares, tactical refutations, king safety drops, passed pawns, forced mates, and practical game-state context with zero paid LLM APIs.
- **10 Redesigned Pure-Vector Classification Badges:** Original, font-independent circular SVGs in `assets/badges/` with 2× supersampled `QSvgRenderer` caching, crisp from 13 px to 28 px.
- **Clean & Classic Wooden Sound Packs:** New studio-clean, hiss-free wooden sound effects generated via ElevenLabs with DSP cleanup in `assets/sounds/clean/` while preserving the original Classic Wood pack intact; added Settings selectors for **Sound pack**, independent **Capture sound (New vs. Old)**, and live **Test / Test capture** buttons.
- **Multi-Level Persisted Variation Trees & PGN Round-Trip:** Unlimited sibling branches and nested subvariations (`chess.pgn.Game`/`GameNode`), custom `MoveTreeWidget`, right-click **Promote / Delete / Truncate** actions without corrupting the main line or cached Game Review, backwards-compatible SQLite persistence (`variations_pgn`), and full nested `( ... )` PGN export/re-import (`Ctrl+S`).
- **About & License Dialog:** Added `Help → About…` with version info, GNU GPLv3 summary, expandable full `LICENSE` viewer, and third-party attributions.

### Changed
- **License Migration to GNU GPLv3:** Migrated `LICENSE`, documentation, packaging, and About dialog to the **GNU General Public License v3.0 (GPLv3)** for full legal compatibility with Stockfish and `python-chess`.
- **Dark Theme & Layout Polish:** Consolidated theme tokens in `foxy/ui/theme.py`, balanced vertical splitter for 1280×720 screens, added scrollable Settings dialog for 720p displays, and refined Arabic RTL mirroring with strict LTR isolation for board, notation, graphs, and transport controls.

### Fixed
- **Stockfish & SQLite Stability:** Eliminated stale live-analysis/job overwrites, orphan Stockfish processes on exit/cancel, SQLite connection leaks (`_session()` context manager + WAL + `busy_timeout`), N+1 queries, `QThread` abort crashes on dialog close, UTF-16/corrupt PGN edge cases, and global shortcut interference while typing.

---

## [2.0.0] - 2026-12-21

### Added
- **Premium Obsidian Dark UI Redesign:** Modernized toolbar, cards, tabs, buttons, and visual hierarchy.
- **6 Languages Built-In:** English (default on first launch), Português, Español, Русский, 简体中文, and العربية (with RTL layout support) plus quick language switcher in the toolbar.
- **5 Chess Piece Sets & 5 Board Color Themes:** Added **Neo Tournament**, **Carved Wood**, **Minimalist Modern**, and **Editorial Ink** alongside **Classic cburnett**, plus 5 board color palettes with live preview selector.
- **Wooden Chess Sound Effects:** Tactile wooden audio for moves, captures, castling, check, promotion, and game end with volume slider and mute toggle.
- **Public Lichess API Import (`Ctrl+L`):** Import recent games by public username or game URL/ID with speed and result filters (no login required).
- **Review My Mistakes Flashcard Trainer (`Ctrl+M`):** Interactive puzzle practice generated from your own analyzed blunders, mistakes, and misses.
- **Performance & Opening Stats Dashboard (`Ctrl+T`):** Aggregated accuracy by game phase (*Opening / Middlegame / Endgame*), move class counts, and top openings.
- **Non-Destructive Side-Line Exploration:** Explore off-line moves on the board with a **Back to Main Line** banner without losing cached Game Review data.
- **Built-In Quick Guide (`F1` / Book Icon):** Interactive localized guide covering controls, move badges, and study shortcuts.

---

## [1.0.0] - 2026-12-21

### Added
- **Initial Public Release of Foxy Chess Analyzer:** Free, lightweight, offline desktop chess reviewer built with Python 3.12, PySide6, `python-chess`, Stockfish 19 (UCI), and SQLite.
- **Interactive 2D Chessboard:** `cburnett` SVG pieces, drag-and-drop and click-to-move with promotion dialog, board flip (`F`), smooth animations, L-shaped knight arrows, and right-click study arrows/highlights.
- **Live & Full-Game Stockfish Analysis:** MultiPV engine analysis with in-memory EPD cache, cancellation, auto-restart, Fast/Balanced/Deep/Custom presets, animated evaluation bar, and progress/ETA tracking.
- **Deterministic Game Review Engine:** 10 move classifications based on Expected Points (win probability), MultiPV, real Static Exchange Evaluation (SEE), sacrifice verification, game phase detection, estimated White/Black accuracy, interactive evaluation graph, key moments, and 3,865 CC0 ECO openings.
- **Import, Export & Local History:** Paste PGN (`Ctrl+V`), open `.pgn` (`Ctrl+O`), public Chess.com API import (`Ctrl+I`, no password required), FEN import & visual Position Editor (`Ctrl+E`), annotated PGN export (`Ctrl+S`), 1-click *Opera Game* sample, local SQLite cache/history (`Ctrl+H`), and Windows standalone PyInstaller build.

---

[2.4.3]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v2.4.3
[2.4.2]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v2.4.2
[2.3.0]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v2.3.0
[2.2.0]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v2.2.0
[2.0.0]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v2.0.0
[1.0.0]: https://github.com/FOXYZINHO-boop/foxy-chess-analyzer/releases/tag/v1.0.0
