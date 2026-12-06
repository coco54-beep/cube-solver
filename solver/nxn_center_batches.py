"""Shared-setup commutators for the movable centres of ordinary high orders."""
from functools import lru_cache
from itertools import combinations, permutations, product

import numpy as np

from cube.coordinates import FACE_AXIS_SIGN, FACE_NORMALS, coord_values, get_d_maxc
from cube.ghost import band_token, inverse_move
from cube.notation import suffix_for_count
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
def _patterns(n, expanded=False):
    if not expanded:
        # Both routes use the same geometry. Subset the expanded table for
        # the original route, preserving its order and allowed cycles.
        values, positions, poses, patterns = _patterns(n, True)
        kept = [i for i, value in enumerate(values) if value]
        values = tuple(values[i] for i in kept)
        patterns = patterns[:, kept][:, :, kept].copy()
        offsets = np.abs(values)
        patterns[:, offsets[:, None] == offsets, :] = 0
        patterns.setflags(write=False)
        return values, positions, poses, patterns

    solved = orbit._solved(n)
    maximum = get_d_maxc(n)[1]
    values = tuple(coord_values(n)[1:-1])
    positions = tuple(p for p, piece in solved.cubies.items() if len(piece.stickers) == 1)
    indexes = {p: i for i, p in enumerate(positions)}
    faces = {normal: face for face, normal in FACE_NORMALS.items()}
    matrices, poses = [], []
    for count_a, count_b in product((1, 3), repeat=2):
        cycles = {}
        for i, a in enumerate(values):
            for j, b in enumerate(values):
                # The opposite slice also gives a centre-only cycle at the
                # same absolute offset. Using the very same slice does not.
                if a == b:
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
    return 1 + sum(b - a != spacing or a == 0 or b == 0
                   for a, b in zip(coordinates, coordinates[1:]))


def _grow(matrix, left, right, values, spacing, *, join_runs=False):
    """Add a layer while it improves corrected colours per turn."""
    left, right = list(left), list(right)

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
                if amount < 0 or (amount == 0 and not join_runs):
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


def _seeds(gain, negative, positive):
    low, high = gain[:, :, negative], gain[:, :, positive]
    right_options = np.where(low >= high, negative, positive)
    benefits = np.maximum(np.maximum(low, high), 0)
    counts = np.count_nonzero(benefits, axis=2)
    ratio = benefits.sum(axis=2) / (6 + 2 * counts)
    for flat in np.argsort(-ratio.ravel(), kind='stable')[:12]:
        pose, left = divmod(int(flat), gain.shape[1])
        if not counts[pose, left]:
            break
        yield pose, left, right_options[pose, left, benefits[pose, left] > 0]


def _centre_colours(cube, positions):
    solved = orbit._solved(cube.n)
    expected = [next(iter(solved.cubies[pos].stickers.values())) for pos in positions]
    palette = {colour: i for i, colour in enumerate(dict.fromkeys(expected))}
    goal = np.asarray([palette[colour] for colour in expected], dtype=np.uint8)
    entered = np.asarray([palette[next(iter(cube.cubies[pos].stickers.values()))]
                         for pos in positions], dtype=np.uint8)
    return palette, goal, entered


def _checked_preparation(cube, moves, positions, palette, state, cancel, *, use_home_labels=False):
    if not moves:
        return [], cube
    work = cube.clone()
    for move in moves:
        cancel()
        work.apply_move(move)
    actual = (work.cubies[p].home if use_home_labels else next(iter(work.cubies[p].stickers.values()))
              for p in positions)
    if any(palette[piece] != expected for piece, expected in zip(actual, state)):
        return [], cube
    if any(work.cubies[p] != piece for p, piece in cube.cubies.items()
           if len(piece.stickers) != 1 or sum(value != 0 for value in p) == 1):
        return [], cube
    return moves, work


@lru_cache(maxsize=2)
def _perpendicular_actions(n):
    """Compile sparse centre permutations for pairs of perpendicular inner bands."""
    positions = tuple(sorted(pos for group in orbit.orbits(n, 1) if len(group) == 24 for pos in group))
    indexes = {pos: i for i, pos in enumerate(positions)}
    inner = coord_values(n)[1:-1]
    bands = [(layer,) for layer in inner]
    bands.extend((first, second) for first, second in zip(inner, inner[1:]) if first and second)
    actions = []
    for axis, face in enumerate('RUF'):
        turns = []
        for layers, count in product(bands, (1, 2, 3)):
            token = ('MES'[axis] + suffix_for_count(count) if layers == (0,) else
                     band_token(axis, layers, (-90, 180, 90)[count - 1]))
            push = np.asarray([indexes[orbit.move_point(pos, (face, pos[axis], count))]
                               if pos[axis] in layers else i for i, pos in enumerate(positions)])
            turns.append((token, np.argsort(push), push))
        actions.append(turns)

    identity = np.arange(len(positions))
    distinct = {}
    for first, second in combinations(actions, 2):
        for a, b in product(first, second):
            for (turn_a, pull_a, push_a), (turn_b, pull_b, push_b) in ((a, b), (b, a)):
                permutation = pull_a[pull_b[push_a[push_b]]]
                changed = np.flatnonzero(permutation != identity).astype(np.uint16)
                if not changed.size:
                    continue
                sources = permutation[changed].astype(np.uint16)
                key = changed.tobytes(), sources.tobytes()
                if key not in distinct:
                    word = (turn_a, turn_b, inverse_move(turn_a), inverse_move(turn_b))
                    distinct[key] = changed, sources, word

    width = max(len(changed) for changed, _, _ in distinct.values())
    destinations = np.zeros((len(distinct), width), dtype=np.uint16)
    sources = np.zeros_like(destinations)
    words = []
    for row, (affected, pulled, word) in enumerate(distinct.values()):
        destinations[row, :len(affected)] = affected
        sources[row, :len(affected)] = pulled
        words.append(word)
    return positions, destinations, sources, tuple(words)


