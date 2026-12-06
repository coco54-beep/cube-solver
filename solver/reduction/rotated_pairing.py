"""Short pairing routes using rotated and inverse 4×4 wing exchanges."""

from collections import defaultdict, deque
from functools import lru_cache
from heapq import nsmallest
from operator import eq, itemgetter

from cube.appearance import ROTATIONS, transform_frame
from cube.coordinates import FACE_NORMALS
from cube.cube4 import Cube4
from cube.notation import parse_move_str
from solver.reduction.center_solver import centers_solved
from solver.reduction.edge_pairing import OUTER, P, SLOTS, WINGS, _BR_TOP, _FR_BOTTOM, _POS_TBL

_INDEX = {position: i for i, position in enumerate(WINGS)}
_PAIRS = tuple(tuple(_INDEX[pos] for pos in slot) for slot in SLOTS.values())
_FIRST, _SECOND = (itemgetter(*indices) for indices in zip(*_PAIRS))
_MATE = {a: b for pair in _PAIRS for a, b in (pair, pair[::-1])}
_FACES = 'RLUDFBrludfb'
_TOKENS = tuple(face + suffix for face in _FACES for suffix in ('', '', '2', "'"))


def _encode(token):
    face, wide, count = parse_move_str(token)
    return 4 * _FACES.index(face.lower() if wide else face) + count


def _inverse(turn):
    return turn // 4 * 4 + (-turn) % 4


def _compress(word):
    moves = bytearray()
    for turn in word:
        layer = turn // 4
        if moves and moves[-1] // 4 == layer:
            amount = (moves.pop() + turn) % 4
            if amount:
                moves.append(4 * layer + amount)
        else:
            moves.append(turn)
    return bytes(moves)


def _join(prefix, suffix):
    """Concatenate reduced words, cancelling only at their shared boundary."""
    end, start = len(prefix), 0
    while end and start < len(suffix):
        left, right = prefix[end - 1], suffix[start]
        layer = left & ~3
        if layer != right & ~3:
            break
        end -= 1
        start += 1
        amount = (left + right) & 3
        if amount:
            return prefix[:end] + bytes((layer + amount,)) + suffix[start:]
    return prefix[:end] + suffix[start:]


@lru_cache(maxsize=1)
def _exchanges():
    """Shortest setup routes for each spatial version of the wing swap."""
    forward = {_encode(move): tuple(_INDEX[positions[pos]] for pos in WINGS)
               for move, positions in _POS_TBL.items()}
    pullbacks = {move: tuple(perm.index(i) for i in range(len(WINGS)))
                 for move, perm in forward.items()}
    face_at = {normal: face for face, normal in FACE_NORMALS.items()}
    catalogue = defaultdict(dict)
    for rotation in ROTATIONS:
        def rotate(point):
            return tuple(round(value) for value in transform_frame(rotation, point))

        faces = {face: face_at[rotate(normal)] for face, normal in FACE_NORMALS.items()}
        word = bytes(_encode((faces[move[0].upper()].lower() if move[0].islower()
                             else faces[move[0]]) + move[1:]) for move in P)
        goal = tuple(sorted(_INDEX[rotate(pos)] for pos in (_FR_BOTTOM, _BR_TOP)))
        for primitive in (word, bytes(_inverse(turn) for turn in reversed(word))):
            solved = Cube4.solved()
            solved.apply_moves([_TOKENS[move] for move in primitive])
            effect = bytes(_INDEX[solved.cubies[pos].home] for pos in WINGS)
            queue = deque([(goal, b'', effect)])
            seen = {goal}
            while queue:
                pair, setup, permutation = queue.popleft()
                route = setup + primitive + bytes(_inverse(turn) for turn in reversed(setup))
                prior = catalogue[pair].get(permutation)
                if prior is None or len(route) < len(prior):
                    catalogue[pair][permutation] = route
                if len(setup) == 3:
                    continue
                for turn, destinations in forward.items():
                    shifted = tuple(sorted(destinations[i] for i in pair))
                    if shifted in seen:
                        continue
                    seen.add(shifted)
                    back = _inverse(turn)
                    pullback, pushback = pullbacks[turn], pullbacks[back]
                    mapped = bytes(pushback[permutation[i]] for i in pullback)
                    queue.append((shifted, bytes((back,)) + setup, mapped))

    return {pair: tuple((itemgetter(*permutation), _compress(route))
                        for permutation, route in nsmallest(5, options.items(), key=lambda item: len(item[1])))
            for pair, options in catalogue.items()}


def _paired(wings):
    return sum(map(eq, _FIRST(wings), _SECOND(wings)))


