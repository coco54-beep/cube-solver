"""Shorten the independently turning halves of a fixed-core Siamese cube."""
from functools import lru_cache

import numpy as np

from cube.polyhedral import PolyhedralPuzzle
from cube.siamese import configuration, core_centres
from solver.polyhedral import inverse_word
from solver.polyhedral_optimize import _atoms, _verify
from solver.polyhedral_shallow import _finish_table


@lru_cache(maxsize=2)
def _cores(kind):
    cube = PolyhedralPuzzle(kind, 3)
    geometry = cube.geometry
    pivots = configuration(kind)[3]
    result = []
    for center in core_centres(kind):
        moves = tuple(move for move in _atoms(cube) if pivots[move.axis] == center)
        actions = tuple(geometry.inverse_permutation(move) for move in moves)
        slots = tuple(i for i in range(len(cube.colors)) if any(a[i] != i for a in actions))
        indices = {slot: i for i, slot in enumerate(slots)}
        pullbacks = np.asarray([[indices[a[i]] for i in slots] for a in actions], dtype=np.intp)
        goal = bytes(cube.colors[i] for i in slots)
        ends = _finish_table(goal, None, tuple(m.inverse(4) for m in moves), pullbacks, 4, lambda: True)
        corners = tuple(i for i in slots if len(geometry.pieces[geometry.stickers[i].piece]) == 3)
        corner_index = {slot: i for i, slot in enumerate(corners)}
        rotations = [tuple(corner_index[a[i]] for i in corners) for a in actions]
        root = bytes(cube.colors[i] for i in corners)
        distances = {root: 0}
        frontier = [root]
        for depth in range(1, 7):
            following = []
            for state in frontier:
                for perm in rotations:
                    child = bytes(map(state.__getitem__, perm))
                    if child not in distances:
                        distances[child] = depth
                        following.append(child)
            frontier = following
        result.append((slots, moves, pullbacks, goal, ends,
                       [indices[i] for i in corners], distances))
    if set(result[0][0]) & set(result[1][0]):
        raise ValueError('Siamese core turns overlap')
    return tuple(result)


def _short_core(colors, table, cancel):
    slots, moves, actions, goal, endings, corners, distances = table
    start = bytes(colors[i] for i in slots)
    if start in endings:
        return endings[start]
    goal_array = np.frombuffer(goal, dtype=np.uint8)
    frontier = {start: ()}
    visited = {start: ()}
    for depth in range(9):
        following = {}
        best = None
        for state, prefix in frontier.items():
            if cancel and cancel():
                raise InterruptedError()
            children = np.frombuffer(state, dtype=np.uint8)[actions]
            wrong = np.count_nonzero(children != goal_array, axis=1)
            for i, child in enumerate(children):
                key = child.tobytes()
                tail = endings.get(key)
                if tail is not None:
                    word = prefix + (moves[i],) + tail
                    if best is None or len(word) < len(best):
                        best = word
                elif depth < 8 and key not in visited and key not in following:
                    rank = distances.get(child[corners].tobytes(), 7) * 4 + int(wrong[i])
                    following[key] = rank, prefix + (moves[i],)
        if best is not None:
            return best
        ordered = sorted(following, key=lambda k: following[k][0])
        frontier = {key: following[key][1] for key in ordered[:220]}
        if not frontier:
            break
        visited.update(frontier)
    # Search from the other end as well. Every intersection includes the
    # complete colour state of this core, not only its corner projection.
    target = np.frombuffer(start, dtype=np.uint8)
    frontier = {goal: ()}
    seen = {goal}
    for _ in range(11):
        following = {}
        best = None
        for state, prefix in frontier.items():
            if cancel and cancel():
                raise InterruptedError()
            children = np.frombuffer(state, dtype=np.uint8)[actions]
            wrong = np.count_nonzero(children != target, axis=1)
            for i, child in enumerate(children):
                key = child.tobytes()
                lead = visited.get(key)
                path = prefix + (moves[i],)
                if lead is not None:
                    word = lead + inverse_word(path, 4)
                    if best is None or len(word) < len(best):
                        best = word
                elif key not in seen and key not in following:
                    following[key] = int(wrong[i]), path
        if best is not None:
            return best
        ranked = sorted(following, key=lambda key: following[key][0])[:300]
        frontier = {key: following[key][1] for key in ranked}
        if not frontier:
            break
        seen.update(frontier)
    return None


