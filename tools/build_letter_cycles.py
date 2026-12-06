"""Build shortest-known core-preserving three-cycles for the letter family."""
import argparse
from heapq import heapify, heappop, heappush
import json
from pathlib import Path
import zlib

import numpy as np

from cube.letter_cube import EXTENSIONS
from cube.polyhedral import Move
from solver.cuboid_extensions import expand, extension_mechanism
from solver.letter_extension_routes import cycle_key
from solver.polyhedral import inverse_word, simplify


def shortest_cycles(roots, moves, size):
    if not roots:
        raise ValueError('No independent three-cycle found')
    best = dict(roots)
    costs = {cycle: len(word) for cycle, word in best.items()}
    queue = [(costs[cycle], cycle) for cycle in sorted(best)]
    heapify(queue)
    while queue:
        cost, cycle = heappop(queue)
        if costs[cycle] != cost:
            continue
        a, b, c = cycle
        for perm, word, reverse in moves:
            target = cycle_key(perm[a], perm[b], perm[c])
            if target == cycle:
                continue
            bound = cost + 2 * len(word)
            if target in costs and costs[target] <= bound:
                continue
            costs[target] = bound
            best[target] = reverse + best[cycle] + word
            heappush(queue, (bound, target))
    if len(best) != size * (size - 1) * (size - 2) // 3:
        raise ValueError('Some oriented triples were not reached')
    return best


def build(kind):
    adapter, panels, _, _ = extension_mechanism(kind)
    bank = {}
    for template in adapter.moves():
        for amount in range(1, adapter.orders[template.axis]):
            move = Move(template.axis, 0, amount)
            perm = adapter.geometry.permutation(move)
            word = simplify(expand(kind, (move,)), 4)
            if perm not in bank or len(word) < len(bank[perm]):
                bank[perm] = word
    turns = tuple(bank.values())
    reverses = tuple(inverse_word(word, 4) for word in turns)
    perms = np.array(tuple(bank), dtype=np.int16)
    inverses = np.argsort(perms, axis=1)
    representatives = {}
    for i, (piece, _) in enumerate(panels):
        representatives.setdefault(piece, i)
    by_panel = np.array([representatives[piece] for piece, _ in panels])
    pivot = np.array(tuple(representatives.values()))
    piece_perms = by_panel[perms[:, pivot]]
    roots = {}
    identity = np.arange(len(panels))

    def record_candidates(candidates, indices, make_word):
        moved = candidates != identity
        moved_pieces = moved[:, pivot]
        # A true independent three-cycle moves three whole pieces and has no
        # effect on the panels of any other piece or on its own third power.
        selected = np.flatnonzero(moved_pieces.sum(axis=1) == 3)
        for i in selected:
            perm = candidates[i]
            a, b, c = pivot[moved_pieces[i]]
            if tuple(sorted(by_panel[perm[[a, b, c]]])) != (a, b, c):
                continue
            if not (perm[perm[perm]] == identity).all():
                continue
            if np.any(moved[i] & ~np.isin(by_panel, (a, b, c))):
                continue
            key = a, int(by_panel[perm[a]]), int(by_panel[perm[by_panel[perm[a]]]])
            word = make_word(indices[i])
            if key not in roots or len(word) < len(roots[key]):
                roots[key] = word

    record_candidates(perms, range(len(turns)), turns.__getitem__)
    for i, word in enumerate(turns):
        commutators = np.take_along_axis(inverses, inverses[i][perms[:, perms[i]]], axis=1)
        record_candidates(commutators, range(len(turns)), lambda j: simplify(
            word + turns[j] + reverses[i] + reverses[j], 4))

    tables = []
    for points in adapter.phase_points:
        orbit = tuple(p for p in points if p == by_panel[p])
        local = {p: i for i, p in enumerate(orbit)}
        iroutes = {cycle_key(*(local[p] for p in cycle)): word
                   for cycle, word in roots.items() if all(p in local for p in cycle)}
        transport = {}
        slots = np.searchsorted(pivot, orbit)
        for perm, word in zip(piece_perms[:, slots], turns):
            action = tuple(local[p] for p in perm)
            if action != tuple(range(len(orbit))) and (
                    action not in transport or len(word) < len(transport[action])):
                transport[action] = word
        moves = [(perm, word, inverse_word(word, 4)) for perm, word in transport.items()]
        routes = shortest_cycles(iroutes, moves, len(orbit))
        tables.append([[*cycle, [[m.axis, m.layer, m.amount] for m in simplify(word, 4)]]
                       for cycle, word in sorted(routes.items())])
    data = {'fingerprint': adapter.fingerprint, 'cycles': tables}
    path = Path(__file__).resolve().parents[1] / 'solver' / 'data' / f'{kind}_extension_cycles.bin'
    path.write_bytes(b'LC01' + zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    print(kind, [len(table) for table in tables], path.stat().st_size, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', nargs='*')
    for kind in parser.parse_args().kind or EXTENSIONS:
        if kind not in EXTENSIONS:
            parser.error(f'Unknown letter model {kind!r}')
        build(kind)
