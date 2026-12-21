"""Beginner-friendly Quick User Guide modal with localized sections and vector badges."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from ..i18n import is_rtl, t
from ..review.criteria import CLASS_ORDER, class_label
from .app_icon import create_app_pixmap
from .badges import badge_pixmap
from .theme import ACCENT_HOVER, BORDER, PANEL, SURFACE, TEXT, TEXT_SECONDARY


class GuideDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.setWindowTitle(t("guide.title"))
        self.resize(650, 620)
        self.setMinimumSize(520, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # Header
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(create_app_pixmap(38))
        icon_lbl.setFixedSize(38, 38)
        hdr_row.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(t("guide.title"))
        title_lbl.setObjectName("title")
        sub_lbl = QLabel(t("guide.subtitle"))
        sub_lbl.setObjectName("muted")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        hdr_row.addLayout(title_col, 1)
        root.addLayout(hdr_row)

        # Scrollable content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(2, 2, 8, 6)
        cl.setSpacing(10)

        # Section 1 & 2
        cl.addWidget(self._text_card(t("guide.sec1_title"), t("guide.sec1_body")))
        cl.addWidget(self._text_card(t("guide.sec2_title"), t("guide.sec2_body")))

        # Section 3: Move classification badges
        sec3 = QFrame()
        sec3.setObjectName("card")
        s3_lay = QVBoxLayout(sec3)
        s3_lay.setContentsMargins(14, 12, 14, 12)
        s3_lay.setSpacing(8)

        s3_title = QLabel(t("guide.sec3_title"))
        s3_title.setStyleSheet(f"color: {ACCENT_HOVER}; font-size: 13px; font-weight: 700;")
        s3_intro = QLabel(t("guide.sec3_intro"))
        s3_intro.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        s3_intro.setWordWrap(True)
        s3_lay.addWidget(s3_title)
        s3_lay.addWidget(s3_intro)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        for idx, mc in enumerate(CLASS_ORDER):
            item_frame = QFrame()
            item_frame.setStyleSheet(
                f"QFrame {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 7px; }}"
                f"QLabel {{ background: transparent; border: none; }}"
            )
            il = QHBoxLayout(item_frame)
            il.setContentsMargins(8, 6, 8, 6)
            il.setSpacing(8)

            badge_lbl = QLabel()
            badge_lbl.setPixmap(badge_pixmap(mc, 22))
            badge_lbl.setFixedSize(22, 22)
            il.addWidget(badge_lbl, 0, Qt.AlignTop)

            desc = QLabel(
                f"<b style='color:{TEXT}'>{class_label(mc)}</b><br>"
                f"<span style='color:{TEXT_SECONDARY}; font-size:11.5px'>{t(f'guide.icon_{mc.value}')}</span>"
            )
            desc.setTextFormat(Qt.RichText)
            desc.setWordWrap(True)
            il.addWidget(desc, 1)

            r, c = divmod(idx, 2)
            grid.addWidget(item_frame, r, c)

        s3_lay.addLayout(grid)
        cl.addWidget(sec3)

        # Section 4 & 5
        cl.addWidget(self._text_card(t("guide.sec4_title"), t("guide.sec4_body")))
        cl.addWidget(self._text_card(t("guide.sec5_title"), t("guide.sec5_body")))
        cl.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Footer
        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton(t("guide.close"))
        close_btn.setObjectName("primary")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setMinimumWidth(110)
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        root.addLayout(foot)

    def _text_card(self, title: str, body_html: str) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(f"color: {ACCENT_HOVER}; font-size: 13px; font-weight: 700;")
        t_lbl.setWordWrap(True)

        b_lbl = QLabel(body_html)
        b_lbl.setTextFormat(Qt.RichText)
        b_lbl.setWordWrap(True)
        b_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; line-height: 1.45;")

        lay.addWidget(t_lbl)
        lay.addWidget(b_lbl)
        return card