@lru_cache(maxsize=4)
def _core_reduction(kind, index):
    from solver.expanded_polyhedra import prepared_chain
    from solver.fixed_slot_routes import RouteRow

    cube = PolyhedralPuzzle(kind, 3)
    slots, moves, _, _, _, _, _ = _cores(kind)[index]
    local = {slot: i for i, slot in enumerate(slots)}
    axes = {move.axis for move in moves}
    chain = prepared_chain(cube)
    table = []
    for slot in chain.base:
        if slot not in local:
            continue
        targets, actions, words = [], [], []
        for target, (action, word) in chain.trans[slot].items():
            targets.append(local[target])
            actions.append([local[action[i]] for i in slots])
            words.append(tuple(move for move in word.inverse().flatten(4) if move.axis in axes))
        table.append(RouteRow(local[slot], (), np.asarray(actions, dtype=np.uint8),
                              np.asarray(targets, dtype=np.intp),
                              np.fromiter(map(len, words), dtype=np.int32), tuple(words)))
    return tuple(table)


def _reduce_core(cube, index, table, cancel):
    from solver.fixed_slot_routes import _beam
    from solver.polyhedral import simplify

    slots, moves, actions, target, _, _, _ = table
    goal = np.frombuffer(target, dtype=np.uint8)
    start = np.asarray([cube.colors[i] for i in slots], dtype=np.uint8)
    plans = {start.tobytes(): (start, ())}
    for move, state in zip(moves, start[actions]):
        plans.setdefault(state.tobytes(), (state, (move,)))
    for state, path in tuple(plans.values())[1:]:
        for move, child in zip(moves, state[actions]):
            if (move.axis, move.layer) != (path[-1].axis, path[-1].layer):
                plans.setdefault(child.tobytes(), (child, (*path, move)))
    shortlist = sorted(plans.values(), key=lambda item: len(item[1]) + np.count_nonzero(item[0] != goal))[:72]
    options = [(state, lead, weight) for state, lead in shortlist for weight in (0, 3, 9)]
    states = np.asarray([state for state, _, _ in options])
    lengths = np.fromiter((len(lead) for _, lead, _ in options), dtype=np.int32)
    weights = np.fromiter((weight for _, _, weight in options), dtype=np.int32)
    rows = _core_reduction(cube.puzzle_kind, index)
    variants = _beam(rows, goal, states, lengths, weights, 8, cancel)
    return min((simplify(options[group][1] + tuple(move for row, choice in zip(rows, choices)
                                                  for move in row.words[choice]), 4)
                for group, choices in variants), key=len, default=None)


def solve_siamese(cube, cancel=None, progress=None):
    from solver.edge_colour_routes import direct_turns, sift_candidates
    from solver.expanded_polyhedra import prepared_chain, solve_expanded, validate_expanded

    validate_expanded(cube)
    if cube.is_solved():
        return ()
    word = []
    work = cube.entered()
    for i, table in enumerate(_cores(cube.puzzle_kind)):
        route = _short_core(work.colors, table, cancel)
        if route is None:
            route = _reduce_core(work, i, table, cancel)
        if route is not None:
            for move in route:
                work.apply_move(move)
            word.extend(route)
        if progress:
            progress(i + 1, 2)
    if work.is_solved() and len(word) <= 24:
        return tuple(word)
    if not work.is_solved():
        word.extend(solve_expanded(work, cancel))
    original = solve_expanded(cube, cancel)
    chain = prepared_chain(cube)
    rows = tuple(tuple((target, action, tuple(turns.flatten(4, cancel)))
                       for target, (action, turns) in chain.trans[slot].items()) for slot in chain.base)
    options = sift_candidates(cube, chain.base, rows, direct_turns, cancel, diverse=True)
    for route in sorted((tuple(word), original, *options), key=len):
        if _verify(cube, route):
            return route
    raise ValueError('Siamese solution replay failed')
