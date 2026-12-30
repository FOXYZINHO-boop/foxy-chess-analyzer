"""Game model: multi-level variation tree, navigation, and non-destructive exploration (Qt-free)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union

import chess
import chess.pgn


class _EphemeralNode:
    """In-memory continuation node attached past the locked mainline tip.

    Kept outside ``chess.pgn.Game`` so ``game.mainline_moves()`` and
    ``game_canonical_hash(game)`` remain 100% immutable even when a user plays
    exploratory moves past the final move of a loaded game.
    """

    def __init__(
        self,
        parent: Union[chess.pgn.GameNode, "_EphemeralNode"],
        move: chess.Move,
    ) -> None:
        self.parent = parent
        self.move: chess.Move = move
        self.variations: List["_EphemeralNode"] = []
        self.comment: str = ""
        self.nags: set[int] = set()

    def has_variation(self, move: chess.Move) -> bool:
        return any(v.move == move for v in self.variations)

    def variation(self, move: chess.Move) -> "_EphemeralNode":
        for v in self.variations:
            if v.move == move:
                return v
        raise KeyError(move)

    def add_variation(self, move: chess.Move) -> "_EphemeralNode":
        child = _EphemeralNode(self, move)
        self.variations.append(child)
        return child

    def remove_variation(self, child: "_EphemeralNode") -> None:
        self.variations.remove(child)

    def promote(self, child: "_EphemeralNode") -> None:
        idx = self.variations.index(child)
        if idx > 0:
            self.variations[idx - 1], self.variations[idx] = (
                self.variations[idx],
                self.variations[idx - 1],
            )


_AnyNode = Union[chess.pgn.GameNode, _EphemeralNode]


@dataclass(frozen=True)
class TreeNodeInfo:
    """Immutable descriptor of a single node in the game tree (Qt-free)."""

    node_id: int
    parent_id: Optional[int]
    move_uci: str
    san: str
    ply: int
    fullmove_number: int
    turn_before: chess.Color
    is_mainline: bool
    mainline_ply_index: Optional[int]
    anchor_mainline_ply: int
    depth: int
    variation_index: int
    branch_root_id: int
    is_current: bool
    comment: str
    nags: Tuple[int, ...]
    has_children: bool
    child_ids: Tuple[int, ...]
    can_promote: bool
    can_delete: bool
    is_ephemeral: bool = False


@dataclass(frozen=True)
class BranchBlock:
    """A variation branch line and any nested sub-branches keyed by move node_id."""

    branch_root_id: int
    replaces_node_id: int
    parent_node_id: int
    depth: int
    moves: Tuple[TreeNodeInfo, ...]
    sub_branches: Dict[int, Tuple["BranchBlock", ...]]


@dataclass
class _NodeRecord:
    node_id: int
    node: _AnyNode
    parent_id: Optional[int]
    board_before: chess.Board
    board_after: chess.Board
    move: Optional[chess.Move]
    san: str
    ply: int
    fullmove_number: int
    turn_before: chess.Color
    is_mainline: bool
    mainline_ply_index: Optional[int]
    anchor_mainline_ply: int
    depth: int
    variation_index: int
    branch_root_id: int
    is_ephemeral: bool
    child_ids: Tuple[int, ...] = ()


class GameModel:
    """``chess.pgn.Game``-backed game model supporting arbitrary-depth variation trees."""

    def __init__(self, game: Optional[chess.pgn.Game] = None) -> None:
        self._next_id: int = 1
        self._id_to_node: Dict[int, _AnyNode] = {}
        self._node_to_id: Dict[int, int] = {}
        self._records: Dict[int, _NodeRecord] = {}
        self._mainline_nodes: List[chess.pgn.GameNode] = []
        self._mainline_node_ids: List[int] = []
        self._tip_continuations: List[_EphemeralNode] = []
        self._current_node_id: int = 0
        self.set_game(game or chess.pgn.Game())

    def set_game(self, game: chess.pgn.Game) -> None:
        self.game: chess.pgn.Game = game
        self.start_board: chess.Board = game.board()
        self._next_id = 1
        self._id_to_node = {0: game}
        self._node_to_id = {id(game): 0}
        self._tip_continuations = []
        self._current_node_id = 0
        self._rebuild_mainline()
        self._sync_tree_index()

    # ---------- internal indexing ----------
    def _alloc_id(self, node: _AnyNode) -> int:
        existing = self._node_to_id.get(id(node))
        if existing is not None:
            return existing
        nid = self._next_id
        self._next_id += 1
        self._id_to_node[nid] = node
        self._node_to_id[id(node)] = nid
        return nid

    def _rebuild_mainline(self) -> None:
        self._mainline_nodes = [self.game]
        self.moves: List[chess.Move] = []
        self.boards: List[chess.Board] = [self.start_board.copy()]
        self.sans: List[str] = []

        b = self.start_board.copy()
        node: chess.pgn.GameNode = self.game
        while node.variations:
            nxt = node.variations[0]
            mv = nxt.move
            if mv is None:
                break
            try:
                san = b.san(mv)
            except ValueError:
                san = mv.uci()
            self.sans.append(san)
            b.push(mv)
            self.moves.append(mv)
            self.boards.append(b.copy())
            self._mainline_nodes.append(nxt)
            node = nxt

    def _sync_tree_index(self) -> None:
        new_records: Dict[int, _NodeRecord] = {}
        live_ids: set[int] = set()
        mainline_set = {id(n): idx for idx, n in enumerate(self._mainline_nodes)}
        tip_node_obj_id = id(self._mainline_nodes[-1]) if len(self._mainline_nodes) > 1 else None

        root_rec = _NodeRecord(
            node_id=0,
            node=self.game,
            parent_id=None,
            board_before=self.start_board.copy(),
            board_after=self.start_board.copy(),
            move=None,
            san="",
            ply=0,
            fullmove_number=self.start_board.fullmove_number,
            turn_before=self.start_board.turn,
            is_mainline=True,
            mainline_ply_index=0,
            anchor_mainline_ply=0,
            depth=0,
            variation_index=0,
            branch_root_id=0,
            is_ephemeral=False,
        )
        new_records[0] = root_rec
        live_ids.add(0)
        self._id_to_node[0] = self.game
        self._node_to_id[id(self.game)] = 0

        def _walk_children(
            parent_node: _AnyNode,
            parent_rec: _NodeRecord,
            board_at_parent: chess.Board,
        ) -> Tuple[int, ...]:
            child_ids: List[int] = []

            if isinstance(parent_node, chess.pgn.GameNode):
                for idx, child in enumerate(parent_node.variations):
                    mv = child.move
                    if mv is None:
                        continue
                    cid = self._alloc_id(child)
                    try:
                        san = board_at_parent.san(mv)
                    except ValueError:
                        san = mv.uci()
                    b_after = board_at_parent.copy()
                    b_after.push(mv)

                    ml_idx = mainline_set.get(id(child))
                    is_ml = ml_idx is not None
                    if is_ml:
                        depth = 0
                        branch_root_id = 0
                        anchor_ply = ml_idx
                    else:
                        if idx == 0 and not parent_rec.is_mainline:
                            depth = parent_rec.depth
                            branch_root_id = parent_rec.branch_root_id
                        else:
                            depth = parent_rec.depth + 1
                            branch_root_id = cid
                        anchor_ply = parent_rec.anchor_mainline_ply

                    rec = _NodeRecord(
                        node_id=cid,
                        node=child,
                        parent_id=parent_rec.node_id,
                        board_before=board_at_parent.copy(),
                        board_after=b_after,
                        move=mv,
                        san=san,
                        ply=parent_rec.ply + 1,
                        fullmove_number=board_at_parent.fullmove_number,
                        turn_before=board_at_parent.turn,
                        is_mainline=is_ml,
                        mainline_ply_index=ml_idx,
                        anchor_mainline_ply=anchor_ply,
                        depth=depth,
                        variation_index=idx,
                        branch_root_id=branch_root_id,
                        is_ephemeral=False,
                    )
                    new_records[cid] = rec
                    live_ids.add(cid)
                    rec.child_ids = _walk_children(child, rec, b_after)
                    child_ids.append(cid)

                if tip_node_obj_id is not None and id(parent_node) == tip_node_obj_id:
                    for e_idx, e_child in enumerate(self._tip_continuations):
                        mv = e_child.move
                        if mv not in board_at_parent.legal_moves:
                            continue
                        cid = self._alloc_id(e_child)
                        san = board_at_parent.san(mv)
                        b_after = board_at_parent.copy()
                        b_after.push(mv)
                        rec = _NodeRecord(
                            node_id=cid,
                            node=e_child,
                            parent_id=parent_rec.node_id,
                            board_before=board_at_parent.copy(),
                            board_after=b_after,
                            move=mv,
                            san=san,
                            ply=parent_rec.ply + 1,
                            fullmove_number=board_at_parent.fullmove_number,
                            turn_before=board_at_parent.turn,
                            is_mainline=False,
                            mainline_ply_index=None,
                            anchor_mainline_ply=parent_rec.anchor_mainline_ply,
                            depth=1,
                            variation_index=e_idx + 1,
                            branch_root_id=cid,
                            is_ephemeral=True,
                        )
                        new_records[cid] = rec
                        live_ids.add(cid)
                        rec.child_ids = _walk_children(e_child, rec, b_after)
                        child_ids.append(cid)
            else:
                for idx, e_child in enumerate(parent_node.variations):
                    mv = e_child.move
                    if mv not in board_at_parent.legal_moves:
                        continue
                    cid = self._alloc_id(e_child)
                    san = board_at_parent.san(mv)
                    b_after = board_at_parent.copy()
                    b_after.push(mv)
                    depth = parent_rec.depth if idx == 0 else parent_rec.depth + 1
                    branch_root_id = parent_rec.branch_root_id if idx == 0 else cid
                    rec = _NodeRecord(
                        node_id=cid,
                        node=e_child,
                        parent_id=parent_rec.node_id,
                        board_before=board_at_parent.copy(),
                        board_after=b_after,
                        move=mv,
                        san=san,
                        ply=parent_rec.ply + 1,
                        fullmove_number=board_at_parent.fullmove_number,
                        turn_before=board_at_parent.turn,
                        is_mainline=False,
                        mainline_ply_index=None,
                        anchor_mainline_ply=parent_rec.anchor_mainline_ply,
                        depth=depth,
                        variation_index=idx,
                        branch_root_id=branch_root_id,
                        is_ephemeral=True,
                    )
                    new_records[cid] = rec
                    live_ids.add(cid)
                    rec.child_ids = _walk_children(e_child, rec, b_after)
                    child_ids.append(cid)

            return tuple(child_ids)

        root_rec.child_ids = _walk_children(self.game, root_rec, self.start_board)

        # Prune dead node IDs while preserving IDs of surviving nodes
        for dead_id in [nid for nid in self._id_to_node if nid not in live_ids]:
            dead_node = self._id_to_node.pop(dead_id, None)
            if dead_node is not None:
                self._node_to_id.pop(id(dead_node), None)

        self._records = new_records
        self._mainline_node_ids = [self._node_to_id[id(n)] for n in self._mainline_nodes]
        if self._current_node_id not in self._records:
            self._current_node_id = 0

    def _current_record(self) -> _NodeRecord:
        return self._records[self._current_node_id]

    def _make_info(self, rec: _NodeRecord) -> TreeNodeInfo:
        node = rec.node
        comment = getattr(node, "comment", "") or ""
        nags = tuple(sorted(getattr(node, "nags", ())))
        return TreeNodeInfo(
            node_id=rec.node_id,
            parent_id=rec.parent_id,
            move_uci=rec.move.uci() if rec.move is not None else "",
            san=rec.san,
            ply=rec.ply,
            fullmove_number=rec.fullmove_number,
            turn_before=rec.turn_before,
            is_mainline=rec.is_mainline,
            mainline_ply_index=rec.mainline_ply_index,
            anchor_mainline_ply=rec.anchor_mainline_ply,
            depth=rec.depth,
            variation_index=rec.variation_index,
            branch_root_id=rec.branch_root_id,
            is_current=(rec.node_id == self._current_node_id),
            comment=comment,
            nags=nags,
            has_children=bool(rec.child_ids),
            child_ids=rec.child_ids,
            can_promote=self.can_promote_variation(rec.node_id),
            can_delete=self.can_delete_variation(rec.node_id),
            is_ephemeral=rec.is_ephemeral,
        )

    def _is_descendant_or_self(self, candidate_id: int, ancestor_id: int) -> bool:
        cur: Optional[int] = candidate_id
        while cur is not None:
            if cur == ancestor_id:
                return True
            rec = self._records.get(cur)
            cur = rec.parent_id if rec is not None else None
        return False

    # ---------- core properties ----------
    @property
    def current_node_id(self) -> int:
        return self._current_node_id

    @property
    def current_node(self) -> _AnyNode:
        return self._records[self._current_node_id].node

    @property
    def is_on_mainline(self) -> bool:
        return self._current_record().is_mainline

    @property
    def in_variation(self) -> bool:
        return not self.is_on_mainline

    @property
    def has_variations(self) -> bool:
        return any(not rec.is_mainline for rec in self._records.values())

    @property
    def ply(self) -> int:
        """Mainline ply (0..N), or anchor mainline ply while exploring a variation."""
        rec = self._current_record()
        if rec.is_mainline:
            return rec.ply
        return rec.anchor_mainline_ply

    @property
    def current_ply(self) -> int:
        """Actual half-move depth of the currently selected node from start_board."""
        return self._current_record().ply

    @property
    def variation_anchor_ply(self) -> int:
        rec = self._current_record()
        return 0 if rec.is_mainline else rec.anchor_mainline_ply

    @property
    def board(self) -> chess.Board:
        return self._current_record().board_after

    @property
    def current_board(self) -> chess.Board:
        return self.board

    @property
    def last_move(self) -> Optional[chess.Move]:
        return self._current_record().move

    def board_at(self, ply: int) -> chess.Board:
        idx = max(0, min(len(self.moves), ply))
        return self.boards[idx]

    def mainline_node_id(self, ply: int) -> Optional[int]:
        if 0 <= ply < len(self._mainline_node_ids):
            return self._mainline_node_ids[ply]
        return None

    # ---------- legacy variation path helpers ----------
    def _active_variation_records(self) -> List[_NodeRecord]:
        """Records from the mainline anchor through current_node and its primary continuation."""
        if self.is_on_mainline:
            return []
        prefix: List[_NodeRecord] = []
        rec = self._current_record()
        while not rec.is_mainline and rec.parent_id is not None:
            prefix.append(rec)
            rec = self._records[rec.parent_id]
        prefix.reverse()

        tail: List[_NodeRecord] = []
        cur = self._current_record()
        while cur.child_ids:
            nxt = self._records[cur.child_ids[0]]
            tail.append(nxt)
            cur = nxt
        return prefix + tail

    @property
    def variation_moves(self) -> List[chess.Move]:
        return [r.move for r in self._active_variation_records() if r.move is not None]

    @property
    def variation_ply(self) -> int:
        if self.is_on_mainline:
            return 0
        depth = 0
        rec = self._current_record()
        while not rec.is_mainline and rec.parent_id is not None:
            depth += 1
            rec = self._records[rec.parent_id]
        return depth

    def variation_san(self) -> List[str]:
        """Formatted numbered SAN moves for the active variation (e.g. ['3. Bc4', '3... Nf6'])."""
        recs = self._active_variation_records()
        out: List[str] = []
        for r in recs:
            n = r.fullmove_number
            out.append(f"{n}. {r.san}" if r.turn_before == chess.WHITE else f"{n}... {r.san}")
        return out

    # ---------- navigation ----------
    def go_to_node(self, node_id: int) -> bool:
        if node_id not in self._records:
            return False
        changed = node_id != self._current_node_id
        self._current_node_id = node_id
        return changed

    def go(self, ply: int) -> bool:
        clamped = max(0, min(len(self.moves), ply))
        target_id = self._mainline_node_ids[clamped]
        return self.go_to_node(target_id)

    def go_to(self, ply: int) -> bool:
        return self.go(ply)

    def step_forward(self, variation_index: int = 0) -> bool:
        rec = self._current_record()
        if rec.is_mainline and rec.mainline_ply_index == len(self.moves) and variation_index == 0:
            # Do not accidentally step from mainline tip into ephemeral continuations
            return False
        if not rec.child_ids:
            return False
        if 0 <= variation_index < len(rec.child_ids):
            return self.go_to_node(rec.child_ids[variation_index])
        return False

    def next_move(self) -> bool:
        return self.step_forward(0)

    def step_back(self) -> bool:
        rec = self._current_record()
        if rec.parent_id is None:
            return False
        return self.go_to_node(rec.parent_id)

    def prev_move(self) -> bool:
        return self.step_back()

    def go_start(self) -> bool:
        return self.go_to_node(0)

    def first(self) -> bool:
        return self.go_start()

    def go_end(self) -> bool:
        return self.go(len(self.moves))

    def last(self) -> bool:
        return self.go_end()

    def go_branch_end(self) -> bool:
        """Advance to the tip of the currently active branch (or mainline end if on mainline)."""
        if self.is_on_mainline:
            return self.go_end()
        cur_id = self._current_node_id
        moved = False
        while True:
            rec = self._records[cur_id]
            if not rec.child_ids:
                break
            cur_id = rec.child_ids[0]
            moved = True
        if moved:
            self._current_node_id = cur_id
        return moved

    def return_to_mainline(self) -> bool:
        if self.is_on_mainline:
            return False
        return self.go(self.variation_anchor_ply)

    def exit_variation(self) -> None:
        self.return_to_mainline()

    def _sibling_ids(self, node_id: int) -> Tuple[int, ...]:
        rec = self._records.get(node_id)
        if rec is None or rec.parent_id is None:
            return ()
        parent_rec = self._records[rec.parent_id]
        return parent_rec.child_ids

    def next_sibling_variation(self) -> bool:
        sibs = self._sibling_ids(self._current_node_id)
        if len(sibs) <= 1:
            return False
        idx = sibs.index(self._current_node_id)
        if idx + 1 < len(sibs):
            return self.go_to_node(sibs[idx + 1])
        return False

    def prev_sibling_variation(self) -> bool:
        sibs = self._sibling_ids(self._current_node_id)
        if len(sibs) <= 1:
            return False
        idx = sibs.index(self._current_node_id)
        if idx > 0:
            return self.go_to_node(sibs[idx - 1])
        return False

    # ---------- playing moves ----------
    def play_move(self, move: chess.Move) -> Optional[int]:
        """Play a legal move non-destructively in the variation tree.

        - If ``move`` matches an existing child of the current node, navigates to it.
        - Otherwise adds a new variation (or continues the current variation) without
          ever altering the game's mainline.
        - At the mainline tip of a loaded game, attaches an ephemeral post-tip node
          so ``self.game.mainline_moves()`` and ``game_canonical_hash`` stay invariant.
        Returns the new ``current_node_id``, or ``None`` if illegal.
        """
        cur_rec = self._current_record()
        if move not in cur_rec.board_after.legal_moves:
            return None

        # Step into existing child if already present (prevents duplicate siblings)
        for cid in cur_rec.child_ids:
            if self._records[cid].move == move:
                self._current_node_id = cid
                return cid

        cur_node = cur_rec.node

        # Mainline tip of a non-empty game -> ephemeral continuation (keeps mainline_moves untouched)
        if cur_rec.is_mainline and cur_rec.mainline_ply_index == len(self.moves) and len(self.moves) > 0:
            e_child = _EphemeralNode(cur_node, move)
            self._tip_continuations.append(e_child)
            new_id = self._alloc_id(e_child)
            self._current_node_id = new_id
            self._sync_tree_index()
            return new_id

        # Blank game with 0 mainline moves -> extend mainline via push_user so self.game stays valid
        if len(self.moves) == 0 and cur_rec.node_id == 0:
            self.push_user(move)
            return self._current_node_id

        # Standard PGN variation or continuation inside an existing variation/ephemeral branch
        new_node = cur_node.add_variation(move)
        new_id = self._alloc_id(new_node)
        self._current_node_id = new_id
        self._sync_tree_index()
        return new_id

    def enter_variation_move(self, move: chess.Move) -> bool:
        """Legacy-compatible wrapper around ``play_move`` returning bool."""
        return self.play_move(move) is not None

    def push_variation_move(self, move: chess.Move) -> bool:
        """Alias for ``enter_variation_move``."""
        return self.enter_variation_move(move)

    def push_user(self, move: chess.Move) -> None:
        """Scratchpad / New Game mainline move: follows mainline if matching, else truncates and appends."""
        if self.in_variation:
            self.return_to_mainline()
        cur_ply = self.ply
        if cur_ply < len(self.moves) and self.moves[cur_ply] == move:
            self.go(cur_ply + 1)
            return

        anchor_node = self._mainline_nodes[cur_ply]
        anchor_node.variations.clear()
        self._tip_continuations.clear()
        new_node = anchor_node.add_variation(move)
        self._rebuild_mainline()
        new_id = self._alloc_id(new_node)
        self._current_node_id = new_id
        self._sync_tree_index()

    # ---------- context-menu variation editing ----------
    def can_promote_variation(self, node_id: int) -> bool:
        """True if the variation branch containing ``node_id`` can safely be promoted.

        Never allows promoting into ``variations[0]`` of a mainline parent, protecting
        the game's mainline and cached Game Review.
        """
        rec = self._records.get(node_id)
        if rec is None or rec.is_mainline or rec.node_id == 0:
            return False
        b_rec = self._records.get(rec.branch_root_id)
        if b_rec is None or b_rec.parent_id is None:
            return False
        b_node = b_rec.node
        p_rec = self._records[b_rec.parent_id]

        if isinstance(b_node, _EphemeralNode) and b_node in self._tip_continuations:
            return self._tip_continuations.index(b_node) > 0

        p_node = p_rec.node
        try:
            idx = p_node.variations.index(b_node)  # type: ignore[arg-type]
        except ValueError:
            return False
        if p_rec.is_mainline:
            return idx > 1
        return idx >= 1

    def promote_variation(self, node_id: int) -> bool:
        """Promote the variation branch containing ``node_id`` one rank up among siblings."""
        if not self.can_promote_variation(node_id):
            return False
        rec = self._records[node_id]
        b_rec = self._records[rec.branch_root_id]
        b_node = b_rec.node
        assert b_rec.parent_id is not None
        p_node = self._records[b_rec.parent_id].node

        if isinstance(b_node, _EphemeralNode) and b_node in self._tip_continuations:
            idx = self._tip_continuations.index(b_node)
            self._tip_continuations[idx - 1], self._tip_continuations[idx] = (
                self._tip_continuations[idx],
                self._tip_continuations[idx - 1],
            )
        else:
            p_node.promote(b_node)  # type: ignore[arg-type]

        self._sync_tree_index()
        return True

    def can_delete_variation(self, node_id: int) -> bool:
        """True iff ``node_id`` is a non-mainline variation node."""
        rec = self._records.get(node_id)
        return rec is not None and not rec.is_mainline and rec.node_id != 0

    def delete_variation(self, node_id: int) -> bool:
        """Delete the entire variation branch containing ``node_id``."""
        if not self.can_delete_variation(node_id):
            return False
        rec = self._records[node_id]
        b_id = rec.branch_root_id
        b_rec = self._records.get(b_id)
        if b_rec is None or b_rec.parent_id is None:
            return False

        parent_id = b_rec.parent_id
        if self._is_descendant_or_self(self._current_node_id, b_id):
            self._current_node_id = parent_id

        b_node = b_rec.node
        p_node = self._records[parent_id].node
        if isinstance(b_node, _EphemeralNode) and b_node in self._tip_continuations:
            self._tip_continuations.remove(b_node)
        else:
            p_node.remove_variation(b_node)  # type: ignore[arg-type]

        self._sync_tree_index()
        return True

    def delete_from_node(self, node_id: int) -> bool:
        """Truncate a non-mainline branch starting at ``node_id`` (keeps earlier moves of the branch)."""
        if not self.can_delete_variation(node_id):
            return False
        rec = self._records[node_id]
        if rec.parent_id is None:
            return False

        parent_id = rec.parent_id
        if self._is_descendant_or_self(self._current_node_id, node_id):
            self._current_node_id = parent_id

        node = rec.node
        p_node = self._records[parent_id].node
        if isinstance(node, _EphemeralNode) and node in self._tip_continuations:
            self._tip_continuations.remove(node)
        else:
            p_node.remove_variation(node)  # type: ignore[arg-type]

        self._sync_tree_index()
        return True

    # ---------- comments ----------
    def get_comment(self, node_id: int) -> str:
        rec = self._records.get(node_id)
        if rec is None:
            return ""
        return getattr(rec.node, "comment", "") or ""

    def set_comment(self, node_id: int, text: str) -> bool:
        rec = self._records.get(node_id)
        if rec is None:
            return False
        rec.node.comment = text.strip()
        return True

    # ---------- tree inspection & serialization for UI ----------
    def get_node_info(self, node_id: int) -> Optional[TreeNodeInfo]:
        rec = self._records.get(node_id)
        if rec is None:
            return None
        return self._make_info(rec)

    def get_child_choices(self, node_id: Optional[int] = None) -> List[TreeNodeInfo]:
        nid = self._current_node_id if node_id is None else node_id
        rec = self._records.get(nid)
        if rec is None:
            return []
        return [self._make_info(self._records[cid]) for cid in rec.child_ids]

    def get_mainline_nodes(self) -> List[TreeNodeInfo]:
        """Return all mainline move nodes (ply 1..N, skipping root)."""
        return [self._make_info(self._records[nid]) for nid in self._mainline_node_ids[1:]]

    def _build_branch_block(
        self,
        branch_root_id: int,
        replaces_node_id: int,
        parent_node_id: int,
    ) -> BranchBlock:
        root_rec = self._records[branch_root_id]
        moves: List[TreeNodeInfo] = []
        sub_branches: Dict[int, Tuple[BranchBlock, ...]] = {}

        cur_rec: Optional[_NodeRecord] = root_rec
        while cur_rec is not None:
            moves.append(self._make_info(cur_rec))
            if not cur_rec.child_ids:
                break
            primary_id = cur_rec.child_ids[0]
            alt_ids = cur_rec.child_ids[1:]
            if alt_ids:
                # Sibling alternatives replace `primary_id` (standard PGN order)
                sub_branches[primary_id] = tuple(
                    self._build_branch_block(alt_id, primary_id, cur_rec.node_id)
                    for alt_id in alt_ids
                )
            cur_rec = self._records[primary_id]

        return BranchBlock(
            branch_root_id=branch_root_id,
            replaces_node_id=replaces_node_id,
            parent_node_id=parent_node_id,
            depth=root_rec.depth,
            moves=tuple(moves),
            sub_branches=sub_branches,
        )

    def get_mainline_branches(self) -> Dict[int, Tuple[BranchBlock, ...]]:
        """Map mainline move ``node_id`` -> sibling ``BranchBlock``s anchored after that move.

        For a variation branching at mainline ply ``k`` (replacing ply ``k+1``), the key is
        ``mainline_node_id(k + 1)`` (matching standard PGN placement). Any ephemeral
        post-tip continuations attach to ``mainline_node_id(len(self.moves))``.
        """
        result: Dict[int, Tuple[BranchBlock, ...]] = {}
        for ply_idx, ml_id in enumerate(self._mainline_node_ids):
            rec = self._records[ml_id]
            if ply_idx < len(self._mainline_node_ids) - 1:
                primary_next_id = self._mainline_node_ids[ply_idx + 1]
                alt_ids = [cid for cid in rec.child_ids if cid != primary_next_id]
                if alt_ids:
                    result[primary_next_id] = tuple(
                        self._build_branch_block(alt_id, primary_next_id, ml_id)
                        for alt_id in alt_ids
                    )
            elif rec.child_ids and ply_idx > 0:
                # Ephemeral post-tip continuations anchored after the final mainline move
                result[ml_id] = tuple(
                    self._build_branch_block(cid, ml_id, ml_id)
                    for cid in rec.child_ids
                )
        return result

    def get_flat_tree(self) -> List[TreeNodeInfo]:
        """Flat list of all move nodes (excluding root) in standard PGN reading order."""
        out: List[TreeNodeInfo] = []

        def _emit_line(start_id: int) -> None:
            cur_id: Optional[int] = start_id
            while cur_id is not None:
                rec = self._records[cur_id]
                out.append(self._make_info(rec))
                parent_rec = self._records[rec.parent_id] if rec.parent_id is not None else None
                # After emitting the primary child of a parent, emit that parent's side variations
                if (
                    parent_rec is not None
                    and parent_rec.child_ids
                    and parent_rec.child_ids[0] == cur_id
                    and len(parent_rec.child_ids) > 1
                ):
                    for alt_id in parent_rec.child_ids[1:]:
                        _emit_line(alt_id)

                if not rec.child_ids:
                    break
                # At mainline tip, child_ids are ephemeral post-tip continuations
                if rec.is_mainline and rec.mainline_ply_index == len(self.moves):
                    for tip_id in rec.child_ids:
                        _emit_line(tip_id)
                    break
                cur_id = rec.child_ids[0]

        if len(self._mainline_node_ids) > 1:
            _emit_line(self._mainline_node_ids[1])
        return out

    def move_number_label(self, ply_index: int) -> str:
        """Formatted SAN label with move number, e.g. '12. Nf3' / '12... Nc6' (0-based ply_index)."""
        b = self.boards[ply_index]
        n = b.fullmove_number
        return f"{n}. {self.sans[ply_index]}" if b.turn == chess.WHITE else f"{n}... {self.sans[ply_index]}"
