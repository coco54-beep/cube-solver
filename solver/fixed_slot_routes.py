"""Short state-based stabilizer routes for prisms and layered round puzzles."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
import math

import numpy as np

from cube.polyhedral import Move, PolyhedralPuzzle, rotate, solved_colors
from solver.expanded_polyhedra import prepared_chain, solve_expanded, validate_expanded
from solver.polyhedral import apply_word, compose, inverse, inverse_word, simplify
from solver.polyhedral_optimize import _atoms

ROUND_KINDS = {'rubik_cheese','cheese_3','masterball'}


@dataclass(frozen=True)
class Grip:
    colors: tuple
    slots: np.ndarray
    forward: dict
    backward: dict
    rotation: bool


@lru_cache(maxsize=3)
def _grips(kind, n):
    cube = PolyhedralPuzzle(kind, n)
    geometry = cube.geometry
    centres = np.asarray(geometry.centres)
    normals = np.asarray(geometry.spec.normals)
    lookup = {(s.piece, s.face): i for i, s in enumerate(geometry.stickers)}
    round_model = kind in ROUND_KINDS
    sectors = 8 if kind == 'masterball' else 6 if round_model else 5
    pole = (0., 1., 0.)
    atoms = tuple(_atoms(cube))
    actions = {move: np.asarray(geometry.permutation(move)) for move in atoms}
    by_action = {tuple(perm): m for m, perm in actions.items()}
    order = geometry.spec.turn_order
    grips = []
    for direction, flip, step in product((1, -1), (False, True), range(sectors)):
        def orient(point):
            x, y, z = point
            if flip:
                x, y = -x, -y
            return rotate((direction * x, y, z), pole, step * 2 * math.pi / sectors)

        oriented = np.asarray([orient(point) for point in centres])
        distances = np.sum((oriented[:, None] - centres) ** 2, axis=2)
        pieces = np.argmin(distances, axis=1)
        if np.any(distances.min(axis=1) > 1e-12) or len(set(pieces)) != len(pieces):
            continue
        faces = tuple(int(np.argmin(np.sum((normals - orient(normal)) ** 2, axis=1)))
                      for normal in normals)
        slots = np.array([lookup[pieces[s.piece], faces[s.face]] for s in geometry.stickers])
        if round_model:
            back = np.argsort(slots)
            forward = {m: by_action.get(tuple(slots[action[back]])) for m, action in actions.items()}
            backward = {m: by_action.get(tuple(back[action[slots]])) for m, action in actions.items()}
            if None in forward.values() or None in backward.values():
                continue
        else:
            forward = {m: Move(faces[m.axis], m.layer, direction * m.amount % order) for m in atoms}
            if any(not np.array_equal(actions[mapped][slots], slots[actions[m]])
                   for m, mapped in forward.items()):
                continue
            backward = {value: key for key, value in forward.items()}
        grips.append(Grip(faces, slots, forward, backward, direction == 1))
    return tuple(grips)


@dataclass(frozen=True)
class RouteRow:
    pivot: int
    guard: tuple
    actions: np.ndarray
    targets: np.ndarray
    lengths: np.ndarray
    words: tuple


@lru_cache(maxsize=3)
def _route_rows(kind, n):
    cube = PolyhedralPuzzle(kind, n)
    chain = prepared_chain(cube)
    if chain is None:
        return ()
    geometry = cube.geometry
    order = geometry.spec.turn_order
    identity = tuple(range(len(geometry.stickers)))
    base = chain.base
    rows = [{destination: (perm, tuple(word.flatten(order)))
             for destination, (perm, word) in chain.trans[pivot].items()} for pivot in base]
    bank = {geometry.permutation(move): (move,) for move in _atoms(cube)}
    conjugates = [(grip, np.argsort(grip.slots)) for grip in _grips(kind, n) if grip.rotation]
    for row in rows:
        for perm, word in row.values():
            if not word:
                continue
            # These grips preserve the exact native permutations.
            permutation = np.asarray(perm)
            for grip, back in conjugates:
                relabel = tuple(grip.slots[permutation[back]].tolist())
                if relabel not in bank or len(word) < len(bank[relabel]):
                    bank[relabel] = tuple(map(grip.forward.__getitem__, word))
    by_level = defaultdict(list)
    for perm, word in bank.items():
        if perm != identity:
            first = next(level for level, s in enumerate(base) if perm[s] != s)
            by_level[first].append((perm, word))

    tables = {}
    active = []
    for level in range(len(base) - 1, -1, -1):
        pivot = base[level]
        active.extend(by_level[level])
        canonical = rows[level]
        if len(canonical) == 1:
            continue
        active.sort(key=lambda choice: len(choice[1]))
        limits = {slot: len(word) + 3 for slot, (_, word) in canonical.items()}
        by_target = {slot: {perm: word} for slot, (perm, word) in canonical.items()}
        for source, (prefix_action, prefix) in canonical.items():
            for step, suffix in active[:160]:
                target = step[source]
                if target not in limits or len(prefix) + len(suffix) > limits[target] + 2:
                    continue
                word = simplify(prefix + suffix, order)
                if len(word) > limits[target]:
                    continue
                perm = compose(prefix_action, step)
                existing = by_target[target].get(perm)
                if existing is None or len(word) < len(existing):
                    by_target[target][perm] = word
        alternatives = []
        for target, options in by_target.items():
            canonical_perm = canonical[target][0]
            ranked = sorted(options.items(), key=lambda item: (len(item[1]), item[0]))
            chosen = [item for item in ranked if item[0] != canonical_perm][:7]
            alternatives.extend((target, action, inverse_word(word, order))
                                for action, word in [(canonical_perm, options[canonical_perm]), *chosen])
        targets, actions, words = zip(*alternatives)
        tables[level] = RouteRow(pivot, (), np.asarray(actions, dtype=np.uint8),
                                np.asarray(targets, dtype=np.intp),
                                np.asarray(tuple(map(len, words)), dtype=np.int32), words)

    # A one-entry row still constrains the next sticker. Attach fixed checks
    # to the preceding nontrivial row so impossible colour assignments die early.
    result = []
    fixed = []
    for level in range(len(base) - 1, -1, -1):
        if level in tables:
            row = tables[level]
            result.append(RouteRow(row.pivot, tuple(reversed(fixed)), row.actions,
                                   row.targets, row.lengths, row.words))
            fixed = []
        else:
            fixed.append(base[level])
    return tuple(reversed(result)), tuple(reversed(fixed))


def _beam(rows, goal, states, costs, penalties, width, cancel, *, finish_slots=None, finish_weight=0):
    groups = np.arange(len(states), dtype=np.intp)
    history = np.empty((len(states), len(rows)), dtype=np.intp)
    for level, row in enumerate(rows):
        if cancel and cancel():
            raise InterruptedError()
        source, column = np.nonzero(states[:, row.targets] == goal[row.pivot])
        children = states[source[:, None], row.actions[column]]
        if row.guard:
            valid = np.all(children[:, row.guard] == goal[list(row.guard)], axis=1)
            children, source, column = children[valid], source[valid], column[valid]
        if not len(source):
            return ()
        length = costs[source] + row.lengths[column]
        group = groups[source]
        score = length + penalties[group] * np.count_nonzero(children != goal, axis=1)
        ranked = np.lexsort((score, group))
        # Alternative permutations can yield the very same visible state.
        # Keep the cheapest colour-state route before applying the beam limit.
        hashes = children[ranked] @ _hash_weights(len(goal))
        hashes ^= group[ranked].astype(np.uint64) * np.uint64(0x9e3779b97f4a7c15)
        _, first = np.unique(hashes, return_index=True)
        ranked = ranked[np.sort(first)]
        positions = np.arange(len(ranked))
        starts = np.r_[True, np.diff(group[ranked]) != 0]
        within = positions - np.maximum.accumulate(np.where(starts, positions, 0))
        kept = ranked[within < width]
        groups, states, costs = group[kept], children[kept], length[kept]
        history = history[source[kept]]
        history[:, level] = column[kept]
    mismatch = states != goal
    solved = np.flatnonzero(~np.any(mismatch if finish_slots is None else mismatch[:, finish_slots],
                                   axis=1))
    rank = costs[solved] + finish_weight * np.count_nonzero(mismatch[solved], axis=1)
    return [(groups[i], history[i]) for i in solved[np.argsort(rank,kind='stable')[:32]]]


@lru_cache(maxsize=4)
def _hash_weights(size):
    return np.random.default_rng(301).bit_generator.random_raw(size)


def _grip_routes(cube, table, starts, goal, grips, penalties, width, cancel, *, backward=False):
    rows, fixed = table
    order = cube.geometry.spec.turn_order
    states, frames, weights = [], [], []
    for start, prefix in starts:
        for grip in grips:
            relabel = grip.slots if backward else np.asarray(grip.colors)
            entered = np.empty_like(start)
            entered[grip.slots] = relabel[start]
            if fixed and np.any(entered[list(fixed)] != goal[list(fixed)]):
                continue
            for penalty in penalties:
                states.append(entered)
                frames.append((grip.backward, prefix))
                weights.append(penalty)
    if not states:
        return
    initial_costs = np.fromiter((len(prefix) for _, prefix in frames), dtype=np.int32)
    for group, path in _beam(rows, goal, np.asarray(states), initial_costs,
                             np.asarray(weights), width, cancel):
        undo, prefix = frames[group]
        word = tuple(undo[m]
                     for row, choice in zip(rows, path) for m in row.words[choice])
        yield simplify(prefix + (inverse_word(word, order) if backward else word), order)


def _route(cube, cancel, upper):
    kind, n = cube.puzzle_kind, cube.n
    tables = _route_rows(kind, n)
    if not tables:
        return upper
    grips = _grips(kind, n)
    goal = np.asarray(solved_colors(cube), dtype=np.uint8)
    start = np.asarray(cube.colors, dtype=np.uint8)
    front = _grip_routes(cube, tables, [(start, ())], goal, grips, (0, 2, 5, 9), 10, cancel)
    best = min((upper, *front), key=len)

    # A verified colour route gives a reachable exact labelling. Only its
    # exact inverse may be reversed into another route for the entered state.
    labelled = np.asarray(inverse(apply_word(cube.geometry, best)), dtype=np.uint8)
    identity = np.arange(len(goal), dtype=np.uint8)
    back = _grip_routes(cube, tables, [(labelled, ())], identity, grips,
                        (0, 2, 5), 6, cancel, backward=True)
    best = min((best, *back), key=len)

    if n >= 4:
        # Resift from a few early cuts through the shortest verified route.
        # Changing grip here can avoid the expensive relations near its end.
        state = start
        cuts = []
        for index, move in enumerate(best[:48], start=1):
            state = state[list(cube.geometry.inverse_permutation(move))]
            if index in (4, 8, 14, 22, 32, 48):
                cuts.append((state, best[:index]))
        continued = _grip_routes(cube, tables, cuts, goal, grips[::5], (1, 4), 8, cancel)
        best = min((best, *continued), key=len)
    return best


def solve(cube, cancel=None, progress=None):
    from solver.polyhedral_shallow import solve_shallow
    from solver.solution_loops import shorten_polyhedral_word

    if cancel and cancel():
        raise InterruptedError()
    validate_expanded(cube)
    if cube.is_solved():
        return ()
    short = solve_shallow(cube, cancel, seconds=.08)
    if short is not None:
        replay = cube.entered()
        for move in short:
            replay.apply_move(move)
        if replay.is_solved():
            if progress:
                progress(1, 1)
            return short
    baseline = solve_expanded(cube, cancel)
    short = _route(cube, cancel, baseline)
    results = []
    for word in (short, baseline) if short != baseline else (baseline,):
        replay = cube.entered()
        for move in word:
            if cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
        if replay.is_solved():
            results.append(shorten_polyhedral_word(cube, word, cancel))
    if results:
        if progress:
            progress(1, 1)
        return min(results, key=len)
    raise ValueError('Fixed-slot solution replay failed')
