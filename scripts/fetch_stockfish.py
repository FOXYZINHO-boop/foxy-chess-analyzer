"""Baixa o Stockfish oficial (GitHub) para engine/<so>/. Uso: python scripts/fetch_stockfish.py [--tag sf_19]"""
import argparse, io, json, sys, tarfile, urllib.request, zipfile
from pathlib import Path

API = "https://api.github.com/repos/official-stockfish/Stockfish/releases/"
PREF = {  # ordem de preferência (o i3-10100F suporta AVX2)
    "win32": ["windows-x86-64-avx2", "windows-x86-64-bmi2", "windows-x86-64-modern", "windows-x86-64-universal"],
    "linux": ["linux-x86-64-avx2", "linux-x86-64-modern", "linux-x86-64-universal"],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="latest")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    plat = "win32" if sys.platform == "win32" else "linux"
    dest = Path(__file__).resolve().parent.parent / "engine" / ("windows" if plat == "win32" else "linux")
    if dest.exists() and any(dest.rglob("stockfish*")) and not a.force:
        print("Stockfish já presente em", dest, "(use --force para baixar de novo)")
        return
    url = API + ("latest" if a.tag == "latest" else f"tags/{a.tag}")
    rel = json.load(urllib.request.urlopen(url, timeout=30))
    assets = {x["name"]: x["browser_download_url"] for x in rel["assets"]}
    choice = next((n for p in PREF[plat] for n in assets if p in n and n.endswith((".zip", ".tar.gz", ".tar"))), None)
    if not choice:
        sys.exit("Nenhum build compatível encontrado: " + ", ".join(assets))
    print("Release", rel["tag_name"], "->", choice)
    data = urllib.request.urlopen(assets[choice], timeout=300).read()
    dest.mkdir(parents=True, exist_ok=True)
    if choice.endswith(".zip"):
        zipfile.ZipFile(io.BytesIO(data)).extractall(dest)
    else:
        tarfile.open(fileobj=io.BytesIO(data)).extractall(dest)
    for p in dest.rglob("stockfish*"):
        if p.is_file() and not p.suffix:
            p.chmod(0o755)
    print("Instalado em", dest, "(licença GPLv3 em Copying.txt, mantenha junto do binário)")


if __name__ == "__main__":
    main()
