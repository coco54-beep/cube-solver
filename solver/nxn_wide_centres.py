"""Sparse centre commutators using up to four adjacent inner layers."""

from functools import lru_cache
from itertools import combinations, product

import numpy as np

from cube.coordinates import coord_values, get_d_maxc
from cube.ghost import band_token, inverse_move
from cube.notation import suffix_for_count
from solver import nxn_orbits as orbit
from solver.nxn_center_batches import _centre_colours, _checked_preparation, prepare_centres


@lru_cache(maxsize=1)
def _wide_actions(n):
    positions = tuple(sorted(p for group in orbit.orbits(n, 1) if len(group) == 24 for p in group))
    indexes = {p: i for i, p in enumerate(positions)}
    maximum = get_d_maxc(n)[1]
    inner = tuple(coord_values(n)[1:-1])
    bands = [(layer,) for layer in inner]
    for width in (2, 3, 4):
        bands.extend(inner[i:i + width] for i in range(len(inner) - width + 1)
                     if 0 not in inner[i:i + width])

    actions, tokens, inverse_tokens = [], [], []
    for axis, face in enumerate('RUF'):
        groups = []
        for layers in bands:
            turns = []
            for count in (1, 2, 3):
                token = ('MES'[axis] + suffix_for_count(count) if layers == (0,) else
                         band_token(axis, layers, (-90, 180, 90)[count - 1]))
                push = np.asarray([indexes[orbit.move_point(p, (face, p[axis], count))]
                                   if p[axis] in layers else i for i, p in enumerate(positions)],
                                  dtype=np.uint16)
                turns.append((len(tokens), np.argsort(push).astype(np.uint16), push))
                tokens.append(token)
                inverse_tokens.append(inverse_move(token))
            groups.append((layers, turns))
        actions.append(groups)

    distinct = {}
    for axis_a, axis_b in combinations(range(3), 2):
        other_axis = 3 - axis_a - axis_b
        for (layers_a, turns_a), (layers_b, turns_b) in product(actions[axis_a], actions[axis_b]):
            both = []
            for x, y, z in product(layers_a, layers_b, (-maximum, maximum)):
                point = [0, 0, 0]
                point[axis_a], point[axis_b], point[other_axis] = x, y, z
                index = indexes.get(tuple(point))
                if index is not None:
                    both.append(index)
            if not both:
                continue
            for (move_a, a, inverse_a), (move_b, b, inverse_b) in product(turns_a, turns_b):
                # A and B commute outside their intersecting support and its
                # one-turn preimages. Compare AB and BA on those points.
                affected = np.unique(np.concatenate((both, inverse_a[both], inverse_b[both])))
                left, right = b[a[affected]], a[b[affected]]
                changed = left != right
                destinations, sources = left[changed], right[changed]
                width = max(len(layers_a), len(layers_b))
                for dest, src, first, second in ((destinations, sources, move_a, move_b),
                                                 (sources, destinations, move_b, move_a)):
                    order = np.argsort(dest)
                    dest, src = dest[order], src[order]
                    key = dest.tobytes(), src.tobytes()
                    if key not in distinct or width < distinct[key][3]:
                        distinct[key] = first, second, len(src), width
    # Keep the sparse permutations in contiguous arrays. Retaining two NumPy
    # objects and a move tuple per action is costly on large cubes.
    all_destinations = np.frombuffer(b''.join(dest for dest, _ in distinct), dtype=np.uint16)
    all_sources = np.frombuffer(b''.join(src for _, src in distinct), dtype=np.uint16)
    catalogue = np.asarray(list(distinct.values()), dtype=np.uint16)
    del distinct
    first, second, lengths, widths = catalogue.T
    action_offsets = np.concatenate(([0], np.cumsum(lengths, dtype=np.int32)))
    rows = np.repeat(np.arange(len(catalogue), dtype=np.int32), lengths)
    sorted_sources = np.argsort(all_sources, kind='stable')
    offsets = np.cumsum(np.bincount(all_sources, minlength=len(positions)))[:-1]
    links = tuple(zip(np.split(rows[sorted_sources], offsets),
                      np.split(all_destinations[sorted_sources], offsets)))
    cuts = (action_offsets, all_destinations, all_sources)
    words = (first, second, tokens, inverse_tokens)
    return positions, cuts, words, widths, links


