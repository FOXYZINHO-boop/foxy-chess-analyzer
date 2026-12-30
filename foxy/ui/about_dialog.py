"""About & GNU GPLv3 License dialog for Foxy Chess Analyzer."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from ..i18n import is_rtl, t
from ..paths import app_root
from .app_icon import create_app_pixmap
from .theme import ACCENT_HOVER, TEXT_SECONDARY

APP_VERSION = "2.3.0"
GITHUB_REPO_URL = "https://github.com/FOXYZINHO-boop/foxy-chess-analyzer"


def _load_license_text() -> str:
    """Locate and read the full GNU GPLv3 LICENSE file across dev and frozen builds."""
    candidates = [
        app_root() / "LICENSE",
        Path(sys.executable).resolve().parent / "LICENSE",
        Path(__file__).resolve().parent.parent.parent / "LICENSE",
    ]
    for path in candidates:
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""


class AboutDialog(QDialog):
    """Modal dialog showing app version, copyright, GNU GPLv3 license & third-party credits."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("about.title"))
        self.resize(620, 560)
        self.setMinimumSize(480, 400)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # ---- Header: App icon + Name + Version badge + Copyright ----
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(create_app_pixmap(48))
        icon_lbl.setFixedSize(48, 48)
        hdr.addWidget(icon_lbl, 0, Qt.AlignTop)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel(t("app.name"))
        name_lbl.setObjectName("title")
        ver_lbl = QLabel(t("about.version_fmt", version=APP_VERSION))
        ver_lbl.setObjectName("about_version_badge")
        name_row.addWidget(name_lbl)
        name_row.addWidget(ver_lbl)
        name_row.addStretch(1)
        title_col.addLayout(name_row)

        sub_lbl = QLabel(t("about.subtitle"))
        sub_lbl.setObjectName("muted")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(sub_lbl)

        copy_lbl = QLabel(t("about.copyright"))
        copy_lbl.setObjectName("dim")
        copy_lbl.setWordWrap(True)
        title_col.addWidget(copy_lbl)

        repo_lbl = QLabel(
            f"{t('about.repo_label')} "
            f"<a href='{GITHUB_REPO_URL}' style='color:{ACCENT_HOVER}; text-decoration:none;'>"
            f"\u2066{GITHUB_REPO_URL}\u2069</a>"
        )
        repo_lbl.setTextFormat(Qt.RichText)
        repo_lbl.setOpenExternalLinks(True)
        repo_lbl.setWordWrap(True)
        title_col.addWidget(repo_lbl)

        hdr.addLayout(title_col, 1)
        root.addLayout(hdr)

        # ---- Scrollable body ----
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 2, 4, 2)
        bl.setSpacing(10)

        # License card
        lic_card = QFrame()
        lic_card.setObjectName("card")
        ll = QVBoxLayout(lic_card)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(8)

        lic_hdr_row = QHBoxLayout()
        lic_hdr_row.setSpacing(8)
        lic_title = QLabel(t("about.license_title"))
        lic_title.setObjectName("section")
        lic_badge = QLabel(t("about.license_name"))
        lic_badge.setObjectName("about_version_badge")
        lic_hdr_row.addWidget(lic_title)
        lic_hdr_row.addStretch(1)
        lic_hdr_row.addWidget(lic_badge)
        ll.addLayout(lic_hdr_row)

        lic_summary = QLabel(t("about.license_summary"))
        lic_summary.setWordWrap(True)
        lic_summary.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        ll.addWidget(lic_summary)

        self.toggle_license_btn = QPushButton(t("about.show_license"))
        self.toggle_license_btn.setCheckable(True)
        self.toggle_license_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_license_btn.toggled.connect(self._on_toggle_license)
        ll.addWidget(self.toggle_license_btn, 0, Qt.AlignLeft)

        self.license_viewer = QPlainTextEdit()
        self.license_viewer.setObjectName("license_viewer")
        self.license_viewer.setReadOnly(True)
        self.license_viewer.setLayoutDirection(Qt.LeftToRight)
        self.license_viewer.setMinimumHeight(210)
        self.license_viewer.setVisible(False)
        lic_text = _load_license_text()
        self.license_viewer.setPlainText(lic_text or t("about.license_missing"))
        ll.addWidget(self.license_viewer)

        bl.addWidget(lic_card)

        # Third-party credits card
        tp_card = QFrame()
        tp_card.setObjectName("card")
        tl = QVBoxLayout(tp_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(6)

        tp_title = QLabel(t("about.third_party_title"))
        tp_title.setObjectName("section")
        tp_body = QLabel(t("about.third_party_body"))
        tp_body.setTextFormat(Qt.RichText)
        tp_body.setWordWrap(True)
        tp_body.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        tl.addWidget(tp_title)
        tl.addWidget(tp_body)
        bl.addWidget(tp_card)

        bl.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # ---- Footer ----
        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton(t("app.close"))
        close_btn.setObjectName("primary")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setMinimumWidth(100)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        root.addLayout(foot)

    def _on_toggle_license(self, checked: bool) -> None:
        self.license_viewer.setVisible(checked)
        self.toggle_license_btn.setText(
            t("about.hide_license") if checked else t("about.show_license")
        )
