"""Optional last-layer lookup for ordinary third-order Megaminx."""

from collections import defaultdict
from functools import lru_cache
from itertools import permutations
from pathlib import Path
from struct import unpack_from
import zlib

from cube.polyhedral import Move, geometry
from solver.polyhedral import inverse, simplify
from solver.polyhedral_optimize import _verify


# The upstream table orders the five slots around U by its cyclic neighbour
# list. Each tuple starts with its U sticker, then follows the upstream twist
# convention. The conversion was checked against all twelve face turns.
_CORNERS = ((23, 24, 25), (15, 16, 17), (10, 11, 12), (5, 6, 7), (20, 22, 21))
_EDGES = ((18, 19), (13, 14), (8, 9), (3, 4), (1, 2))
_ORIENTATION_STATES = 77760
_PERMUTATION_STATES = 3600
_TABLE_HEADER = b'MXLL1'
_DONE = 65535


@lru_cache(maxsize=1)
def _data():
    path = Path(__file__).with_name('data') / 'neichen_megaminx_ll.bin'
    try:
        raw = zlib.decompress(path.read_bytes())
    except (OSError, zlib.error):
        return None
    start = len(_TABLE_HEADER)
    end = start + 2 * (_ORIENTATION_STATES + _PERMUTATION_STATES)
    if not raw.startswith(_TABLE_HEADER) or len(raw) <= end or raw[-1]:
        return None
    words = raw[end:-1].split(b'\0')
    if len(words) != 39059 or any(not word or any(t >= 60 or t % 5 == 0 for t in word) for word in words):
        return None
    return raw[start:end], words


@lru_cache(maxsize=1)
def _model():
    from solver.megaminx_routes import _routes

    model = geometry('megaminx', 3)
    goal = bytes(s.face for s in model.stickers)
    corner_ids = {tuple(sorted(goal[s] for s in slots)): i for i, slots in enumerate(_CORNERS)}
    edge_ids = {tuple(sorted(goal[s] for s in slots)): i for i, slots in enumerate(_EDGES)}
    even = {p: i for i, p in enumerate(p for p in permutations(range(5))
                                      if sum(x > y for j, x in enumerate(p) for y in p[j + 1:]) % 2 == 0)}
    turns = {5 * axis + amount: bytes(model.inverse_permutation(Move(axis, 0, amount)))
             for axis in range(12) for amount in range(1, 5)}
    masks = [0] * len(goal)
    for piece in model.pieces:
        mask = sum(1 << goal[s] for s in piece) if len(piece) > 1 else 0
        for i in piece:
            masks[i] = mask
    frames = defaultdict(list)
    for pullback, _, undo in _routes(model):
        color_map = bytes(inverse(undo)) + bytes(range(12, 256))
        frames[undo[0]].append((pullback, color_map, undo))
    return goal, corner_ids, edge_ids, even, turns, tuple(masks), frames


def _slots(colors, slots, identities):
    painted = [tuple(colors[s] for s in group) for group in slots]
    ranks = tuple(identities[tuple(sorted(group))] for group in painted)
    return ranks, tuple(group.index(0) for group in painted)


def _orientation_index(values, base):
    index = 0
    for value in values[:-1]:
        index = index * base + value
    return index


def solve_canonical(colors, cancel=None):
    """Solve a U-layer state with the other pieces in their solved slots."""
    data = _data()
    if data is None:
        return None
    lookups, words = data
    goal, corner_ids, edge_ids, even, turns, _, _ = _model()
    result = []
    try:
        for stage in (0, 1):
            for _ in range(40):
                if cancel and cancel():
                    raise InterruptedError()
                corners, twists = _slots(colors, _CORNERS, corner_ids)
                edges, flips = _slots(colors, _EDGES, edge_ids)
                if stage == 0:
                    index = (even[edges] * 16 + _orientation_index(flips, 2)) * 81 + _orientation_index(twists, 3)
                else:
                    index = _ORIENTATION_STATES + even[corners] * 60 + even[edges]
                macro, = unpack_from('<H', lookups, 2 * index)
                if macro == _DONE:
                    break
                for move in words[macro]:
                    colors = bytes(colors[i] for i in turns[move])
                    result.append(Move(move // 5, 0, move % 5))
            else:
                return None
    except (IndexError, KeyError, ValueError):
        return None
    return simplify(result, 5) if colors == goal else None


def shorten_last_layer(cube, solution, cancel=None):
    """Compare exact last-layer finishes along an existing solution."""
    if len(solution) < 2:
        return tuple(solution)
    goal, _, _, _, _, masks, frames = _model()
    work = cube.entered()
    best = tuple(solution)
    for i, next_move in enumerate(solution):
        if cancel and cancel():
            raise InterruptedError()
        if i >= len(best) - 1:
            break
        possible_faces = (1 << 12) - 1
        for at, (actual, expected) in enumerate(zip(work.colors, goal)):
            if actual != expected:
                possible_faces &= masks[at]
                if not possible_faces:
                    break
        for face in range(12):
            if not possible_faces & (1 << face):
                continue
            for pullback, color_map, undo in frames[face]:
                oriented = bytes(work.colors[j] for j in pullback).translate(color_map)
                finish = solve_canonical(oriented, cancel)
                if finish is not None:
                    tail = tuple(Move(undo[move.axis], 0, move.amount) for move in finish)
                    candidate = simplify(tuple(solution[:i]) + tail, 5)
                    if len(candidate) < len(best) and _verify(cube, candidate):
                        best = candidate
        work.apply_move(next_move)
    return best
