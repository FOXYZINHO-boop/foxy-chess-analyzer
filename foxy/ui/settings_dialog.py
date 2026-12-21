"""Diálogo de configurações do motor e análise."""
from __future__ import annotations
import os
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
)
from ..config import PRESETS, Settings
from ..paths import find_stockfish


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configurações do motor")
        self.setMinimumWidth(460)
        self._orig = settings

        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.preset_cb = QComboBox()
        for key, (label, d, t, h) in PRESETS.items():
            self.preset_cb.addItem(f"{label} (prof. {d}, {t} threads, {h} MB)", key)
        idx = self.preset_cb.findData(settings.preset)
        self.preset_cb.setCurrentIndex(max(0, idx))
        self.preset_cb.currentIndexChanged.connect(self._sync_preset_fields)
        form.addRow("Preset:", self.preset_cb)

        self.custom_chk = QCheckBox("Usar valores personalizados")
        self.custom_chk.setChecked(settings.custom)
        self.custom_chk.toggled.connect(self._sync_preset_fields)
        form.addRow("", self.custom_chk)

        self.depth_sp = QSpinBox()
        self.depth_sp.setRange(6, 30)
        self.depth_sp.setValue(settings.depth)
        form.addRow("Profundidade alvo:", self.depth_sp)

        cpus = os.cpu_count() or 4
        self.threads_sp = QSpinBox()
        self.threads_sp.setRange(1, max(16, cpus))
        self.threads_sp.setValue(settings.threads)
        self.threads_sp.setToolTip(f"Threads lógicas detectadas neste computador: {cpus}")
        form.addRow(f"Threads (CPU: {cpus}):", self.threads_sp)

        self.hash_sp = QSpinBox()
        self.hash_sp.setRange(16, 4096)
        self.hash_sp.setSingleStep(16)
        self.hash_sp.setSuffix(" MB")
        self.hash_sp.setValue(settings.hash_mb)
        form.addRow("Memória Hash:", self.hash_sp)

        self.multipv_sp = QSpinBox()
        self.multipv_sp.setRange(1, 5)
        self.multipv_sp.setValue(settings.multipv)
        form.addRow("Linhas (MultiPV):", self.multipv_sp)

        self.time_sp = QDoubleSpinBox()
        self.time_sp.setRange(0.0, 300.0)
        self.time_sp.setSingleStep(1.0)
        self.time_sp.setDecimals(1)
        self.time_sp.setSuffix(" s")
        self.time_sp.setSpecialValueText("Sem limite")
        self.time_sp.setValue(settings.time_limit_s)
        form.addRow("Limite por posição:", self.time_sp)

        sf_row = QHBoxLayout()
        self.sf_edit = QLineEdit(settings.stockfish_path)
        self.sf_edit.setPlaceholderText("Automático (pasta engine/ ou PATH)")
        self.sf_edit.textChanged.connect(self._update_sf_hint)
        browse_btn = QPushButton("Procurar…")
        browse_btn.clicked.connect(self._browse_stockfish)
        sf_row.addWidget(self.sf_edit, 1)
        sf_row.addWidget(browse_btn)
        form.addRow("Stockfish:", sf_row)

        self.sf_hint = QLabel("")
        self.sf_hint.setObjectName("muted")
        self.sf_hint.setWordWrap(True)
        form.addRow("", self.sf_hint)

        self.sound_chk = QCheckBox("Ativar sons de movimento, captura, roque e xeque")
        self.sound_chk.setChecked(settings.sound_enabled)
        form.addRow("Áudio:", self.sound_chk)

        root.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Salvar")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self._sync_preset_fields()
        self._update_sf_hint()

    def _sync_preset_fields(self) -> None:
        custom = self.custom_chk.isChecked()
        self.preset_cb.setEnabled(not custom)
        self.depth_sp.setEnabled(custom)
        self.threads_sp.setEnabled(custom)
        self.hash_sp.setEnabled(custom)
        if not custom:
            _, d, t, h = PRESETS.get(self.preset_cb.currentData(), PRESETS["equilibrada"])
            self.depth_sp.setValue(d)
            self.threads_sp.setValue(t)
            self.hash_sp.setValue(h)

    def _browse_stockfish(self) -> None:
        filt = "Executáveis (*.exe);;Todos (*)" if os.name == "nt" else "Todos (*)"
        path, _ = QFileDialog.getOpenFileName(self, "Selecionar executável do Stockfish", self.sf_edit.text(), filt)
        if path:
            self.sf_edit.setText(path)

    def _update_sf_hint(self) -> None:
        found = find_stockfish(self.sf_edit.text().strip())
        if found:
            self.sf_hint.setText(f"Detectado: {found}")
        else:
            self.sf_hint.setText("Nenhum executável encontrado neste caminho.")

    def apply_to(self, settings: Settings) -> Settings:
        settings.preset = self.preset_cb.currentData()
        settings.custom = self.custom_chk.isChecked()
        settings.depth = self.depth_sp.value()
        settings.threads = self.threads_sp.value()
        settings.hash_mb = self.hash_sp.value()
        settings.multipv = self.multipv_sp.value()
        settings.time_limit_s = round(self.time_sp.value(), 1)
        settings.stockfish_path = self.sf_edit.text().strip()
        settings.sound_enabled = self.sound_chk.isChecked()
        return settings
