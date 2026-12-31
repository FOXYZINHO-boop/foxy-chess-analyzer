"""Baixa o Stockfish oficial (GitHub) para engine/<so>/. Uso: python scripts/fetch_stockfish.py [--tag sf_19]"""
import argparse, io, json, sys, tarfile, urllib.request, zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Set

API = "https://api.github.com/repos/official-stockfish/Stockfish/releases/"
USER_AGENT = "FoxyChessAnalyzer-FetchStockfish/1.0"
_NON_BINARY_SUFFIXES = {".txt", ".md", ".tar", ".gz", ".zip", ".json", ".py", ".sh"}
PREF = {  # ordem de preferência
    "win32": [
        "windows-x86-64-avx2",
        "windows-x86-64-sse41-popcnt",
        "windows-x86-64-bmi2",
        "windows-x86-64-modern",
        "windows-x86-64",
        "windows-x86-64-universal",
    ],
    "linux": [
        "ubuntu-x86-64-avx2",
        "ubuntu-x86-64-sse41-popcnt",
        "ubuntu-x86-64",
        "linux-x86-64-avx2",
        "linux-x86-64-sse41-popcnt",
        "linux-x86-64-modern",
        "linux-x86-64-universal",
        "linux-x86-64",
    ],
}


def read_linux_cpu_flags(cpuinfo_path: Path = Path("/proc/cpuinfo")) -> Set[str]:
    """Lê flags da CPU a partir de /proc/cpuinfo no Linux (conjunto vazio se indisponível)."""
    flags: Set[str] = set()
    try:
        text = cpuinfo_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return flags
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        if key.strip().lower() in {"flags", "features"}:
            flags.update(tok.strip().lower() for tok in val.split() if tok.strip())
    return flags


def linux_preferences(cpu_flags: Optional[Set[str]] = None) -> List[str]:
    """Filtra PREF['linux'] de acordo com as instruções suportadas pela CPU."""
    flags = read_linux_cpu_flags() if cpu_flags is None else {f.lower() for f in cpu_flags}
    has_avx2 = "avx2" in flags
    has_sse41_popcnt = ("sse4_1" in flags or "sse4.1" in flags) and "popcnt" in flags
    prefs: List[str] = []
    for pat in PREF["linux"]:
        if "avx2" in pat and not has_avx2:
            continue
        if ("sse41-popcnt" in pat or "modern" in pat) and not has_sse41_popcnt:
            continue
        prefs.append(pat)
    return prefs


def _strip_archive_ext(name: str) -> Optional[str]:
    low = name.lower()
    for ext in (".tar.gz", ".tar", ".zip"):
        if low.endswith(ext):
            return low[: -len(ext)]
    return None


def select_asset(asset_names: Iterable[str], preferences: Iterable[str]) -> Optional[str]:
    """Seleciona o primeiro asset de arquivo compatível sem colisões de substring (ex.: avx2 vs genérico)."""
    stems = []
    for name in asset_names:
        stem = _strip_archive_ext(name)
        if stem is not None:
            stems.append((name, stem))
    for pat in preferences:
        pat_low = pat.lower()
        for name, stem in stems:
            if stem == pat_low or stem.endswith("-" + pat_low):
                return name
    return None


def _is_extracted_binary(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() not in _NON_BINARY_SUFFIXES


def _fetch_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _fetch_bytes(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="latest")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    plat = "win32" if sys.platform == "win32" else "linux"
    dest = Path(__file__).resolve().parent.parent / "engine" / ("windows" if plat == "win32" else "linux")
    if dest.exists() and any(_is_extracted_binary(p) for p in dest.rglob("stockfish*")) and not a.force:
        print("Stockfish já presente em", dest, "(use --force para baixar de novo)")
        return
    url = API + ("latest" if a.tag == "latest" else f"tags/{a.tag}")
    rel = _fetch_json(url, timeout=30)
    assets = {x["name"]: x["browser_download_url"] for x in rel["assets"]}
    prefs = PREF["win32"] if plat == "win32" else linux_preferences()
    choice = select_asset(assets.keys(), prefs)
    if not choice:
        sys.exit("Nenhum build compatível encontrado: " + ", ".join(assets))
    print("Release", rel["tag_name"], "->", choice)
    data = _fetch_bytes(assets[choice], timeout=300)
    dest.mkdir(parents=True, exist_ok=True)
    if choice.endswith(".zip"):
        zipfile.ZipFile(io.BytesIO(data)).extractall(dest)
    else:
        tarfile.open(fileobj=io.BytesIO(data)).extractall(dest)
    for p in dest.rglob("stockfish*"):
        if _is_extracted_binary(p):
            p.chmod(0o755)
    print("Instalado em", dest, "(licença GPLv3 em Copying.txt, mantenha junto do binário)")


if __name__ == "__main__":
    main()
