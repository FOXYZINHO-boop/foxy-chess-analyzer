"""Multi-level variation tree panel & reusable FlowLayout for Foxy Chess Analyzer."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import chess
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QLayoutItem, QMenu, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ..i18n import is_rtl, t
from ..review import GameReview
from ..review.criteria import class_label
from .badges import badge_pixmap


class FlowLayout(QLayout):
    """Standard Qt flow layout that wraps child widgets cleanly without horizontal overflow."""

    def __init__(self, parent: Optional[QWidget] = None, margin: int = 0, h_spacing: int = 4, v_spacing: int = 3):
        super().__init__(parent)
        self._items: List[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self._items:
            self.takeAt(0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientations:
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        parent_w = self.parentWidget()
        rtl = parent_w is not None and parent_w.layoutDirection() == Qt.RightToLeft

        lines: List[List[Tuple[QLayoutItem, int, int]]] = []
        cur_line: List[Tuple[QLayoutItem, int, int]] = []

        for item in self._items:
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            next_x = x + w + self._h_spacing
            if cur_line and next_x - self._h_spacing > eff.right() + 1:
                lines.append(cur_line)
                cur_line = []
                x = eff.x()
                y += line_h + self._v_spacing
                line_h = 0
                next_x = x + w + self._h_spacing
            cur_line.append((item, w, h))
            x = next_x
            line_h = max(line_h, h)

        if cur_line:
            lines.append(cur_line)

        cur_y = eff.y()
        for row_items in lines:
            row_h = max((h for _, _, h in row_items), default=0)
            if not test_only:
                if rtl:
                    cx = eff.right() + 1
                    for item, w, h in row_items:
                        cx -= w
                        iy = cur_y + (row_h - h) // 2
                        item.setGeometry(QRect(QPoint(cx, iy), QSize(w, h)))
                        cx -= self._h_spacing
                else:
                    cx = eff.x()
                    for item, w, h in row_items:
                        iy = cur_y + (row_h - h) // 2
                        item.setGeometry(QRect(QPoint(cx, iy), QSize(w, h)))
                        cx += w + self._h_spacing
            cur_y += row_h + self._v_spacing

        total_h = (cur_y - self._v_spacing - eff.y()) if lines else 0
        return total_h + m.top() + m.bottom()


def _repolish(w: QWidget) -> None:
    st = w.style()
    if st is not None:
        st.unpolish(w)
        st.polish(w)
    w.update()


class _MoveChip(QPushButton):
    """Clickable move button for either a mainline cell or a variation chip."""

    def __init__(self, info, text: str, is_mainline: bool, parent: Optional[QWidget] = None):
        super().__init__("" if is_mainline else f"\u2066{text}\u2069", parent)
        self.node_id: int = int(info.node_id)
        self.info = info
        self._is_mainline = is_mainline
        self.setLayoutDirection(Qt.LeftToRight)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("main_move_btn" if is_mainline else "var_move_btn")
        self._icon_lbl: Optional[QLabel] = None
        self._text_lbl: Optional[QLabel] = None
        if not is_mainline:
            depth_clamped = str(max(1, min(3, int(info.depth or 1))))
            self.setProperty("depth", depth_clamped)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        else:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setFixedHeight(24)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(6, 0, 6, 0)
            lay.setSpacing(5)
            self._icon_lbl = QLabel()
            self._icon_lbl.setFixedSize(15, 15)
            self._icon_lbl.setVisible(False)
            self._icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self._text_lbl = QLabel(f"\u2066{text}\u2069")
            self._text_lbl.setObjectName("main_move_text")
            self._text_lbl.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
            self._text_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lay.addWidget(self._icon_lbl)
            lay.addWidget(self._text_lbl)
            lay.addStretch(1)
        self.setProperty("active", False)

    def set_badge_pixmap(self, pm) -> None:
        if self._icon_lbl is not None and pm is not None and not pm.isNull():
            self._icon_lbl.setPixmap(pm)
            self._icon_lbl.setVisible(True)

    def set_active(self, active: bool) -> None:
        if bool(self.property("active")) != active:
            self.setProperty("active", active)
            if self._text_lbl is not None:
                self._text_lbl.setProperty("active", active)
                _repolish(self._text_lbl)
            _repolish(self)


def _format_var_move_prefix(info, force_number: bool) -> str:
    if info.turn_before == chess.WHITE:
        return f"{info.fullmove_number}."
    if force_number:
        return f"{info.fullmove_number}…"
    return ""


class MoveTreeWidget(QFrame):
    """Multi-level variation tree panel with 2-column mainline and indented nested branches."""

    nodeSelected = Signal(int)
    promoteVariationRequested = Signal(int)
    deleteVariationRequested = Signal(int)
    truncateFromNodeRequested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("move_tree_frame")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumHeight(130)

        self._chips: Dict[int, _MoveChip] = {}
        self._active_node_id: Optional[int] = None
        self._mainline_row_count: int = 0
        self._hdr_labels: List[str] = ["#", "White", "Black"]

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Pinned column header (# | White | Black) — LTR to align with move columns
        self._header = QFrame()
        self._header.setObjectName("move_tree_header")
        self._header.setLayoutDirection(Qt.LeftToRight)
        hl = QHBoxLayout(self._header)
        hl.setContentsMargins(8, 5, 10, 5)
        hl.setSpacing(6)

        self._hdr_num = QLabel("#")
        self._hdr_num.setObjectName("move_tree_hdr_lbl")
        self._hdr_num.setFixedWidth(34)
        self._hdr_num.setAlignment(Qt.AlignCenter)

        self._hdr_white = QLabel("White")
        self._hdr_white.setObjectName("move_tree_hdr_lbl")
        self._hdr_white.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)

        self._hdr_black = QLabel("Black")
        self._hdr_black.setObjectName("move_tree_hdr_lbl")
        self._hdr_black.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)

        hl.addWidget(self._hdr_num)
        hl.addWidget(self._hdr_white, 1)
        hl.addWidget(self._hdr_black, 1)
        root.addWidget(self._header)

        # Scrollable move tree body (strictly LTR for chess notation & nesting)
        self._scroll = QScrollArea()
        self._scroll.setLayoutDirection(Qt.LeftToRight)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._body = QWidget()
        self._body.setObjectName("move_tree_body")
        self._body.setLayoutDirection(Qt.LeftToRight)
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(4, 4, 4, 6)
        self._body_lay.setSpacing(2)
        self._body_lay.addStretch(1)

        self._scroll.setWidget(self._body)
        root.addWidget(self._scroll, 1)

    # ---- Compatibility & i18n API ----
    def rowCount(self) -> int:
        """Return mainline fullmove row count (compatible with legacy QTableWidget API)."""
        return self._mainline_row_count

    def setHorizontalHeaderLabels(self, labels: Sequence[str]) -> None:
        self._hdr_labels = list(labels)
        if len(self._hdr_labels) >= 3:
            self._hdr_num.setText(self._hdr_labels[0])
            self._hdr_white.setText(self._hdr_labels[1])
            self._hdr_black.setText(self._hdr_labels[2])

    def clearSelection(self) -> None:
        self.set_current_node(None)

    def retranslate_ui(self) -> None:
        self.setHorizontalHeaderLabels([t("review.col_num"), t("app.white"), t("app.black")])

    # ---- Tree rendering ----
    def rebuild(self, model, review: Optional[GameReview] = None) -> None:
        """Rebuild the full mainline + nested variations UI from GameModel."""
        self._chips.clear()
        self._active_node_id = None

        # Clear existing widgets immediately (hide + unparent avoids transient ghosting)
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        mainline = model.get_mainline_nodes() if hasattr(model, "get_mainline_nodes") else []
        raw_branches = model.get_mainline_branches() if hasattr(model, "get_mainline_branches") else {}

        first_white = model.start_board.turn == chess.WHITE
        offset = 0 if first_white else 1
        self._mainline_row_count = (len(mainline) + offset + 1) // 2 if mainline else 0

        # Group BranchBlocks by the mainline node they replace (or fallback to parent_node_id / tail)
        mainline_ids = {int(n.node_id) for n in mainline}
        branches_after: Dict[int, List] = {}
        tail_branches: List = []
        last_main_id = int(mainline[-1].node_id) if mainline else 0

        for key, blocks in raw_branches.items():
            for blk in blocks:
                rep_id = getattr(blk, "replaces_node_id", None)
                par_id = getattr(blk, "parent_node_id", None)
                if rep_id is not None and int(rep_id) in mainline_ids:
                    branches_after.setdefault(int(rep_id), []).append(blk)
                elif par_id is not None and int(par_id) in mainline_ids:
                    branches_after.setdefault(int(par_id), []).append(blk)
                elif int(key) in mainline_ids:
                    branches_after.setdefault(int(key), []).append(blk)
                else:
                    # Root-level branch or post-tip continuation
                    if last_main_id and par_id == last_main_id:
                        branches_after.setdefault(last_main_id, []).append(blk)
                    else:
                        tail_branches.append(blk)

        if not mainline and not tail_branches:
            hint = QLabel(t("variation.empty_hint"))
            hint.setObjectName("var_empty_hint")
            hint.setAlignment(Qt.AlignCenter)
            hint.setWordWrap(True)
            self._body_lay.addWidget(hint)
            self._body_lay.addStretch(1)
            return

        # Group mainline nodes into fullmove pairs (white_node, black_node)
        row_idx = 0
        i = 0
        while i < len(mainline):
            node = mainline[i]
            if node.turn_before == chess.WHITE:
                w_node = node
                b_node = None
                if i + 1 < len(mainline) and mainline[i + 1].turn_before == chess.BLACK:
                    b_node = mainline[i + 1]
                    i += 2
                else:
                    i += 1
            else:
                w_node = None
                b_node = node
                i += 1

            w_branches = branches_after.get(int(w_node.node_id), []) if w_node is not None else []
            b_branches = branches_after.get(int(b_node.node_id), []) if b_node is not None else []

            if w_node is not None and b_node is not None and w_branches:
                # Split row so White's variations appear immediately below White's move
                self._body_lay.addWidget(
                    self._make_mainline_row(w_node.fullmove_number, w_node, None, review, alt=(row_idx % 2 == 1), show_right_ellipsis=True)
                )
                for blk in w_branches:
                    self._body_lay.addWidget(self._make_branch_widget(blk))
                self._body_lay.addWidget(
                    self._make_mainline_row(b_node.fullmove_number, None, b_node, review, alt=(row_idx % 2 == 1), show_left_ellipsis=True)
                )
                for blk in b_branches:
                    self._body_lay.addWidget(self._make_branch_widget(blk))
            else:
                num = w_node.fullmove_number if w_node is not None else b_node.fullmove_number
                self._body_lay.addWidget(
                    self._make_mainline_row(
                        num,
                        w_node,
                        b_node,
                        review,
                        alt=(row_idx % 2 == 1),
                        show_left_ellipsis=(w_node is None),
                    )
                )
                for blk in w_branches:
                    self._body_lay.addWidget(self._make_branch_widget(blk))
                for blk in b_branches:
                    self._body_lay.addWidget(self._make_branch_widget(blk))
            row_idx += 1

        for blk in tail_branches:
            self._body_lay.addWidget(self._make_branch_widget(blk))

        self._body_lay.addStretch(1)

        cur_id = getattr(model, "current_node_id", None)
        self.set_current_node(cur_id if cur_id else None)

    def _make_mainline_row(
        self,
        move_num: int,
        w_node,
        b_node,
        review: Optional[GameReview],
        alt: bool = False,
        show_left_ellipsis: bool = False,
        show_right_ellipsis: bool = False,
    ) -> QFrame:
        row = QFrame()
        row.setObjectName("mainline_row")
        row.setProperty("alt", "true" if alt else "false")
        row.setLayoutDirection(Qt.LeftToRight)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(6)

        num_lbl = QLabel(f"{move_num}.")
        num_lbl.setObjectName("move_num_lbl")
        num_lbl.setFixedWidth(34)
        num_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(num_lbl)

        # White column
        if w_node is not None:
            lay.addWidget(self._make_main_chip(w_node, review), 1)
        elif show_left_ellipsis:
            el = QLabel("…")
            el.setObjectName("move_ellipsis_lbl")
            lay.addWidget(el, 1)
        else:
            lay.addWidget(QWidget(), 1)

        # Black column
        if b_node is not None:
            lay.addWidget(self._make_main_chip(b_node, review), 1)
        elif show_right_ellipsis:
            el = QLabel("…")
            el.setObjectName("move_ellipsis_lbl")
            lay.addWidget(el, 1)
        else:
            lay.addWidget(QWidget(), 1)

        return row

    def _make_main_chip(self, info, review: Optional[GameReview]) -> _MoveChip:
        chip = _MoveChip(info, info.san, is_mainline=True)
        if review is not None and info.mainline_ply_index is not None:
            mr = review.move_at(info.mainline_ply_index)
            if mr is not None:
                chip.set_badge_pixmap(badge_pixmap(mr.move_class, 15))
                chip.setToolTip(f"{info.san} — {class_label(mr.move_class)}\n{mr.explanation}")
        elif info.comment:
            chip.setToolTip(info.comment)
        chip.clicked.connect(lambda _=False, nid=int(info.node_id): self.nodeSelected.emit(nid))
        self._chips[int(info.node_id)] = chip
        return chip

    def _make_branch_widget(self, block) -> QFrame:
        depth = max(1, int(getattr(block, "depth", 1) or 1))
        depth_clamped = str(min(3, depth))
        indent_px = 10 + (min(depth, 4) - 1) * 10

        outer = QFrame()
        outer.setLayoutDirection(Qt.LeftToRight)
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(indent_px, 2, 2, 2)
        outer_lay.setSpacing(0)

        card = QFrame()
        card.setObjectName("var_block")
        card.setProperty("depth", depth_clamped)
        card.setLayoutDirection(Qt.LeftToRight)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(8, 4, 6, 4)
        card_lay.setSpacing(3)

        # Group sub-branches by the move node_id inside block.moves they replace
        sub_map: Dict[int, List] = {}
        raw_subs = getattr(block, "sub_branches", {}) or {}
        for k, sblocks in raw_subs.items():
            for sb in sblocks:
                rep = getattr(sb, "replaces_node_id", None)
                target = int(rep) if rep is not None else int(k)
                sub_map.setdefault(target, []).append(sb)

        moves = tuple(getattr(block, "moves", ()) or ())
        if not moves:
            outer_lay.addWidget(card)
            return outer

        # Build inline FlowLayout segments broken wherever a move has nested sub-branches
        seg_widget = QWidget()
        seg_widget.setLayoutDirection(Qt.LeftToRight)
        seg_flow = FlowLayout(seg_widget, margin=0, h_spacing=3, v_spacing=2)

        open_lbl = QLabel("(")
        open_lbl.setObjectName("var_delim")
        seg_flow.addWidget(open_lbl)

        force_num = True
        for idx, mv in enumerate(moves):
            prefix = _format_var_move_prefix(mv, force_num)
            if prefix:
                nl = QLabel(prefix)
                nl.setObjectName("var_movenum")
                seg_flow.addWidget(nl)
            force_num = False

            chip = _MoveChip(mv, mv.san, is_mainline=False)
            if mv.comment:
                chip.setToolTip(mv.comment)
            chip.clicked.connect(lambda _=False, nid=int(mv.node_id): self.nodeSelected.emit(nid))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda pos, c=chip: self._open_variation_context_menu(c, pos)
            )
            self._chips[int(mv.node_id)] = chip
            seg_flow.addWidget(chip)

            subs = sub_map.get(int(mv.node_id), [])
            if subs:
                # Close current flow segment, render nested sub-branch blocks, then open new segment
                card_lay.addWidget(seg_widget)
                for sb in subs:
                    card_lay.addWidget(self._make_branch_widget(sb))
                if idx + 1 < len(moves):
                    seg_widget = QWidget()
                    seg_widget.setLayoutDirection(Qt.LeftToRight)
                    seg_flow = FlowLayout(seg_widget, margin=0, h_spacing=3, v_spacing=2)
                    force_num = True
                else:
                    # Put closing ')' cleanly on a tiny tail segment after final sub-branch
                    seg_widget = QWidget()
                    seg_widget.setLayoutDirection(Qt.LeftToRight)
                    seg_flow = FlowLayout(seg_widget, margin=0, h_spacing=3, v_spacing=2)

        close_lbl = QLabel(")")
        close_lbl.setObjectName("var_delim")
        seg_flow.addWidget(close_lbl)
        card_lay.addWidget(seg_widget)

        outer_lay.addWidget(card)
        return outer

    def _open_variation_context_menu(self, chip: _MoveChip, pos: QPoint) -> None:
        info = chip.info
        if getattr(info, "is_mainline", False):
            return
        menu = QMenu(self)
        menu.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)

        act_promote = menu.addAction(t("variation.ctx_promote"))
        act_promote.setEnabled(bool(getattr(info, "can_promote", False)))

        act_delete = menu.addAction(t("variation.ctx_delete"))
        act_delete.setEnabled(bool(getattr(info, "can_delete", False)))

        menu.addSeparator()
        act_truncate = menu.addAction(t("variation.ctx_truncate"))
        act_truncate.setEnabled(bool(getattr(info, "can_delete", False)))

        chosen = menu.exec(chip.mapToGlobal(pos))
        if chosen is None:
            return
        nid = int(info.node_id)
        if chosen is act_promote:
            self.promoteVariationRequested.emit(nid)
        elif chosen is act_delete:
            self.deleteVariationRequested.emit(nid)
        elif chosen is act_truncate:
            self.truncateFromNodeRequested.emit(nid)

    # ---- O(1) active highlight update ----
    def set_current_node(self, node_id: Optional[int]) -> None:
        if self._active_node_id == node_id:
            return
        if self._active_node_id is not None:
            prev = self._chips.get(self._active_node_id)
            if prev is not None:
                prev.set_active(False)
        self._active_node_id = node_id
        if node_id is not None:
            cur = self._chips.get(node_id)
            if cur is not None:
                cur.set_active(True)
                self._scroll.ensureWidgetVisible(cur, 12, 24)
