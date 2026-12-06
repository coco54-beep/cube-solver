"""Short colour routes for the fixed-corner coin puzzles."""
from functools import lru_cache
from itertools import combinations, product

import numpy as np

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import inverse_word, piece_orbits, simplify
from solver.polyhedral_optimize import _atoms, _verify
from solver.polyhedral_reduction import ordered_cap_turns, projected_orbit_word


@lru_cache(maxsize=2)
def _disc_routes(kind):
    cube = PolyhedralPuzzle(kind, 3)
    geometry = cube.geometry
    order = geometry.spec.turn_order
    moving = next(orbit for orbit in piece_orbits(kind, 3) if len(orbit) > 1)
    leaves = np.asarray([geometry.pieces[piece][0] for piece in moving])
    fixed = np.asarray(sorted(set(range(len(cube.colors))) - set(leaves)))
    local = np.full(len(cube.colors), -1, dtype=np.intp)
    local[leaves] = np.arange(len(leaves))
    moves = tuple(_atoms(cube))
    maps = {move: np.asarray(geometry.permutation(move), dtype=np.uint8) for move in moves}
    faces = tuple(move for move in moves if np.array_equal(maps[move][fixed], fixed))
    corners = tuple(move for move in moves if move not in faces)
    identity = np.arange(len(cube.colors), dtype=np.uint8)
    choices = {}

    def record(word):
        action = identity
        for move in word:
            action = maps[move][action]
        if not np.array_equal(action[fixed], fixed) or np.array_equal(action[leaves], leaves):
            return
        pull = np.argsort(local[action[leaves]]).astype(np.uint8).tobytes()
        if pull not in choices or len(word) < len(choices[pull]):
            choices[pull] = word

    for face in faces:
        record((face,))
        for turn in corners:
            record((turn, face, turn.inverse(order)))
    for a, b in combinations(moves, 2):
        word = (a, b, a.inverse(order), b.inverse(order))
        record(word)
        record(inverse_word(word, order))
    for a, b in product(corners, repeat=2):
        if a.axis == b.axis:
            continue
        back = b.inverse(order), a.inverse(order)
        for face in faces:
            record((a, b, face) + back)

    words = tuple(choices.values())
    pulls = np.frombuffer(b''.join(choices), dtype=np.uint8).reshape(-1, len(leaves))
    costs = np.asarray(list(map(len, words)), dtype=np.int32)
    native = np.asarray([geometry.inverse_permutation(move) for move in moves], dtype=np.uint8)
    return leaves, words, pulls, costs, tuple((move,) for move in moves), native


def short_coin_word(cube, cancel=None):
    goal = np.asarray([sticker.face for sticker in cube.geometry.stickers], dtype=np.uint8)
    start = np.asarray(cube.colors, dtype=np.uint8)
    kind = cube.puzzle_kind
    order = cube.geometry.spec.turn_order
    leaves, words, pulls, costs, native, actions = _disc_routes(kind)
    best = None
    if kind == 'coin_tetrahedron':
        best = projected_orbit_word(start, goal, native, actions, np.ones(len(native), dtype=np.int32),
                                   cancel, turn_order=order, width=60, depth=16)
        if best is not None and len(best) <= 12 and _verify(cube, best):
            return best
    for state, prefix in ordered_cap_turns(cube, start, goal, cancel):
        finish = projected_orbit_word(state[leaves], goal[leaves], words, pulls, costs, cancel,
                                      turn_order=order, width=26, depth=11)
        if finish is not None:
            word = simplify(prefix + finish, order)
            if best is None or len(word) < len(best):
                best = word
    return best if best is not None and _verify(cube, best) else None
