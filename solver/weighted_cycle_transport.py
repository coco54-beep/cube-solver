"""Setup routes costed in rotations of the physical puzzle."""
from heapq import heappop, heappush

import numpy as np

from solver.polyhedral import inverse_word
from solver.polyhedral_reduction import Transports


class WeightedCycleTransport(Transports):
    def __init__(self, cube, orbit, base, primitive, physical_cost, cancel=None, *, roots=()):
        super().__init__(cube, orbit, base, cancel, both_directions=True,
                         primitive=primitive, cycle_roots=roots)
        self.physical_cost = physical_cost
        distances = [-1] * len(self.parents)
        queue = []
        for code, (word, reverse) in self.roots.items():
            formula = primitive if word is None else word
            cost = physical_cost(inverse_word(formula, self.order) if reverse else formula)
            distances[code] = cost
            heappush(queue, (cost, code))
        maps = self._maps_np.tolist()
        costs = [2 * physical_cost((move,)) for move in self.moves]
        visits = 0
        while queue:
            cost, code = heappop(queue)
            if distances[code] != cost:
                continue
            visits += 1
            if visits % 64 == 0 and cancel and cancel():
                raise InterruptedError()
            a, remainder = divmod(code, self.size2)
            b, c = divmod(remainder, self.size)
            for i, mapping in enumerate(maps):
                child = self._canon(mapping[a], mapping[b], mapping[c])
                proposed = cost + costs[i]
                previous = distances[child]
                if previous < 0 or proposed < previous:
                    distances[child] = proposed
                    self.parents[child] = code
                    self.via[child] = i
                    heappush(queue, (proposed, child))
        self.distances = np.asarray(distances, dtype=np.int32)
        self._frontier = np.empty(0, dtype=np.int64)
