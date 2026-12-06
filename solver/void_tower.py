"""Shortest face-turn routes for the centreless tetrahedral tower."""
from functools import lru_cache

import numpy as np

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral_optimize import _atoms
from solver.polyhedral_shallow import _children, _finish_table


_SHELL_DEPTH = 5
# The complete 3,732,480-state graph reaches layer 12 (21 states).
_DIAMETER = 12


@lru_cache(maxsize=1)
def _shell():
    cube = PolyhedralPuzzle('void_tower', 3)
    goal = bytes(cube.colors)
    atoms = tuple(_atoms(cube))
    actions = np.asarray([cube.geometry.inverse_permutation(move) for move in atoms], dtype=np.intp)
    inverse = tuple(move.inverse(cube.geometry.spec.turn_order) for move in atoms)
    return atoms, actions, _finish_table(goal, None, inverse, actions, _SHELL_DEPTH, lambda: True)


def solve_void_tower(cube, cancel=None, progress=None):
    from solver.polyhedral import identify

    def guard():
        if cancel and cancel():
            raise InterruptedError()

    guard()
    if cube.is_solved():
        return ()
    identify(cube)
    atoms, actions, finishes = _shell()
    start = bytes(cube.colors)
    direct = finishes.get(start)
    if direct is not None:
        return direct
    frontier = {start: ()}
    seen = {start}
    # Every length is tried in order against a complete five-turn shell.
    # The first matching layer certifies a shortest solution.
    for depth in range(1, _DIAMETER - _SHELL_DEPTH + 1):
        if progress:
            progress(depth, _DIAMETER - _SHELL_DEPTH)
        following = {}
        for state, prefix in frontier.items():
            guard()
            for move, row in zip(atoms, _children(state, actions)):
                child = row.tobytes()
                if child in finishes:
                    return prefix + (move,) + finishes[child]
                if child not in seen:
                    seen.add(child)
                    following[child] = prefix + (move,)
        frontier = following
    raise ValueError('The entered puzzle is not a legal state')
