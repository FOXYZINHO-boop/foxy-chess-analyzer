"""Engine, appearance, language, piece set, and audio settings dialog."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider,
    QSpinBox, QVBoxLayout,
)

from ..board_themes import DEFAULT_BOARD_THEME, list_board_themes
from ..config import PRESETS, Settings, preset_label
from ..i18n import is_rtl, list_languages, t
from ..paths import find_stockfish
from ..pieces import PIECE_SETS, list_piece_sets
from .piece_selector import board_theme_mini_icon, piece_set_mini_icon


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("settings.title"))
        self.setMinimumWidth(500)
        self._orig = settings

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ---- Section 1: Engine ----
        eng_hdr = QLabel(t("settings.section_engine").upper())
        eng_hdr.setObjectName("section")
        root.addWidget(eng_hdr)

        eng_card = QFrame()
        eng_card.setObjectName("card")
        form = QFormLayout(eng_card)
        form.setContentsMargins(12, 12, 12, 12)
        form.setSpacing(9)

        self.preset_cb = QComboBox()
        for key, (_lbl, d, th, h) in PRESETS.items():
            txt = t("preset.option_full_fmt", label=preset_label(key), depth=d, threads=th, hash_mb=h)
            self.preset_cb.addItem(txt, key)
        idx = self.preset_cb.findData(settings.preset)
        self.preset_cb.setCurrentIndex(max(0, idx))
        self.preset_cb.currentIndexChanged.connect(self._sync_preset_fields)
        form.addRow(t("settings.preset"), self.preset_cb)

        self.custom_chk = QCheckBox(t("settings.custom"))
        self.custom_chk.setChecked(settings.custom)
        self.custom_chk.toggled.connect(self._sync_preset_fields)
        form.addRow("", self.custom_chk)

        self.depth_sp = QSpinBox()
        self.depth_sp.setRange(6, 30)
        self.depth_sp.setValue(settings.depth)
        form.addRow(t("settings.depth"), self.depth_sp)

        cpus = os.cpu_count() or 4
        self.threads_sp = QSpinBox()
        self.threads_sp.setRange(1, max(16, cpus))
        self.threads_sp.setValue(settings.threads)
        self.threads_sp.setToolTip(t("settings.threads_tip_fmt", cpus=cpus))
        form.addRow(t("settings.threads_fmt", cpus=cpus), self.threads_sp)

        self.hash_sp = QSpinBox()
        self.hash_sp.setRange(16, 4096)
        self.hash_sp.setSingleStep(16)
        self.hash_sp.setSuffix(" MB")
        self.hash_sp.setValue(settings.hash_mb)
        form.addRow(t("settings.hash"), self.hash_sp)

        self.multipv_sp = QSpinBox()
        self.multipv_sp.setRange(1, 5)
        self.multipv_sp.setValue(settings.multipv)
        form.addRow(t("settings.multipv"), self.multipv_sp)

        self.time_sp = QDoubleSpinBox()
        self.time_sp.setRange(0.0, 300.0)
        self.time_sp.setSingleStep(1.0)
        self.time_sp.setDecimals(1)
        self.time_sp.setSuffix(" s")
        self.time_sp.setSpecialValueText(t("settings.no_limit"))
        self.time_sp.setValue(settings.time_limit_s)
        form.addRow(t("settings.time_limit"), self.time_sp)

        sf_row = QHBoxLayout()
        sf_row.setSpacing(6)
        self.sf_edit = QLineEdit(settings.stockfish_path)
        self.sf_edit.setPlaceholderText(t("settings.stockfish_placeholder"))
        self.sf_edit.textChanged.connect(self._update_sf_hint)
        browse_btn = QPushButton(t("app.browse"))
        browse_btn.setCursor(Qt.PointingHandCursor)
        browse_btn.clicked.connect(self._browse_stockfish)
        sf_row.addWidget(self.sf_edit, 1)
        sf_row.addWidget(browse_btn)
        form.addRow(t("settings.stockfish"), sf_row)

        self.sf_hint = QLabel("")
        self.sf_hint.setObjectName("muted")
        self.sf_hint.setWordWrap(True)
        form.addRow("", self.sf_hint)
        root.addWidget(eng_card)

        # ---- Section 2: Appearance & Language ----
        app_hdr = QLabel(t("settings.section_appearance").upper())
        app_hdr.setObjectName("section")
        root.addWidget(app_hdr)

        app_card = QFrame()
        app_card.setObjectName("card")
        app_form = QFormLayout(app_card)
        app_form.setContentsMargins(12, 12, 12, 12)
        app_form.setSpacing(9)

        self.lang_cb = QComboBox()
        for entry in list_languages():
            self.lang_cb.addItem(str(entry["name"]), str(entry["code"]))
        l_idx = self.lang_cb.findData(settings.language)
        self.lang_cb.setCurrentIndex(max(0, l_idx))
        app_form.addRow(t("settings.language"), self.lang_cb)

        self.piece_set_cb = QComboBox()
        for sid in list_piece_sets():
            self.piece_set_cb.addItem(piece_set_mini_icon(sid, 18), t(PIECE_SETS[sid]), sid)
        p_idx = self.piece_set_cb.findData(settings.piece_set)
        self.piece_set_cb.setCurrentIndex(max(0, p_idx))
        app_form.addRow(t("settings.piece_set"), self.piece_set_cb)

        self.board_theme_cb = QComboBox()
        for th in list_board_themes():
            self.board_theme_cb.addItem(board_theme_mini_icon(th.id, 18), t(th.label_key), th.id)
        bt_idx = self.board_theme_cb.findData(settings.board_theme)
        self.board_theme_cb.setCurrentIndex(max(0, bt_idx))
        app_form.addRow(t("settings.board_theme"), self.board_theme_cb)
        root.addWidget(app_card)

        # ---- Section 3: Audio ----
        aud_hdr = QLabel(t("settings.section_audio").upper())
        aud_hdr.setObjectName("section")
        root.addWidget(aud_hdr)

        aud_card = QFrame()
        aud_card.setObjectName("card")
        aud_form = QFormLayout(aud_card)
        aud_form.setContentsMargins(12, 12, 12, 12)
        aud_form.setSpacing(9)

        self.sound_chk = QCheckBox(t("settings.sound_enable"))
        self.sound_chk.setChecked(settings.sound_enabled)
        self.sound_chk.toggled.connect(self._sync_audio_fields)
        aud_form.addRow(t("settings.audio_label"), self.sound_chk)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(10)
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        vol_pct = int(round(max(0.0, min(1.0, settings.sound_volume)) * 100))
        self.volume_slider.setValue(vol_pct)
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        self.volume_lbl = QLabel(f"{vol_pct}%")
        self.volume_lbl.setFixedWidth(40)
        self.volume_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        vol_row.addWidget(self.volume_slider, 1)
        vol_row.addWidget(self.volume_lbl)
        aud_form.addRow(t("settings.sound_volume"), vol_row)
        root.addWidget(aud_card)

        # Buttons
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = bb.button(QDialogButtonBox.Ok)
        ok_btn.setText(t("app.save"))
        ok_btn.setObjectName("primary")
        ok_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn = bb.button(QDialogButtonBox.Cancel)
        cancel_btn.setText(t("app.cancel"))
        cancel_btn.setCursor(Qt.PointingHandCursor)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self._sync_preset_fields()
        self._sync_audio_fields()
        self._update_sf_hint()

    def _sync_preset_fields(self) -> None:
        custom = self.custom_chk.isChecked()
        self.preset_cb.setEnabled(not custom)
        self.depth_sp.setEnabled(custom)
        self.threads_sp.setEnabled(custom)
        self.hash_sp.setEnabled(custom)
        if not custom:
            _, d, th, h = PRESETS.get(self.preset_cb.currentData(), PRESETS["equilibrada"])
            self.depth_sp.setValue(d)
            self.threads_sp.setValue(th)
            self.hash_sp.setValue(h)

    def _sync_audio_fields(self) -> None:
        enabled = self.sound_chk.isChecked()
        self.volume_slider.setEnabled(enabled)
        self.volume_lbl.setEnabled(enabled)

    def _on_volume_changed(self, value: int) -> None:
        self.volume_lbl.setText(f"{value}%")

    def _browse_stockfish(self) -> None:
        filt = t("settings.stockfish_filter_win") if os.name == "nt" else t("settings.stockfish_filter_unix")
        path, _ = QFileDialog.getOpenFileName(
            self, t("settings.stockfish_browse_title"), self.sf_edit.text(), filt
        )
        if path:
            self.sf_edit.setText(path)

    def _update_sf_hint(self) -> None:
        found = find_stockfish(self.sf_edit.text().strip())
        if found:
            self.sf_hint.setText(t("settings.stockfish_found_fmt", path=found))
        else:
            self.sf_hint.setText(t("settings.stockfish_missing"))

    def apply_to(self, settings: Settings) -> Settings:
        settings.preset = self.preset_cb.currentData()
        settings.custom = self.custom_chk.isChecked()
        settings.depth = self.depth_sp.value()
        settings.threads = self.threads_sp.value()
        settings.hash_mb = self.hash_sp.value()
        settings.multipv = self.multipv_sp.value()
        settings.time_limit_s = round(self.time_sp.value(), 1)
        settings.stockfish_path = self.sf_edit.text().strip()
        settings.language = self.lang_cb.currentData() or "en"
        settings.piece_set = self.piece_set_cb.currentData() or "cburnett"
        settings.board_theme = self.board_theme_cb.currentData() or DEFAULT_BOARD_THEME
        settings.sound_enabled = self.sound_chk.isChecked()
        settings.sound_volume = round(self.volume_slider.value() / 100.0, 2)
        return settings
