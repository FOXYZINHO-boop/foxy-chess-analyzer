"""Gera o executável Windows (PyInstaller --windowed) com assets, base ECO e Stockfish + Copying.txt."""
from __future__ import annotations
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _generate_ico(out_ico: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from foxy.ui.app_icon import create_app_pixmap

    _app = QApplication.instance() or QApplication([])
    pm = create_app_pixmap(256)
    pm.save(str(out_ico), "ICO")


def main() -> int:
    eng_dir = ROOT / "engine" / "windows"
    if not eng_dir.is_dir() or not any(p.suffix.lower() == ".exe" for p in eng_dir.rglob("*.exe")):
        print("ERRO: Stockfish não encontrado em engine/windows. Rode primeiro: python scripts/fetch_stockfish.py")
        return 1

    ico_path = ROOT / "assets" / "foxy.ico"
    _generate_ico(ico_path)

    # Garante LICENSE GPLv3 na raiz (mesma licença do Stockfish e python-chess)
    lic = ROOT / "LICENSE"
    copying = next(eng_dir.rglob("Copying.txt"), None)
    if not lic.exists() and copying and copying.exists():
        shutil.copy2(copying, lic)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name", "FoxyChessAnalyzer",
        "--icon", str(ico_path),
        "--add-data", f"{ROOT / 'assets'};assets",
        "--add-data", f"{eng_dir};engine/windows",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--exclude-module", "PySide6.QtWebEngineQuick",
        "--exclude-module", "PySide6.QtPdf",
        "--exclude-module", "PySide6.QtPdfWidgets",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.QtQuick",
        "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.QtMultimedia",
        str(ROOT / "main.py"),
    ]
    print("Executando:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        return res.returncode

    dist_dir = ROOT / "dist" / "FoxyChessAnalyzer"
    for extra in (lic, copying, ROOT / "README.md", ROOT / "README.pt-BR.md", ROOT / "THIRD_PARTY_LICENSES.md"):
        if extra and extra.exists():
            shutil.copy2(extra, dist_dir / extra.name)

    zip_base = ROOT / "dist" / "FoxyChessAnalyzer-Windows"
    zip_path = shutil.make_archive(str(zip_base), "zip", root_dir=str(ROOT / "dist"), base_dir="FoxyChessAnalyzer")

    print(f"\nBuild concluído com sucesso em: {dist_dir}")
    print(f"Executável: {dist_dir / 'FoxyChessAnalyzer.exe'}")
    print(f"Pacote Release ZIP: {zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
