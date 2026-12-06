"""Short entered-state Square-2 routes using the real two rings and slice."""
from functools import lru_cache
import json
from pathlib import Path
import zlib

from solver.polyhedral import inverse


_IDENTITY = bytes(range(26))


@lru_cache(maxsize=1)
def actions():
    from solver.square_family import _perm

    # Two extra positions encode the visible orientation of the middle layer.
    moves = [(axis, amount) for axis in (0, 1) for amount in range(1, 12)] + [(2, 1)]
    return {move: _perm(move) + ((25, 24) if move[0] == 2 else (24, 25)) for move in moves}


def inverse_word(word):
    return tuple((axis, 1 if axis == 2 else -amount % 12) for axis, amount in reversed(word))


def compact(word):
    result = []
    for axis, amount in word:
        if result and result[-1][0] == axis:
            amount += result.pop()[1]
        amount %= 2 if axis == 2 else 12
        if amount:
            result.append((axis, amount))
    return tuple(result)


@lru_cache(maxsize=1)
def _chains():
    try:
        asset = Path(__file__).with_name('data') / 'square2_chains.bin'
        records = json.loads(zlib.decompress(asset.read_bytes()))
    except (OSError, ValueError, zlib.error):
        return ()
    if records.get('version') != 1:
        return ()
    moves = actions()
    chains = []
    for chain in records['chains']:
        rows = []
        for pivot, entries in chain:
            row = {}
            for slot, raw in entries.items():
                word = inverse_word(raw)
                permutation = tuple(range(26))
                for move in word:
                    action = moves[move]
                    permutation = tuple(action[p] for p in permutation)
                row[int(slot)] = bytes.maketrans(_IDENTITY, bytes(permutation)), word
            rows.append((pivot, row))
        chains.append(rows)
    return tuple(chains)


@lru_cache(maxsize=1)
def _frames():
    moves = actions()
    frames = []
    for swap in (False, True):
        for reflect in (False, True):
            slots = []
            for slot in range(24):
                layer, offset = divmod(slot, 12)
                if reflect:
                    offset = 5 - offset
                if swap:
                    layer, offset = 1 - layer, offset + 6
                slots.append(12 * layer + offset % 12)
            slots = tuple(slots) + (24, 25)
            mapped = {}
            for axis, amount in moves:
                other = (2, 1) if axis == 2 else (1 - axis if swap else axis, -amount % 12 if reflect else amount)
                mapped[axis, amount] = other
            if all(tuple(moves[other][slots[i]] for i in range(26)) ==
                   tuple(slots[p] for p in moves[move]) for move, other in mapped.items()):
                frames.append((slots, {new: old for old, new in mapped.items()}))
    return tuple(frames)


def _shortest(state, chains):
    best = None
    for slots, turn_back in _frames():
        projected = [0] * 26
        for home, position in enumerate(state):
            projected[slots[home]] = slots[position]
        for backwards, orientation in ((False, projected), (True, inverse(projected))):
            for rows in chains:
                current = bytes(orientation)
                word = []
                for pivot, row in rows:
                    step = row.get(current[pivot])
                    if step is None:
                        break
                    action, suffix = step
                    current = current.translate(action)
                    word.extend(suffix)
                if current != _IDENTITY:
                    continue
                forward = inverse_word(word) if backwards else word
                candidate = compact(turn_back[m] for m in forward)
                if best is None or len(candidate) < len(best):
                    best = candidate
    return best


@lru_cache(maxsize=1)
def _native_tables():
    return tuple((move, bytes.maketrans(_IDENTITY, bytes(action))) for move, action in actions().items())


@lru_cache(maxsize=1)
def _near_solved():
    suffixes = {_IDENTITY: ()}
    frontier = [_IDENTITY]
    for _ in range(2):
        following = []
        for state in frontier:
            for move, action in _native_tables():
                child = state.translate(action)
                if child not in suffixes:
                    suffixes[child] = inverse_word((move,)) + suffixes[state]
                    following.append(child)
        frontier = following
    return suffixes


def _solve_close(state, cancel):
    suffixes = _near_solved()
    initial = bytes(state)
    frontier = {initial: ()}
    visited = {initial}
    best = suffixes.get(initial)
    for depth in range(1, 4):
        if best is not None and len(best) <= depth:
            break
        following = {}
        for position, word in frontier.items():
            if cancel and cancel():
                raise InterruptedError()
            for move, action in _native_tables():
                child = position.translate(action)
                if child in visited:
                    continue
                visited.add(child)
                prefix = word + (move,)
                if depth < 3:
                    following[child] = prefix
                tail = suffixes.get(child)
                if tail is not None and (best is None or depth + len(tail) < len(best)):
                    best = prefix + tail
        frontier = following
    return best


def solve_short(cube, cancel):
    state = inverse(cube.slots) + ((25, 24) if cube.middle else (24, 25))
    close = _solve_close(state, cancel)
    if close is not None:
        return tuple(cube.move(axis, amount) for axis, amount in close)
    chains = _chains()
    if not chains:
        return None
    best = _shortest(state, chains)
    if best is None:
        return None
    if len(best) > 2:
        first_turns = [(best, (), state)]
        for move, action in actions().items():
            if cancel and cancel():
                raise InterruptedError()
            child = tuple(action[p] for p in state)
            tail = _shortest(child, chains)
            if tail is not None:
                word = compact((move,) + tail)
                first_turns.append((word, (move,), child))
        first_turns.sort(key=lambda option: len(option[0]))
        best = first_turns[0][0]
        if len(best) > 2:
            for _, prefix, state in first_turns[:5]:
                for move, action in actions().items():
                    if cancel and cancel():
                        raise InterruptedError()
                    if prefix and prefix[-1][0] == move[0]:
                        continue
                    child = tuple(action[p] for p in state)
                    tail = _shortest(child, chains)
                    if tail is not None:
                        best = min(best, compact(prefix + (move,) + tail), key=len)
    return tuple(cube.move(axis, amount) for axis, amount in best)
