# Licenses & Third-Party Credits

This document summarizes the **GNU General Public License v3.0 (GPLv3)** license of **Foxy Chess Analyzer** and attributes all **third-party open-source components** it depends on or bundles.

---

## 1. Foxy Chess Analyzer (Original Code & Original Assets)

- **Copyright:** Copyright © 2026 FOXYZINHO-boop / Foxy Chess Analyzer Contributors
- **License:** **GNU General Public License v3.0 (GPLv3)** — see [`LICENSE`](LICENSE)
- **Covers:**
  - Application source code, desktop UI & dark theme design, and 6-language localizations
  - Game review engine, tactical motif detection, and evaluation/classification logic (`foxy/review/`)
  - Original custom chess piece sets (**Neo Tournament**, **Carved Wood**, **Minimalist Modern**, and **Editorial Ink**)
  - Generated wooden chess sound effects (move, capture, castle, check, promotion, game end)

**Summary:** Foxy Chess Analyzer is free and open-source software licensed under the **GNU General Public License v3.0 (GPLv3)**. You are free to use, study, share, modify, and redistribute it (including in binary form) under the terms of the GPLv3, provided that you preserve copyright and license notices and make corresponding source code available under the same license.

---

## 2. Third-Party Components & Assets

Foxy Chess Analyzer relies on and/or bundles the following third-party components, each of which remains governed by its own original license:

| Component | License | Source / Notes |
| :--- | :--- | :--- |
| **Stockfish** | GPLv3 | https://stockfishchess.org — downloaded via `scripts/fetch_stockfish.py`; Stockfish's `Copying.txt` is bundled alongside the engine binary in every release. |
| **python-chess** | GPLv3 | https://github.com/niklasf/python-chess |
| **PySide6 (Qt for Python)** | LGPLv3 | https://www.qt.io/qt-for-python |
| **requests** | Apache-2.0 | https://github.com/psf/requests |
| **cburnett chess pieces (SVG)** | BSD / GPL / GFDL | By Colin M. L. Burnett (via Lichess assets), used for the **Classic (cburnett)** piece set. |
| **Chess Openings (ECO)** | CC0 1.0 Public Domain | https://github.com/lichess-org/chess-openings — see [`assets/openings/LICENSE.txt`](assets/openings/LICENSE.txt). |

---

## 3. GPLv3 Compatibility & Redistribution Terms

- **Full GPLv3 Compatibility:** Foxy Chess Analyzer's original code and assets are licensed under **GNU GPLv3**, making the combined application fully license-compatible with **Stockfish (GPLv3)**, **python-chess (GPLv3)**, **PySide6 (LGPLv3)**, **requests (Apache-2.0)**, **cburnett chess pieces (BSD/GPL/GFDL)**, and **lichess-org/chess-openings (CC0 1.0)**.
- **Redistribution Obligations:** Every binary release package (such as `FoxyChessAnalyzer-Windows.zip`) includes [`LICENSE`](LICENSE) (full GNU GPLv3 text), Stockfish's `Copying.txt`, and this [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) file. Anyone redistributing Foxy Chess Analyzer or modified builds must preserve all copyright and license notices (`LICENSE`, `Copying.txt`, `THIRD_PARTY_LICENSES.md`) and comply with GPLv3 Section 6 by providing corresponding source code (e.g., via https://github.com/FOXYZINHO-boop/foxy-chess-analyzer and Stockfish's corresponding source).
- **Independent Third-Party Rights:** You are always free to obtain, use, modify, and redistribute Stockfish, `python-chess`, PySide6, `requests`, `cburnett` pieces, and `lichess-org/chess-openings` independently under their own respective licenses.
