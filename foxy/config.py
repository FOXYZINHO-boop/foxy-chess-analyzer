"""Configurações do usuário (persistidas em SQLite a partir da Fase 4, com migração do JSON)."""
from __future__ import annotations
import json
from dataclasses import dataclass, asdict, fields
from .paths import data_dir
from .storage import Storage

# nome -> (rótulo, profundidade, threads, hash MB)
PRESETS = {
    "rapida": ("Rápida", 14, 2, 64),
    "equilibrada": ("Equilibrada", 18, 4, 128),
    "profunda": ("Profunda", 22, 6, 256),
}


@dataclass
class Settings:
    preset: str = "equilibrada"
    custom: bool = False          # se True usa depth/threads/hash_mb abaixo
    depth: int = 18
    threads: int = 4
    hash_mb: int = 128
    multipv: int = 3
    time_limit_s: float = 20.0    # 0 = sem limite (por posição)
    live_analysis: bool = True
    sound_enabled: bool = True
    stockfish_path: str = ""
    chesscom_user: str = ""

    def effective(self) -> tuple[int, int, int]:
        """(profundidade, threads, hash_mb) efetivos."""
        if self.custom:
            return self.depth, self.threads, self.hash_mb
        _, d, t, h = PRESETS.get(self.preset, PRESETS["equilibrada"])
        return d, t, h

    @classmethod
    def load(cls, storage: Storage | None = None) -> "Settings":
        names = {x.name for x in fields(cls)}
        st = storage or Storage()
        raw = st.load_settings_dict()
        if raw is None:
            # Migração automática do settings.json da Fase 1-3
            f = data_dir() / "settings.json"
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    st.save_settings_dict(raw)
            except (OSError, ValueError, TypeError):
                raw = None
        if isinstance(raw, dict):
            try:
                return cls(**{k: v for k, v in raw.items() if k in names})
            except TypeError:
                pass
        return cls()

    def save(self, storage: Storage | None = None) -> None:
        try:
            st = storage or Storage()
            st.save_settings_dict(asdict(self))
        except Exception:
            pass
