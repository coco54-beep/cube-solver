"""Compare short physical setups around the Tangram stabilizer chain."""
from functools import lru_cache
from itertools import groupby
from math import tau

import numpy as np

from cube.appearance import transform_frame
from cube.articulated import turn_frame
from cube.polyhedral import Move, dot
from solver.polyhedral import inverse_word, simplify
from solver.tangram_table import compact, load_table


class TangramRoutes:
    def __init__(self, table):
        self.table = table
        self.identity = np.arange(table.degree, dtype=np.uint8)
        self.levels = []
        for base, orbit in zip(table.base, table.transversals):
            actions = np.tile(self.identity, (table.degree, 1))
            costs = np.full(table.degree, -1, dtype=np.int32)
            words = {}
            for dest, (pull, factors) in orbit.items():
                actions[dest] = pull
                word = compact(m for index in factors for m in table.strong_word(-(index + 1)))
                costs[dest] = len(word)
                words[dest] = word
            if len(orbit) > 1:
                self.levels.append((base, actions, costs, words))

        model = table.model
        frontier = [(model.cube.frames, ())]
        visited = {model.cube.frames}
        setups = {tuple(self.identity): ()}
        for _ in range(4 if table.kind == 'tangram_extreme' else 3):
            following = []
            for frames, word in frontier:
                for state, move in model.children(frames):
                    if state in visited:
                        continue
                    visited.add(state)
                    path = (*word, move)
                    following.append((state, path))
                    if model.shape_code(state) == model.root_code:
                        element = table.element(state)
                        if element is not None:
                            setups.setdefault(element, path)
            frontier = following
        self.actions = np.asarray(list(setups), dtype=np.uint8)
        self.pulls = np.argsort(self.actions, axis=1)
        self.words = tuple(setups.values())
        self.costs = np.asarray(list(map(len, self.words)), dtype=np.int32)

    def rank(self, states, costs, cancel):
        lengths = costs.copy()
        for base, actions, prices, _ in self.levels:
            if cancel and cancel():
                raise InterruptedError()
            dest = states[:, base]
            added = prices[dest]
            lengths += np.where(added >= 0, added, 1_000_000)
            states = actions[dest[:, None], states]
        lengths[np.any(states != self.identity, axis=1)] = 1_000_000
        return np.argsort(lengths, kind='stable')

    def chain_word(self, state):
        word = []
        for base, actions, _, words in self.levels:
            dest = state[base]
            turns = words.get(dest)
            if turns is None:
                return None
            word.extend(turns)
            state = actions[dest, state]
        return tuple(word) if np.array_equal(state, self.identity) else None

    def _chain_candidates(self, element, cancel):
        start = np.asarray(element, dtype=np.uint8)
        leading = self.rank(self.actions[:, start], self.costs, cancel)
        trailing = self.rank(start[self.pulls], self.costs, cancel)
        pairs = [(0, 0)]
        pairs.extend((int(index), 0) for index in leading[:5])
        pairs.extend((0, int(index)) for index in trailing[:5])
        all_setups = range(len(self.words))
        for firsts, lasts in ((leading[:5], all_setups), (all_setups, trailing[:5])):
            first, last = np.meshgrid(firsts, lasts, indexing='ij')
            first, last = first.ravel(), last.ravel()
            states = self.actions[first[:, None], start[self.pulls[last]]]
            ranked = self.rank(states, self.costs[first] + self.costs[last], cancel)
            pairs.extend((int(first[i]), int(last[i])) for i in ranked[:12])
        words = set()
        for first, last in dict.fromkeys(pairs):
            state = self.actions[first, start[self.pulls[last]]]
            chain = self.chain_word(state)
            if chain is not None:
                words.add(compact(self.words[first] + chain + inverse_word(self.words[last], 6)))
        return words

    def candidates(self, element, cancel):
        words = self._chain_candidates(element, cancel)
        threshold = 70 if self.table.kind == 'tangram_extreme' else 18
        if words and min(map(len, words)) > threshold:
            inverse = np.argsort(element)
            words.update(inverse_word(word, 6) for word in self._chain_candidates(inverse, cancel))
        return sorted(words, key=lambda word: (len(word), tuple((m.axis, m.layer, m.amount) for m in word)))


@lru_cache(maxsize=2)
def routes(kind):
    return TangramRoutes(load_table(kind))


def omit_regrips(model, word):
    """Carry a whole 120-degree rotation into the coordinates of later turns."""
    principal = model.cube.principal_axis
    axis = model.axes[principal]
    mappings = []
    for angle in (0, -tau / 3, -2 * tau / 3):
        frame = turn_frame(axis, angle)
        mapped = []
        for normal in model.axes:
            rotated = transform_frame(frame, normal)
            target = next((i for i, old in enumerate(model.axes) if dot(old, rotated) > 1 - 1e-7), None)
            if target is None or model.cuts[target] != model.cuts[len(mapped)]:
                return word
            mapped.append(target)
        mappings.append(mapped)
    orientation = 0
    shortened = []
    for axis, turns in groupby(simplify(word, 6), key=lambda move: move.axis):
        if axis != principal:
            shortened.extend(Move(mappings[orientation][axis], move.layer, move.amount) for move in turns)
            continue
        amounts = [0, 0, 0]
        for move in turns:
            amounts[move.layer] = move.amount
        offset = max((0, 2, 4), key=amounts.count)
        shortened.extend(Move(principal, layer, (amount - offset) % 6)
                         for layer, amount in enumerate(amounts) if amount != offset)
        orientation = (orientation + offset // 2) % 3
    return simplify(shortened, 6)


def shorten_replay(model, start, word, cancel=None):
    """Replace detours by legal turns between exactly equal piece positions."""
    if len(word) < 10:
        return word
    states = [start]
    neighbors = []
    for move in word:
        if cancel and cancel():
            raise InterruptedError()
        following = model.apply(states[-1], move)
        if following is None:
            return word
        states.append(following)
    for state in states:
        if cancel and cancel():
            raise InterruptedError()
        neighbors.append(dict(model.children(state)))

    costs = [0] * len(states)
    links = [None] * len(word)
    later = {states[-1]: len(word)}
    for index in range(len(word) - 1, -1, -1):
        if cancel and cancel():
            raise InterruptedError()
        state = states[index]
        stop = index + 1
        moves = (word[index],)
        cost = costs[stop] + 1
        repeat = later.get(state)
        if repeat is not None and costs[repeat] < cost:
            stop, moves, cost = repeat, (), costs[repeat]
        direct = neighbors[index]
        for child, move in direct.items():
            hit = later.get(child)
            if hit is not None and costs[hit] + 1 < cost:
                stop, moves, cost = hit, (move,), costs[hit] + 1
        for hit in range(index + 3, min(len(states), index + 21)):
            price = costs[hit] + 2
            if price >= cost:
                continue
            back = neighbors[hit]
            middle = next((child for child in direct if child in back), None)
            if middle is not None:
                stop, moves, cost = hit, (direct[middle], back[middle].inverse(6)), price
        links[index] = stop, moves
        costs[index] = cost
        if repeat is None or cost <= costs[repeat]:
            later[state] = index

    result = []
    index = 0
    while index < len(word):
        index, moves = links[index]
        result.extend(moves)
    return compact(result)