def _prepare(cube, cancel, *, width, backwards, piece_classes=None):
    from solver.solver_n import _compress

    positions, cuts, words, widths, links = _wide_actions(cube.n)
    action_offsets, destinations, sources = cuts
    first, second, tokens, inverse_tokens = words
    if piece_classes is not None:
        palette = piece_classes
        goal = np.asarray([palette[p] for p in positions], dtype=np.uint16)
        entered = np.asarray([palette[cube.cubies[p].home] for p in positions], dtype=np.uint16)
    else:
        palette, goal, entered = _centre_colours(cube, positions)
    state = goal.copy() if backwards else entered.copy()
    target = entered if backwards else goal
    target_links = [(rows, target[destinations]) for rows, destinations in links]
    scores = np.where(widths <= width, 0, -30000).astype(np.int16)

    def update(index, previous, current):
        rows, expected = target_links[index]
        score = (expected == current).astype(np.int16) - (current == target[index])
        if previous >= 0:
            score -= (expected == previous).astype(np.int16) - (previous == target[index])
        # Each affected action appears once for this centre. Update only its
        # contributions as a source and as a destination.
        scores[rows] += score

    for index, value in enumerate(state):
        update(index, -1, int(value))
    moves = []
    labels = np.arange(len(positions)) if backwards else None
    minimum_gain = 1 if piece_classes is not None else 2
    while True:
        cancel()
        winner = int(np.argmax(scores))
        if scores[winner] < minimum_gain:
            break
        span = slice(action_offsets[winner], action_offsets[winner + 1])
        dest, source = destinations[span], sources[span]
        previous = state[dest]
        state[dest] = state[source]
        if labels is not None:
            labels[dest] = labels[source]
        for index, old, new in zip(dest, previous, state[dest]):
            if old != new:
                update(index, int(old), int(new))
        a, b = first[winner], second[winner]
        moves.extend((tokens[a], tokens[b], inverse_tokens[a], inverse_tokens[b]))
    if labels is not None:
        state = entered[np.argsort(labels)]
        moves = [inverse_move(move) for move in reversed(moves)]
    moves = _compress(moves, cube.n, inner_turns=True)
    return _checked_preparation(cube, moves, positions, palette, state, cancel,
                                use_home_labels=piece_classes is not None)


def shape_centre_preparations(cube, classes, cancel):
    """Try centre preparations by both piece identity and matching shape."""
    positions, _, _, _, _ = _wide_actions(cube.n)
    piece_ids = {p: i for i, p in enumerate(positions)}
    for target in (piece_ids, classes):
        for backwards in (False, True):
            cancel()
            moves, prepared = _prepare(cube, cancel, width=4, backwards=backwards, piece_classes=target)
            if moves:
                yield moves, prepared


def wide_centre_preparations(cube, cancel):
    """Keep one forward/backward candidate for each of the wider band sizes."""
    from solver.solver_n import _compress

    cancel()
    positions, _, _, _, _ = _wide_actions(cube.n)
    for width in (3, 4):
        options = []
        for backwards in (False, True):
            moves, prepared = _prepare(cube, cancel, width=width, backwards=backwards)
            if not moves:
                continue
            tail, prepared = prepare_centres(prepared, cancel, expanded=True)
            word = _compress(moves + tail, cube.n, inner_turns=True)
            _, goal, colours = _centre_colours(prepared, positions)
            estimate = len(word) + 3 * np.count_nonzero(colours != goal)
            options.append((estimate, word, prepared))
        if options:
            _, word, prepared = min(options, key=lambda option: option[0])
            yield word, prepared
