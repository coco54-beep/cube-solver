"""Search the aligned four-leaf clover by petal orbit and edge orientation."""
from functools import lru_cache
from itertools import combinations

import numpy as np

from solver.polyhedral_search import core_database


@lru_cache(maxsize=1)
def _tables():
    points, goal, moves, maps, patterns, _ = core_database('clover', 3)
    petals = []
    caps = []
    for slots, _ in patterns:
        if len(slots) == 2:
            caps.append(slots[0])
            continue
        solved = bytes(goal[s] for s in slots)
        states = [solved]
        labels = {solved: 0}
        indices = {s: i for i, s in enumerate(slots)}
        rows = []
        for state in states:
            row = []
            for action in maps:
                child = bytes(state[indices[action[s]]] for s in slots)
                if child not in labels:
                    labels[child] = len(states)
                    states.append(child)
                row.append(labels[child])
            rows.append(row)
        petals.append((slots, labels, np.asarray(rows, dtype=np.intp)))
    flips = np.asarray([sum(1 << i for i, s in enumerate(caps) if action[s] != s)
                        for action in maps], dtype=np.intp)
    return points, goal, moves, tuple(petals), caps, flips


_CAP_COUNTS = np.asarray([mask.bit_count() for mask in range(4096)])


@lru_cache(maxsize=1)
def _paired_distances():
    _, _, _, petals, _, _ = _tables()
    pairs = []
    for a, b in combinations(range(len(petals)), 2):
        first, second = petals[a][2], petals[b][2]
        size = len(second)
        distances = np.full(len(first) * size, 255, dtype=np.uint8)
        distances[0] = depth = 0
        frontier = np.array([0], dtype=np.intp)
        while frontier.size:
            following = (first[frontier // size] * size + second[frontier % size]).ravel()
            frontier = np.unique(following[distances[following] == 255])
            depth += 1
            distances[frontier] = depth
        pairs.append((a, b, distances.reshape(len(first), size)))
    return tuple(pairs)


def _children(states, petals, flips):
    columns = [rows[states[:, i]] for i, (_, _, rows) in enumerate(petals)]
    columns.append(states[:, -1, None] ^ flips)
    return np.stack(columns, axis=-1).reshape(-1, states.shape[1])


@lru_cache(maxsize=1)
def _finishes():
    _, _, moves, petals, _, flips = _tables()
    factors = np.cumprod([1, *(len(labels) for _, labels, _ in petals)], dtype=np.int64)
    states = np.zeros((1, len(factors)), dtype=np.intp)
    keys = np.zeros(1, dtype=np.int64)
    words = np.ones(1, dtype=np.int32)
    tails = words
    turn_ids = np.arange(len(moves))
    # Store the inverse path as base-12 digits with a leading sentinel.
    for _ in range(5):
        children = _children(states, petals, flips)
        child_keys = children @ factors
        unique, aliases = np.unique(child_keys, return_index=True)
        novel = ~np.isin(unique, keys)
        keep = aliases[novel]
        states = children[keep]
        tails = (tails[:, None] * len(moves) + turn_ids).ravel()[keep]
        keys = np.concatenate((keys, unique[novel]))
        words = np.concatenate((words, tails))
    order = np.argsort(keys)
    return factors, keys[order], words[order]


def solve_clover_short(cube, cancel=None):
    if cancel and cancel():
        raise InterruptedError()
    points, goal, moves, petals, caps, flips = _tables()
    state = bytes(cube.colors[i] for i in points)
    start = [labels.get(bytes(state[s] for s in slots)) for slots, labels, _ in petals]
    if None in start:
        return None
    start.append(sum(1 << i for i, s in enumerate(caps) if state[s] != goal[s]))
    if not any(start):
        return ()
    pairs = _paired_distances()
    factors, finish_keys, tails = _finishes()
    best = None
    for cap_weight in (3, 6):
        states = np.asarray([start])
        parents = []
        visited = states @ factors
        for depth in range(1, 29):
            if best is not None and depth >= len(best):
                break
            if cancel and cancel():
                raise InterruptedError()
            children = _children(states, petals, flips)
            keys = children @ factors
            hits = np.minimum(np.searchsorted(finish_keys, keys), len(finish_keys) - 1)
            matches = np.flatnonzero(finish_keys[hits] == keys)
            if matches.size:
                index = int(matches[np.argmin(tails[hits[matches]])])
                code = int(tails[hits[index]])
                tail = []
                while code > 1:
                    code, turn = divmod(code, len(moves))
                    tail.append(moves[turn])
                path = []
                parent, turn = divmod(index, len(moves))
                path.append(moves[turn])
                for choices in reversed(parents):
                    parent, turn = divmod(int(choices[parent]), len(moves))
                    path.append(moves[turn])
                if best is None or depth + len(tail) < len(best):
                    best = (*reversed(path), *tail)
            _, aliases = np.unique(keys, return_index=True)
            novel = aliases[~np.isin(keys[aliases], visited)]
            if not novel.size:
                break
            candidates = children[novel]
            distances = np.stack([distance[candidates[:, a], candidates[:, b]]
                                  for a, b, distance in pairs], axis=-1)
            cap_counts = _CAP_COUNTS[candidates[:, -1]]
            score = 2 * distances.sum(axis=1) + 4 * distances.max(axis=1) + cap_weight * cap_counts
            keep = novel[np.argsort(score, kind='stable')[:768]]
            states = children[keep]
            visited = np.concatenate((visited, keys[keep]))
            parents.append(keep)
    return best
