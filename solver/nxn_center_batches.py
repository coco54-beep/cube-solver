"""Shared-setup commutators for the movable centres of ordinary high orders."""
from functools import lru_cache
from itertools import permutations, product

import numpy as np

from cube.coordinates import FACE_AXIS_SIGN, FACE_NORMALS, coord_values, get_d_maxc
from solver import nxn_orbits as orbit


def _commutator(face, coordinates_a, coordinates_b, upper, upper_coordinate,
                count_a, count_b, reverse):
    a = [(face, coordinate, count_a) for coordinate in coordinates_a]
    b = ([(upper, upper_coordinate, 1)] +
         [(face, coordinate, count_b) for coordinate in coordinates_b] +
         [(upper, upper_coordinate, 3)])
    word = a + b + orbit.inverse(a) + orbit.inverse(b)
    return orbit.inverse(word) if reverse else word


@lru_cache(maxsize=2)
def _patterns(n):
    solved = orbit._solved(n)
    maximum = get_d_maxc(n)[1]
    values = tuple(v for v in coord_values(n)[1:-1] if v)
    positions = tuple(p for p, piece in solved.cubies.items() if len(piece.stickers) == 1)
    indexes = {p: i for i, p in enumerate(positions)}
    faces = {normal: face for face, normal in FACE_NORMALS.items()}
    matrices, poses = [], []
    for count_a, count_b in product((1, 3), repeat=2):
        cycles = {}
        for i, a in enumerate(values):
            for j, b in enumerate(values):
                if abs(a) == abs(b):
                    continue
                word = _commutator('R', (a,), (b,), 'U', maximum, count_a, count_b, False)
                affected = {}
                # A commutator fixes the rest of the surface. Inspect the two
                # centre orbits at these absolute offsets to locate its cycle.
                for point in permutations((maximum, abs(a), abs(b))):
                    for signs in product((-1, 1), repeat=3):
                        p = tuple(v * sign for v, sign in zip(point, signs))
                        target = p
                        for atom in word:
                            target = orbit.move_point(target, atom)
                        if p != target:
                            affected[p] = target
                if len(affected) != 3:
                    raise ValueError('Batch template did not produce a centre cycle')
                first = min(affected)
                second = affected[first]
                third = affected[second]
                if affected[third] != first:
                    raise ValueError('Batch template did not close its centre cycle')
                cycles[i, j] = first, second, third

        for rotate in orbit.rotations():
            face = faces[rotate(FACE_NORMALS['R'])]
            upper = faces[rotate(FACE_NORMALS['U'])]
            _, sign = FACE_AXIS_SIGN[face]
            upper_coordinate = FACE_AXIS_SIGN[upper][1] * maximum
            matrix = np.zeros((len(values), len(values), 3), dtype=np.intp)
            for (i, j), cycle in cycles.items():
                matrix[i, j] = [indexes[rotate(p)] for p in cycle]
            matrices.extend((matrix, matrix[:, :, (0, 2, 1)]))
            poses.extend(((face, sign, upper, upper_coordinate, count_a, count_b, False),
                          (face, sign, upper, upper_coordinate, count_a, count_b, True)))
    matrices = np.asarray(matrices)
    matrices.setflags(write=False)
    return values, positions, tuple(poses), matrices


def _runs(layers, values, spacing):
    coordinates = sorted(values[i] for i in layers)
    return 1 + sum(b - a != spacing for a, b in zip(coordinates, coordinates[1:]))


def _grow(matrix, left, right, values, spacing):
    """Add a layer while it improves corrected colours per turn."""
    left, right = [left], list(right)

    def rank(gain, a, b):
        cost = 4 + 2 * (_runs(a, values, spacing) + _runs(b, values, spacing))
        return gain / cost, gain

    gain = int(matrix[left][:, right].sum())
    best = rank(gain, left, right)
    while True:
        used = {abs(values[i]) for i in left + right}
        add_left = matrix[:, right].sum(axis=1)
        add_right = matrix[left, :].sum(axis=0)
        choice = None
        for i, value in enumerate(values):
            if abs(value) in used:
                continue
            for side, amount in ((0, add_left[i]), (1, add_right[i])):
                if amount <= 0:
                    continue
                a, b = (left + [i], right) if side == 0 else (left, right + [i])
                candidate = rank(gain + int(amount), a, b)
                if candidate > best:
                    best = candidate
                    choice = a, b
        if choice is None:
            return best, left, right
        left, right = choice
        gain = best[1]


def prepare_centres(cube, cancel):
    """Return a verified centre-only prefix and the working state it produces."""
    from solver.solver_n import _compress

    n = cube.n
    cancel()
    values, positions, poses, patterns = _patterns(n)
    solved = orbit._solved(n)
    palette = {color: i for i, color in enumerate(dict.fromkeys(
        next(iter(solved.cubies[p].stickers.values())) for p in positions))}
    goal = np.asarray([palette[next(iter(solved.cubies[p].stickers.values()))] for p in positions])
    state = np.asarray([palette[next(iter(cube.cubies[p].stickers.values()))] for p in positions])
    spacing = get_d_maxc(n)[0]
    a, b, c = np.moveaxis(patterns, -1, 0)
    goal_a, goal_b, goal_c = goal[a], goal[b], goal[c]
    negative = np.arange(len(values) // 2)
    positive = len(values) - 1 - negative
    word = []
    for _ in range(len(positions) // 6):
        cancel()
        current_a, current_b, current_c = state[a], state[b], state[c]
        gain = ((current_c == goal_a).astype(np.int8) + (current_a == goal_b) + (current_b == goal_c)
                - (current_a == goal_a).astype(np.int8) - (current_b == goal_b) - (current_c == goal_c))
        low, high = gain[:, :, negative], gain[:, :, positive]
        right_options = np.where(low >= high, negative, positive)
        benefits = np.maximum(np.maximum(low, high), 0)
        counts = np.count_nonzero(benefits, axis=2)
        ratio = benefits.sum(axis=2) / (6 + 2 * counts)
        best = (0., 0)
        chosen = None
        for flat in np.argsort(-ratio.ravel(), kind='stable')[:12]:
            pose, left = divmod(int(flat), len(values))
            if counts[pose, left] == 0:
                break
            right = right_options[pose, left, benefits[pose, left] > 0]
            rank, left, right = _grow(gain[pose], left, right, values, spacing)
            if len(left) * len(right) >= 2 and rank > best:
                chosen = pose, left, right
                best = rank
        if chosen is None:
            break
        pose, left, right = chosen
        x, y, z = patterns[pose][np.ix_(left, right)].reshape(-1, 3).T
        state[x], state[y], state[z] = state[z], state[x], state[y]
        face, sign, upper, upper_coordinate, count_a, count_b, reverse = poses[pose]
        word.extend(_commutator(face, (sign * values[i] for i in left),
                                (sign * values[i] for i in right), upper, upper_coordinate,
                                count_a, count_b, reverse))

    moves = _compress(orbit.expand(word, n, inner_turns=True), n, inner_turns=True)
    if not moves:
        return [], cube
    work = cube.clone()
    for move in moves:
        cancel()
        work.apply_move(move)
    if any(palette[next(iter(work.cubies[p].stickers.values()))] != color
           for p, color in zip(positions, state)):
        return [], cube
    if any(work.cubies[p] != piece for p, piece in cube.cubies.items()
           if len(piece.stickers) != 1):
        return [], cube
    return moves, work