@lru_cache(maxsize=1)
def _short_exchanges():
    """Index shorter centre-preserving formulas by the wing pairs they can create."""
    outer = tuple(map(_encode, OUTER))
    wide_turns = tuple(map(_encode, 'rludfb'))
    original = {tuple(sorted(pair)) for pair in _PAIRS}
    catalogue = {}
    for wide in wide_turns:
        axis = (wide // 8) % 3
        for a in outer:
            if a // 8 == axis:
                continue
            for b in outer:
                if b // 8 == a // 8:
                    continue
                middle = (a, b, _inverse(a))
                # An outer turn parallel to the wide turn can remain at the
                # end of the conjugate without rotating a split centre face.
                if b // 8 != axis:
                    middle += (_inverse(b),)
                word = bytes((wide, *middle, _inverse(wide)))
                solved = Cube4.solved()
                solved.apply_moves([_TOKENS[turn] for turn in word])
                if not centers_solved(solved):
                    continue
                effect = bytes(_INDEX[solved.cubies[pos].home] for pos in WINGS)
                if effect not in catalogue or len(word) < len(catalogue[effect]):
                    catalogue[effect] = word
    by_pair = defaultdict(list)
    formulas = []
    for effect, word in catalogue.items():
        pairs = {tuple(sorted((effect[a], effect[b]))) for a, b in _PAIRS}
        new_pairs = pairs - original
        if not new_pairs:
            continue
        index = len(formulas)
        formulas.append((itemgetter(*_FIRST(effect)), itemgetter(*_SECOND(effect)),
                         itemgetter(*effect), _compress(word)))
        for pair in new_pairs:
            by_pair[pair].append(index)
    return formulas, by_pair


def pairing_routes(cube, cancel_event=None, width=24, *, short_exchanges=False, limit=1):
    """Keep distinct paired states so parity and the outer finish can be compared."""
    if cancel_event is not None and cancel_event.is_set():
        raise ValueError("edge pairing cancelled")
    exchanges = _exchanges()
    identifiers = {}
    colours = []
    for position in WINGS:
        key = frozenset(cube.cubies[position].stickers.values())
        colours.append(identifiers.setdefault(key, len(identifiers)))
    starting = bytes(colours)
    formulas, by_pair = _short_exchanges() if short_exchanges else ((), {})
    beam = [(starting, b'', _paired(starting))]
    finished = {}
    for _ in range(13):
        if cancel_event is not None and cancel_event.is_set():
            raise ValueError("edge pairing cancelled")
        candidates = {}
        for wings, word, paired in beam:
            if paired == 12:
                if wings not in finished or len(word) < len(finished[wings]):
                    finished[wings] = word
                continue
            cutoff = max(map(len, finished.values())) if len(finished) >= limit else float('inf')
            if formulas:
                matching = [[] for _ in identifiers]
                for i, colour in enumerate(wings):
                    matching[colour].append(i)
                reachable = {index for group in matching
                             for index in by_pair.get(tuple(group), ())}
                for index in sorted(reachable):
                    first, second, permutation, turns = formulas[index]
                    count = sum(map(eq, first(wings), second(wings)))
                    if count <= paired:
                        continue
                    route = _join(word, turns)
                    if len(route) >= cutoff:
                        continue
                    child = bytes(permutation(wings))
                    previous = candidates.get(child)
                    if previous is None or len(route) < len(previous[0]):
                        candidates[child] = route, count
            swaps = set()
            for wing, mate in _MATE.items():
                if wings[wing] == wings[mate]:
                    continue
                partner = wings.index(wings[mate])
                if partner == mate:
                    partner = wings.index(wings[mate], mate + 1)
                swaps.add(tuple(sorted((wing, partner))))
            for pair in sorted(swaps):
                for permutation, turns in exchanges.get(pair, ()):
                    child = bytes(permutation(wings))
                    count = _paired(child)
                    if count <= paired:
                        continue
                    route = _join(word, turns)
                    if len(route) >= cutoff:
                        continue
                    previous = candidates.get(child)
                    if previous is None or len(route) < len(previous[0]):
                        candidates[child] = route, count
        if not candidates:
            break
        if len(finished) > limit:
            finished = dict(nsmallest(limit, finished.items(), key=lambda item: len(item[1])))
        selected = nsmallest(width, candidates.items(),
                             key=lambda item: len(item[1][0]) + 11 * (12 - item[1][1]))
        beam = [(wings, route, count) for wings, (route, count) in selected]
    return [[_TOKENS[turn] for turn in word] for word in nsmallest(limit, finished.values(), key=len)]
