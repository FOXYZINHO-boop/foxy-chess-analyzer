"""Caminhos da aplicação e localização do executável do Stockfish."""
from __future__ import annotations
import os, shutil, sys
from pathlib import Path

APP_NAME = "FoxyChessAnalyzer"


def app_root() -> Path:
    """Raiz do projeto (ou pasta temporária do PyInstaller)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def pieces_dir() -> Path:
    return app_root() / "assets" / "pieces" / "cburnett"


def _is_engine_file(p: Path) -> bool:
    if not p.is_file() or not p.name.lower().startswith("stockfish"):
        return False
    if sys.platform == "win32":
        return p.suffix.lower() == ".exe"
    return p.suffix == "" and os.access(p, os.X_OK)


def find_stockfish(custom: str = "") -> str | None:
    """Ordem: caminho configurado, FOXY_STOCKFISH, engine/ do projeto, PATH."""
    for c in (custom, os.environ.get("FOXY_STOCKFISH", "")):
        if c and Path(c).is_file():
            return str(c)
    eng = app_root() / "engine"
    if eng.is_dir():
        found = sorted(p for p in eng.rglob("stockfish*") if _is_engine_file(p))
        if found:
            return str(found[0])
    return shutil.which("stockfish")
