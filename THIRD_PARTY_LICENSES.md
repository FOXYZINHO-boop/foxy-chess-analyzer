# Licenses & Third-Party Credits

This document clearly separates **Foxy Chess Analyzer's original code and assets** from the **third-party open-source components** it depends on or bundles.

---

## 1. Foxy Chess Analyzer (Original Code & Original Assets)

- **Copyright:** Copyright 2026 FOXYZINHO-boop / Foxy Chess Analyzer Contributors
- **License:** **PolyForm Noncommercial License 1.0.0** — see [`LICENSE`](LICENSE)
- **Covers:**
  - Application source code, desktop UI & dark theme redesign, and multi-language localizations
  - Game review engine, tactical motif detection, and evaluation/classification logic (`foxy/review/`)
  - Original custom chess piece sets (**Neo Tournament**, **Carved Wood**, **Minimalist Modern**, and **Editorial Ink**)
  - Generated wooden chess sound effects (move, capture, castle, check, promotion, game end)

**Summary:** Foxy Chess Analyzer's original code and original assets are **100% free** for personal, educational, and non-commercial use. **Commercial use, resale, or redistribution for commercial gain is prohibited** without explicit written permission from the copyright holder.

---

## 2. Third-Party Components & Assets

Foxy Chess Analyzer relies on and/or bundles the following third-party components, each of which remains governed strictly by its own original license:

| Component | License | Source / Notes |
| :--- | :--- | :--- |
| **Stockfish** | GPLv3 | https://stockfishchess.org — downloaded via `scripts/fetch_stockfish.py`; Stockfish's `Copying.txt` is bundled alongside the engine binary in every release. |
| **python-chess** | GPLv3 | https://github.com/niklasf/python-chess |
| **PySide6 (Qt for Python)** | LGPLv3 | https://www.qt.io/qt-for-python |
| **requests** | Apache-2.0 | https://github.com/psf/requests |
| **cburnett chess pieces (SVG)** | BSD / GPL / GFDL | By Colin M. L. Burnett (via Lichess assets), used for the **Classic (cburnett)** piece set. |
| **Chess Openings (ECO)** | CC0 1.0 Public Domain | https://github.com/lichess-org/chess-openings — see [`assets/openings/LICENSE.txt`](assets/openings/LICENSE.txt). |

---

## 3. Notice on Third-Party License Terms

- The **PolyForm Noncommercial License 1.0.0** applies **only** to Foxy Chess Analyzer's original source code and original assets. It does **not** restrict, supersede, or alter the rights granted to you under the respective licenses of any third-party component listed above.
- **GPLv3 / LGPLv3 Notice:** Stockfish and `python-chess` are licensed under the **GNU General Public License v3.0 (GPLv3)**, and PySide6 is licensed under the **GNU Lesser General Public License v3.0 (LGPLv3)**. Because the PolyForm Noncommercial License 1.0.0 includes a noncommercial restriction that is not compatible with the GPLv3's requirement to allow commercial redistribution of a combined work, anyone wishing to redistribute prebuilt binaries or combined packages must respect both the noncommercial terms on Foxy's original work and the applicable GPLv3/LGPLv3 obligations (such as preserving notices, `Copying.txt`, and corresponding source availability for the third-party components).
- You are always free to obtain, use, modify, and redistribute Stockfish, `python-chess`, PySide6, `requests`, `cburnett` pieces, and `lichess-org/chess-openings` independently under their own respective licenses.