def prepare_perpendicular_centres(cube, cancel, *, backwards=False):
    """Use four-turn commutators to set up several centre orbits together."""
    from solver.solver_n import _compress

    cancel()
    positions, destinations, sources, words = _perpendicular_actions(cube.n)
    palette, goal, entered = _centre_colours(cube, positions)
    state = goal.copy() if backwards else entered.copy()
    target = (entered if backwards else goal)[destinations]
    pullback = np.arange(len(positions)) if backwards else None
    moves = []
    for _ in range(len(positions) // 2):
        cancel()
        gain = (np.count_nonzero(state[sources] == target, axis=1)
                - np.count_nonzero(state[destinations] == target, axis=1))
        best = int(np.argmax(gain))
        if gain[best] < 2:
            break
        affected = destinations[best] != sources[best]
        destination, source = destinations[best, affected], sources[best, affected]
        state[destination] = state[source]
        if pullback is not None:
            pullback[destination] = pullback[source]
        moves.extend(words[best])
    if pullback is not None:
        moves = [inverse_move(move) for move in reversed(moves)]
        state = entered[np.argsort(pullback)]
    return _checked_preparation(cube, _compress(moves, cube.n, inner_turns=True),
                                positions, palette, state, cancel)


def prepare_centres(cube, cancel, *, expanded=False, adjacent_pairs=False, backwards=False):
    """Return a verified centre-only prefix and the working state it produces."""
    from solver.solver_n import _compress

    n = cube.n
    cancel()
    values, positions, poses, patterns = _patterns(n, expanded)
    palette, goal, entered = _centre_colours(cube, positions)
    state = entered.copy()
    pull = None
    if backwards:
        # Find a centre permutation that takes solved colours closer to the
        # entry. Its inverse takes the entry equally close to the solved colours.
        state, goal = goal, entered
        pull = np.arange(len(positions))
    spacing = get_d_maxc(n)[0]
    a, b, c = np.moveaxis(patterns, -1, 0)
    goal_a, goal_b, goal_c = goal[a], goal[b], goal[c]
    negative = np.arange((len(values) + 1) // 2)
    positive = len(values) - 1 - negative
    pairs = [(i, i + 1) for i, (v, w) in enumerate(zip(values, values[1:]))
             if adjacent_pairs and v and w and w - v == spacing and abs(v) != abs(w)]
    if pairs:
        pair_indices = np.asarray(pairs)
        offsets = np.abs(values)
        available = ~np.any(offsets[pair_indices, None] == offsets, axis=1)
    word = []
    for _ in range(len(positions) // 6):
        cancel()
        current_a, current_b, current_c = state[a], state[b], state[c]
        gain = ((current_c == goal_a).astype(np.int8) + (current_a == goal_b) + (current_b == goal_c)
                - (current_a == goal_a).astype(np.int8) - (current_b == goal_b) - (current_c == goal_c))
        best = (0., 0)
        chosen = None
        for pose, left, right in _seeds(gain, negative, positive):
            # One seed slice can share its absolute offset with its opposite
            # on the right. Growth uses fresh offsets so the cycles stay disjoint.
            rank, left, right = _grow(gain[pose], (left,), right, values, spacing,
                                      join_runs=adjacent_pairs)
            if len(left) * len(right) >= 2 and rank > best:
                chosen = pose, left, right
                best = rank
        if pairs:
            # An adjacent pair uses one turn. Exclude columns sharing either
            # offset so every affected centre three-cycle remains disjoint.
            combined = np.where(available, gain[:, pair_indices, :].sum(axis=2), 0)
            for pose, pair, right in _seeds(combined, negative, positive):
                rank, left, right = _grow(gain[pose], pairs[pair], right, values, spacing,
                                          join_runs=True)
                if rank > best:
                    chosen = pose, left, right
                    best = rank
        if chosen is None:
            break
        pose, left, right = chosen
        x, y, z = patterns[pose][np.ix_(left, right)].reshape(-1, 3).T
        state[x], state[y], state[z] = state[z], state[x], state[y]
        if pull is not None:
            pull[x], pull[y], pull[z] = pull[z], pull[x], pull[y]
        face, sign, upper, upper_coordinate, count_a, count_b, reverse = poses[pose]
        word.extend(_commutator(face, (sign * values[i] for i in left),
                                (sign * values[i] for i in right), upper, upper_coordinate,
                                count_a, count_b, reverse))

    if pull is not None:
        word = orbit.inverse(word)
        state = entered[np.argsort(pull)]
    tokens = orbit.expand(word, n, inner_turns=True, physical_middle=expanded)
    moves = _compress(tokens, n, inner_turns=True)
    return _checked_preparation(cube, moves, positions, palette, state, cancel)
