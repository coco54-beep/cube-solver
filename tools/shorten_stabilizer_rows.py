"""Shorten stabilizer transversals with rotated and conjugated legal turns."""
from collections import defaultdict
from heapq import heappop, heappush

from cube.polyhedral import Move
from solver.polyhedral import apply_word, inverse_word, simplify
from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations
from solver.polyhedral_optimize import _atoms


def shorten_rows(cube, base, rows):
    geometry = cube.geometry
    order = geometry.spec.turn_order
    levels = {slot: level for level, slot in enumerate(base)}
    generators = defaultdict(dict)
    certified = {axes for axes, _ in _turn_rotations(cube.puzzle_kind, cube.n)}
    rotations = [(axes, slots.tolist()) for axes, _, slots in
                 _slot_rotations(cube.puzzle_kind, cube.n) if axes in certified]
    setups = [(m, geometry.permutation(m)) for m in _atoms(cube)]

    def remember(edges, word):
        level = min(levels[a] for a, _ in edges if a in levels)
        for key, moves in ((tuple(sorted(edges)), word),
                           (tuple(sorted((b, a) for a, b in edges)), inverse_word(word, order))):
            table = generators[level]
            if key not in table or len(moves) < len(table[key]):
                table[key] = moves

    for row in rows:
        for entry in row.values():
            word = tuple(Move(*m) for m in entry['word'])
            if not word:
                continue
            edges = [(i, j) for i, j in enumerate(entry['permutation']) if i != j]
            remember(edges, word)
            if len(edges) <= 18 and len(word) <= 45:
                for axes, slots in rotations:
                    remember([(slots[a], slots[b]) for a, b in edges],
                             tuple(Move(axes[m.axis], m.layer, m.amount) for m in word))

    # A setup and its undo can move a short three-piece formula clear of
    # already restored stickers. Only expand the original short formulas.
    seeds = [(edges, word) for table in generators.values() for edges, word in table.items()
             if len(edges) <= 9 and len(word) <= 16]
    for edges, word in seeds:
        for move, action in setups:
            shifted = [(action[a], action[b]) for a, b in edges]
            if shifted != list(edges):
                remember(shifted, simplify((move.inverse(order),) + word + (move,), order))

    # As more points are unlocked, keep the cheapest action for each directed
    # edge. A shortest walk needs only the position of the current pivot.
    edges_by_source = defaultdict(dict)
    for level in reversed(range(len(base))):
        pivot, row = base[level], rows[level]
        for edges, word in generators[level].items():
            for source, target in edges:
                available = edges_by_source[source]
                if target not in available or len(word) < len(available[target]):
                    available[target] = word
        paths = {pivot: (0, ())}
        queue = [(0, pivot)]
        while queue:
            distance, source = heappop(queue)
            cost, prefix = paths[source]
            if cost != distance:
                continue
            for target, step in edges_by_source[source].items():
                total = cost + len(step)
                if target not in paths or total < paths[target][0]:
                    paths[target] = total, prefix + step
                    heappush(queue, (total, target))
        if set(paths) != {int(slot) for slot in row}:
            raise ValueError('Stabilizer orbit changed')
        for slot, (_, word) in paths.items():
            word = simplify(word, order)
            if len(word) >= len(row[str(slot)]['word']):
                continue
            action = apply_word(geometry, word)
            if action[pivot] != slot or any(action[p] != p for p in base[:level]):
                raise ValueError('Transversal changes a protected sticker')
            row[str(slot)] = dict(permutation=action, word=[(m.axis, m.layer, m.amount) for m in word])
