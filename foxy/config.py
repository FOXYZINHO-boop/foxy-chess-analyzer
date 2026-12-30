"""Configurações do usuário (persistidas em SQLite a partir da Fase 4, com migração do JSON)."""
from __future__ import annotations
import json
import logging
from dataclasses import dataclass, asdict, fields
from .board_themes import DEFAULT_BOARD_THEME, is_valid_board_theme
from .paths import data_dir
from .sound import (
    CAPTURE_SOUND_MODES,
    DEFAULT_CAPTURE_SOUND,
    DEFAULT_SOUND_PACK,
    SOUND_PACKS,
)
from .storage import Storage

logger = logging.getLogger(__name__)

# nome -> (rótulo padrão, profundidade, threads, hash MB)
PRESETS = {
    "rapida": ("Rápida", 14, 2, 64),
    "equilibrada": ("Equilibrada", 18, 4, 128),
    "profunda": ("Profunda", 22, 6, 256),
}

PRESET_I18N_KEYS = {
    "rapida": "preset.rapida",
    "equilibrada": "preset.equilibrada",
    "profunda": "preset.profunda",
}


def preset_label(preset_key: str) -> str:
    """Return the localized display label for a preset key."""
    from .i18n import t

    i18n_key = PRESET_I18N_KEYS.get(preset_key)
    if i18n_key:
        return t(i18n_key)
    if preset_key in PRESETS:
        return PRESETS[preset_key][0]
    return preset_key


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
    sound_volume: float = 0.8
    sound_pack: str = DEFAULT_SOUND_PACK
    capture_sound: str = DEFAULT_CAPTURE_SOUND
    language: str = "en"
    piece_set: str = "cburnett"
    board_theme: str = DEFAULT_BOARD_THEME
    stockfish_path: str = ""
    chesscom_user: str = ""
    lichess_user: str = ""

    def __post_init__(self) -> None:
        try:
            self.sound_volume = max(0.0, min(1.0, float(self.sound_volume)))
        except (TypeError, ValueError):
            self.sound_volume = 0.8
        if not isinstance(self.sound_pack, str) or self.sound_pack not in SOUND_PACKS:
            self.sound_pack = DEFAULT_SOUND_PACK
        if (
            not isinstance(self.capture_sound, str)
            or self.capture_sound not in CAPTURE_SOUND_MODES
        ):
            self.capture_sound = DEFAULT_CAPTURE_SOUND
        if not isinstance(self.board_theme, str) or not is_valid_board_theme(self.board_theme):
            self.board_theme = DEFAULT_BOARD_THEME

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
                logger.warning("Ignoring malformed settings payload", exc_info=True)
        return cls()

    def save(self, storage: Storage | None = None) -> None:
        try:
            st = storage or Storage()
            st.save_settings_dict(asdict(self))
        except Exception:
            logger.warning("Failed to persist settings to SQLite", exc_info=True)
