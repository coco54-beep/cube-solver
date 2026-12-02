"""Search lightly scrambled fifth-order football states before orbit reduction."""

from time import monotonic

import numpy as np

from cube.polyhedral import solved_colors
from solver.polyhedral_optimize import _atoms


_prepared = None


def _prepare(cube, goal, available):
    global _prepared
    geometry = cube.geometry
    if _prepared is not None and _prepared[0] is geometry:
        return _prepared[1]

    moves = tuple(_atoms(cube))
    actions = np.asarray([geometry.inverse_permutation(move) for move in moves], dtype=np.uint16)
    identity = np.arange(len(goal), dtype=np.uint16)
    changed = [np.flatnonzero(action != identity) for action in actions]
    width = max(map(len, changed))
    destination = np.zeros((len(moves), width), dtype=np.uint16)
    source = np.zeros_like(destination)
    for i, points in enumerate(changed):
        destination[i, :len(points)] = points
        source[i, :len(points)] = actions[i, points]

    # Only fingerprints and move numbers are retained. Every meeting point
    # is checked on the full colour state before its turns can be returned.
    table = {hash(goal): ()}
    solved = np.frombuffer(goal, dtype=np.uint8)
    first = solved[actions]
    for i, state in enumerate(first):
        table.setdefault(hash(state.tobytes()), (i,))
    for i, state in enumerate(first):
        if not available():
            return None
        for j, reached in enumerate(state[actions]):
            table.setdefault(hash(reached.tobytes()), (i, j))

    order = geometry.spec.turn_order
    inverse = tuple(move.inverse(order) for move in moves)
    data = moves, inverse, actions, source, destination, table
    _prepared = geometry, data
    return data


def solve_close(cube, cancel=None, seconds=1.2, width=160):
    """Find a short word on sparse colour states, or let reduction continue."""
    deadline = monotonic() + seconds

    def available():
        if cancel and cancel():
            raise InterruptedError()
        return monotonic() < deadline

    goal = bytes(solved_colors(cube))
    try:
        start = bytes(cube.colors)
    except (TypeError, ValueError):
        return None
    if start == goal:
        return ()
    target = np.frombuffer(goal, dtype=np.uint8)
    initial = np.frombuffer(start, dtype=np.uint8)
    wrong = int(np.count_nonzero(initial != target))
    if wrong > len(goal) * .56 or not available():
        return None
    data = _prepare(cube, goal, available)
    if data is None:
        return None
    moves, inverse, actions, source, destination, table = data
    wanted = target[destination]
    seen = {start}
    frontier = [(start, (), wrong)]

    def finish(state, prefix):
        suffix = table.get(hash(state))
        if suffix is None:
            return None
        check = target
        for index in suffix:
            check = check[actions[index]]
        if check.tobytes() != state:
            return None
        return prefix + tuple(inverse[index] for index in reversed(suffix))

    short = finish(start, ())
    if short is not None:
        return short
    for _ in range(14):
        scores = np.empty((len(frontier), len(moves)), dtype=np.int16)
        for i, (state, _, errors) in enumerate(frontier):
            if not available():
                return None
            coloured = np.frombuffer(state, dtype=np.uint8)
            delta = ((coloured[source] != wanted).astype(np.int8) - (coloured[destination] != wanted))
            scores[i] = errors + delta.sum(axis=1)
        following = []
        for flat in np.argsort(scores.ravel(), kind='stable'):
            i, j = divmod(int(flat), len(moves))
            state, prefix, _ = frontier[i]
            child = np.frombuffer(state, dtype=np.uint8)[actions[j]].tobytes()
            if child in seen:
                continue
            word = prefix + (moves[j],)
            short = finish(child, word)
            if short is not None:
                return short
            following.append((child, word, int(scores[i, j])))
            seen.add(child)
            if len(following) == width:
                break
        if not following:
            return None
        frontier = following
    return None
