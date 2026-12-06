"""Solve the Void Cube across admissible centre frames and native slices."""
from functools import lru_cache
from itertools import groupby
from math import pi
from time import monotonic

from cube.coordinates import pos_from_rc
from cube.polyhedral import CUBE, Move, PolyhedralPuzzle, key, rotate
from solver.polyhedral import _body_frames, _transform, identify, inverse


_FACES = ('U', 'R', 'F', 'D', 'L', 'B')


@lru_cache(maxsize=1)
def _frame_grids(geometry):
    slots = {(tuple(round(v * 1.5) for v in geometry.centres[s.piece]), s.face): i
             for i, s in enumerate(geometry.stickers)}
    panels = tuple(tuple(tuple(None if r == c == 1 else slots[(pos_from_rc(3, name, r, c), face)]
                               for c in range(3)) for r in range(3)) for face, name in enumerate(_FACES))
    face_index = {key(normal): i for i, normal in enumerate(geometry.spec.normals)}
    frames = tuple(tuple(face_index[key(_transform(frame, normal))] for normal in geometry.spec.normals)
                   for frame in _body_frames('void_cube', 3))
    return panels, frames


@lru_cache(maxsize=12)
def _inverse_grip(axis, amount):
    return tuple(CUBE.index(key(rotate(normal, CUBE[axis], -amount * pi / 2))) for normal in CUBE)


def _use_middle_layers(word):
    """Remove a common axial turn from each set of parallel layers."""
    back = tuple(range(6))
    result = []
    for axis, block in groupby(word, key=lambda move: move.axis % 3):
        turns = [0, 0, 0]
        for move in block:
            if move.layer == 1:
                layer = 1
            else:
                layer = 0 if move.axis < 3 else 2
            turns[layer] = (turns[layer] + (move.amount if move.axis < 3 else -move.amount)) % 4
        offset = max((0, 1, 2, 3), key=turns.count)
        for layer, amount in enumerate(turns):
            amount = (amount - offset) % 4
            if amount:
                if layer == 2:
                    result.append(Move(back[axis + 3], 0, -amount % 4))
                else:
                    result.append(Move(back[axis], layer, amount))
        if offset:
            back = tuple(back[face] for face in _inverse_grip(axis, offset))
    return tuple(result)


def _native_word(tokens):
    return tuple(Move(_FACES.index(token[0]), 0, -({'2': 2, "'": 3}.get(token[1:], 1)) % 4)
                 for token in tokens)


@lru_cache(maxsize=1)
def _shallow_table():
    from solver.polyhedral_optimize import _atoms

    cube = PolyhedralPuzzle('void_cube', 3)
    geometry = cube.geometry
    goal = bytes(cube.colors)
    corner = next(piece for piece in geometry.pieces if len(piece) == 3)
    _, frames = _frame_grids(geometry)
    # Proper body rotations give all 24 possible oriented colour triples
    # at this corner. Use that triple to normalize the entire colour frame.
    translations = {tuple(frame[goal[slot]] for slot in corner):
                    bytes.maketrans(bytes(range(6)), bytes(inverse(frame))) for frame in frames}

    def normalized(state):
        return state.translate(translations[tuple(state[slot] for slot in corner)])

    actions = {geometry.inverse_permutation(move): move for move in reversed(_atoms(cube))}
    shell = {goal: ()}
    frontier = [goal]
    for _ in range(3):
        following = []
        for state in frontier:
            for action, move in actions.items():
                child = normalized(bytes(map(state.__getitem__, action)))
                if child not in shell:
                    shell[child] = (move.inverse(4),) + shell[state]
                    following.append(child)
        frontier = following
    return normalized, actions, shell


def _solve_shallow(cube, guard):
    normalized, actions, shell = _shallow_table()
    start = normalized(bytes(cube.colors))
    if start in shell:
        return shell[start]
    frontier = {start: ()}
    for _ in range(2):
        following = {}
        for state, word in frontier.items():
            guard()
            for action, move in actions.items():
                child = normalized(bytes(map(state.__getitem__, action)))
                prefix = word + (move,)
                if child in shell:
                    return prefix + shell[child]
                following.setdefault(child, prefix)
        frontier = following
    return None


def solve_void_cube(cube, cancel=None, progress=None):
    def cancelled():
        return cancel is not None and cancel()

    def guard():
        if cancelled():
            raise InterruptedError()

    guard()
    identify(cube)
    if cube.is_solved():
        return ()
    short = _solve_shallow(cube, guard)
    if short is not None:
        return short
    from solver.solver3 import short_body_words, solve_3x3, verify_3x3

    panels, frames = _frame_grids(cube.geometry)
    compatible = []
    for frame in frames:
        guard()
        grids = {name: [[frame[face] if slot is None else cube.colors[slot] for slot in row]
                        for row in panels[face]] for face, name in enumerate(_FACES)}
        if verify_3x3(grids)[0]:
            compatible.append(grids)
    if not compatible:
        raise ValueError('The entered puzzle is not a legal state')

    result = solve_3x3(compatible[0])
    guard()
    if not result.success:
        raise ValueError(result.message)
    best = _native_word(result.moves)

    def consider(moves):
        nonlocal best
        for candidate in (moves, _use_middle_layers(moves)):
            if len(candidate) >= len(best):
                continue
            replay = cube.entered()
            for move in candidate:
                replay.apply_move(move)
            if replay.is_solved():
                best = candidate

    consider(best)
    deadline = monotonic() + .9
    for stage, grids in enumerate(compatible):
        guard()
        budget = min(.14, deadline - monotonic())
        if budget <= 0 or len(best) <= 7:
            break
        if progress:
            progress(stage, len(compatible))
        for tokens in sorted(short_body_words(grids, budget, cancelled, max_length=len(best) + 1)):
            guard()
            consider(_native_word(tokens))
    replay = cube.entered()
    for move in best:
        replay.apply_move(move)
    if not replay.is_solved():
        raise ValueError('Void Cube solution replay failed')
    return best
