"""Restore the eight visible corners directly, then reduce the painted discs."""
from functools import lru_cache

import numpy as np

from cube.polyhedral import CUBE, Move


def compact_turns(word):
    """Free discs commute until the next core turn changes their membership."""
    output = []
    pending = {}

    def emit(move):
        angle = move.amount
        if output and (output[-1].axis, output[-1].layer) == (move.axis, move.layer):
            angle += output.pop().amount
        angle = round((angle + 180) % 360 - 180, 10)
        if abs(angle) > 1e-6:
            output.append(Move(move.axis, move.layer, angle))

    for move in word:
        if move.layer == 0:
            pending[move.axis] = pending.get(move.axis, 0) + move.amount
            continue
        for axis, angle in pending.items():
            emit(Move(axis, 0, angle))
        pending.clear()
        emit(move)
    for axis, angle in pending.items():
        emit(Move(axis, 0, angle))
    return tuple(output)


@lru_cache(maxsize=1)
def _corner_slots():
    from collections import defaultdict
    from solver.pentacle_state import root_slots

    root = root_slots()[0]
    homes = defaultdict(list)
    for i, panel in enumerate(root.panels):
        if i not in root.hidden_panels:
            homes[panel.home].append(i)
    slots = {}
    for panels in homes.values():
        if len(panels) != 3:
            continue
        normals = [CUBE[root.panels[i].face] for i in panels]
        position = tuple(sum(values) for values in zip(*normals))
        slots.update({i: (position, normal) for i, normal in zip(panels, normals)})
    return slots


@lru_cache(maxsize=18)
def _outer_turn(axis, amount):
    from solver.pentacle_state import normalize, permutation, root_slots

    work = root_slots()[0].clone()
    prefix = work.alignment_moves(axis) + (Move(axis, 1, amount),)
    work.apply_moves(prefix)
    work, tail = normalize(work)
    return prefix + tail, np.argsort(permutation(work))


def _solve_corners(state, cancel, face_order, seconds):
    from cube.colors import DEFAULT_COLORS
    from cube.cube2 import Cube2
    from cube.notation import parse_move_str
    from solver.solver2 import solve_2x2

    faces = 'URFDLB'
    work = Cube2.solved()
    for i, (position, normal) in _corner_slots().items():
        work.cubies[position].stickers[normal] = DEFAULT_COLORS[faces[state[i]]]

    class Cancel:
        def is_set(self):
            return cancel is not None and cancel()

    result = solve_2x2(work, Cancel(), time_limit=seconds, search_faces=face_order)
    if not result.success:
        return None
    prefix = []
    for token in result.moves:
        face, _, count = parse_move_str(token)
        word, pull = _outer_turn(faces.index(face), -90 * count % 360)
        prefix.extend(word)
        state = state[pull]
    return compact_turns(prefix), state


@lru_cache(maxsize=1)
def _disc_levels():
    from solver.pentacle_state import table

    data = table()
    corners = frozenset(_corner_slots())
    levels = []
    for base, orbit in zip(data['base'], data['transversals']):
        if len(orbit) < 2 or base in corners:
            continue
        choices = [(int(i), line) for i, line in orbit.items()
                   if all(line['permutation'][p] == p for p in corners)]
        if len(choices) < 2:
            continue
        sources = np.asarray([i for i, _ in choices])
        pulls = np.asarray([line['permutation'] for _, line in choices], dtype=np.uint8)
        words = tuple(compact_turns(Move(a, layer, -amount) for a, layer, amount in reversed(line['word']))
                      for _, line in choices)
        costs = np.asarray(list(map(len, words)), dtype=np.int32)
        levels.append((base, sources, pulls, words, costs))
    return levels


def _pair_discs(state, goal, cancel, width, weight):
    states = state[None, :]
    prices = np.zeros(1, dtype=np.int32)
    paths = [()]
    for base, sources, pulls, words, costs in _disc_levels():
        if cancel and cancel():
            raise InterruptedError()
        parents, turns = np.nonzero(states[:, sources] == goal[base])
        if not parents.size:
            break
        children = states[parents[:, None], pulls[turns]]
        price = prices[parents] + costs[turns]
        mismatch = np.count_nonzero(children != goal, axis=1)
        solved = np.flatnonzero(mismatch == 0)
        if solved.size:
            return min((compact_turns(paths[parents[i]] + words[turns[i]]) for i in solved), key=len)

        ranks = np.lexsort((mismatch, price + weight * mismatch))
        seen = set()
        selected = []
        for index in ranks:
            key = children[index].tobytes()
            if key in seen:
                continue
            seen.add(key)
            selected.append(index)
            if len(selected) == width:
                break
        paths = [paths[parents[i]] + words[turns[i]] for i in selected]
        states, prices = children[selected], price[selected]
    return None


def pentacle_candidates(colours, goal, cancel):
    state = np.asarray(colours, dtype=np.int8)
    target = np.asarray(goal, dtype=np.int8)
    slots = list(_corner_slots())
    candidates = []
    # Different corner routes can leave very different disc permutations.
    for face_order, seconds in ((range(6), .75), ((2, 0, 1, 5, 3, 4), 1.2)):
        corners = _solve_corners(state, cancel, face_order, seconds)
        if corners is None:
            break
        prefix, remainder = corners
        if not np.array_equal(remainder[slots], target[slots]):
            continue
        if np.array_equal(remainder, target):
            candidates.append(prefix)
            break
        for width, weight in ((48, 1), (96, 0), (72, 3)):
            word = _pair_discs(remainder, target, cancel, width, weight)
            if word is not None:
                candidates.append(compact_turns(prefix + word))
        if candidates and min(map(len, candidates)) <= 340:
            break
    return candidates
