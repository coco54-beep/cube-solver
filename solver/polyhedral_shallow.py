"""Find short routes for entered states before running a long reduction."""

from collections import Counter
from time import perf_counter

import numpy as np

from cube.polyhedral import solved_colors
from solver.polyhedral_optimize import _atoms


def _children(state, actions):
    return np.frombuffer(state, dtype=np.uint8)[actions]


def _finish_table(goal, start, inverse, actions, depth, available):
    """Map complete sticker states to the legal turns from there to solved."""
    table = {goal: ()}
    frontier = [goal]
    for level in range(depth):
        following = []
        for state in frontier:
            if not available():
                return table
            suffix = table[state]
            for move, row in zip(inverse, _children(state, actions)):
                child = row.tobytes()
                if child in table:
                    continue
                table[child] = (move,) + suffix
                if child == start:
                    return table
                if level + 1 < depth:
                    following.append(child)
        frontier = following
    return table


def _search(start, goal, atoms, actions, finishes, exact, available):
    frontier = {start: ()}
    seen = {start}
    target = np.frombuffer(goal, dtype=np.uint8)
    width = 48
    depth = 3 if exact else 8
    for level in range(depth):
        following = {}
        for state, prefix in frontier.items():
            if not available():
                return None
            children = _children(state, actions)
            scores = None if exact else (children != target).sum(axis=1)
            for index, row in enumerate(children):
                child = row.tobytes()
                finish = finishes.get(child)
                if finish is not None:
                    return prefix + (atoms[index],) + finish
                if level + 1 < depth and child not in seen and child not in following:
                    score = 0 if scores is None else int(scores[index])
                    following[child] = (score, prefix, atoms[index])
            if not exact and len(following) > width * 3:
                following = dict(sorted(following.items(), key=lambda item: item[1][0])[:width])
        if not exact:
            following = dict(sorted(following.items(), key=lambda item: item[1][0])[:width])
        frontier = {state: prefix + (move,) for state, (_, prefix, move) in following.items()}
        if not frontier:
            break
        seen.update(frontier)
    return None


def solve_shallow(cube, cancel=None, seconds=.4):
    """Return a replayable short word or let the full solver handle the state."""
    deadline = perf_counter() + max(0., seconds)

    def available():
        if cancel and cancel():
            raise InterruptedError()
        return perf_counter() < deadline

    if not available():
        return None
    goal = bytes(solved_colors(cube))
    try:
        start = bytes(cube.colors)
    except (ValueError, TypeError):
        return None
    if start == goal:
        return ()
    if Counter(start) != Counter(goal):
        return None

    atoms = _atoms(cube)
    size = len(goal)
    # Only the small action sets can afford a complete three-move shell.
    # Larger puzzles use bounded frontiers and store fewer solved neighbours.
    exact = len(atoms) <= 48 and size <= 96
    shell_depth = 1
    if exact:
        shell_depth = 3
    elif (len(atoms) + 1)**2 * (size + 128) <= 4 * 1024**2:
        shell_depth = 2
    geometry = cube.geometry
    order = geometry.spec.turn_order
    rows = []
    for move in atoms:
        if not available():
            return None
        rows.append(geometry.inverse_permutation(move))
    if not rows:
        return None
    actions = np.asarray(rows, dtype=np.uint16 if size <= 65536 else np.uint32)
    inverse = tuple(move.inverse(order) for move in atoms)
    finishes = _finish_table(goal, start, inverse, actions, shell_depth, available)
    if start in finishes:
        return finishes[start]
    return _search(start, goal, atoms, actions, finishes, exact, available)
