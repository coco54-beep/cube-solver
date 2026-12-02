"""Shorten the closed-shape colour tables for both Twins mechanisms."""
import argparse
from collections import defaultdict
from functools import lru_cache
from heapq import heappop, heappush
from itertools import combinations, permutations
import json
from math import prod
from pathlib import Path
import sys
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cube.polyhedral import Move
from cube.twins_aligned import expand
from cube.twins_cad_reduced import AlignedReducedTwins, generators, reduction, source_key
from cube.twins_state import TwinsState
from solver.lattice_data import geometry_key
from solver.polyhedral import apply_word, inverse_word, simplify
from solver.polyhedral_optimize import _atoms
from solver.polyhedral_reduction import Transports
from solver.twins import ASSET


def _cycles(action):
    remaining = {i for i, target in enumerate(action) if target != i}
    while remaining:
        first = min(remaining)
        cycle = [first]
        while action[cycle[-1]] != first:
            cycle.append(action[cycle[-1]])
        remaining.difference_update(cycle)
        yield tuple(cycle)


def _scan_local_words(geometry, moves, inspect):
    order = geometry.spec.turn_order
    actions = np.asarray([geometry.permutation(move) for move in moves])
    inverses = np.argsort(actions, axis=1)
    rows = np.arange(len(actions))[:, None]
    commutators = {}

    def powers(batch, formula):
        powered = batch
        for count in range(1, 13):
            inspect(powered, lambda index: formula(index) * count)
            powered = batch[rows, powered]

    for index, action in enumerate(actions):
        pair = actions[:, action]
        commutator = inverses[rows, inverses[index, pair]]
        powers(pair, lambda j: (moves[index], moves[j]))

        def commutator_word(j):
            return ((moves[index], moves[j])
                    + inverse_word((moves[j], moves[index]), order))

        powers(commutator, commutator_word)
        for j, candidate in enumerate(commutator):
            commutators.setdefault(candidate.tobytes(), (candidate, commutator_word(j)))

    for action, word in commutators.values():
        commutator = inverses[rows, np.argsort(action)[actions[:, action]]]
        backwards = inverse_word(word, order)
        powers(commutator, lambda j: word + (moves[j],) + backwards +
               inverse_word((moves[j],), order))


def _discover(cube, moves, edges, petals):
    geometry = cube.geometry
    order = geometry.spec.turn_order
    reps = np.asarray([geometry.pieces[p][0] for p in edges])
    piece_ids = np.asarray([s.piece for s in geometry.stickers])
    local = {piece: i for i, piece in enumerate(edges)}
    corners = np.asarray([s for slots in geometry.pieces if len(slots) == 3 for s in slots])
    petals = np.asarray(petals, dtype=np.intp)
    edge_seeds, double_swaps = {}, {}
    petal_word = None

    def remember(bank, key, word):
        word = simplify(word, order)
        if key not in bank or len(word) < len(bank[key]):
            bank[key] = word

    def inspect(batch, formula):
        nonlocal petal_word
        closed = np.all(batch[:, corners] == corners, axis=1)
        moved = np.count_nonzero(batch[:, reps] != reps, axis=1)
        for index in np.flatnonzero(closed & ((moved == 3) | (moved == 4))):
            action = tuple(local[p] for p in piece_ids[batch[index, reps]])
            cycles = tuple(_cycles(action))
            if len(cycles) == 1 and len(cycles[0]) == 3:
                remember(edge_seeds, cycles[0], formula(index))
            elif len(cycles) == 2 and all(len(cycle) == 2 for cycle in cycles):
                remember(double_swaps, cycles, formula(index))
        if not len(petals):
            return
        changed = np.count_nonzero(batch[:, petals] != petals, axis=1)
        for index in np.flatnonzero(closed & (moved == 0) & (changed == 3)):
            # The two sticker orbits of the edges determine their orientation.
            word = simplify(formula(index), order)
            if petal_word is None or len(word) < len(petal_word):
                petal_word = word

    _scan_local_words(geometry, moves, inspect)

    by_swap = defaultdict(list)
    for (first, second), word in double_swaps.items():
        by_swap[first].append((second, word))
        by_swap[second].append((first, word))
    for alternatives in by_swap.values():
        for (a, first), (b, second) in combinations(alternatives, 2):
            if len(set(a) | set(b)) != 3:
                continue
            common, = set(a) & set(b)
            x, = set(a) - {common}
            y, = set(b) - {common}
            cycle = x, y, common
            cycle = min(cycle, cycle[1:] + cycle[:1], cycle[2:] + cycle[:2])
            remember(edge_seeds, cycle, first + second)
    return edge_seeds, double_swaps, petal_word


def _reorder_petals(cube, base, stages, cost, certify):
    """Pick short formulas and an order that protects completed petal orbits."""
    geometry = cube.geometry
    order = geometry.spec.turn_order
    core = np.asarray(base)
    slots = [np.asarray(row['slots']) for row in stages]
    banks = [{} for _ in slots]

    def offer(action, moved_counts, word):
        support = sum(1 << i for i, count in enumerate(moved_counts) if count)
        word = simplify(word, order)
        steps = cost(word)
        for i, count in enumerate(moved_counts):
            if count != 3:
                continue
            first = int(min(slots[i][action[slots[i]] != slots[i]]))
            trip = first, int(action[first]), int(action[action[first]])
            key = support ^ (1 << i), trip
            previous = banks[i].get(key)
            if previous is None or steps < previous[0]:
                banks[i][key] = steps, word

    def inspect(batch, formula):
        indices = np.flatnonzero(np.all(batch[:, core] == core, axis=1))
        if not len(indices):
            return
        closed = batch[indices]
        counts = np.stack([np.count_nonzero(closed[:, group] != group, axis=1) for group in slots], axis=1)
        for index in np.flatnonzero(np.any(counts == 3, axis=1)):
            offer(closed[index], counts[index], formula(indices[index]))

    for row in stages:
        word = tuple(Move(*m) for m in row['word'])
        action = np.asarray(apply_word(geometry, word))
        offer(action, [np.count_nonzero(action[group] != group) for group in slots], word)
    _scan_local_words(geometry, _atoms(cube), inspect)

    @lru_cache(maxsize=None)
    def shortest(i, completed):
        return min((steps for (touched, _), (steps, _) in banks[i].items()
                    if not touched & completed), default=float('inf'))

    def schedule_cost(schedule):
        completed = 0
        total = 0
        for i in schedule:
            total += shortest(i, completed)
            completed |= 1 << i
        return total

    best_order = min(permutations(range(len(stages))), key=schedule_cost)
    completed = 0
    result = []
    for i in best_order:
        candidates = [(steps, trip, word) for (touched, trip), (steps, word) in banks[i].items()
                      if not touched & completed]
        candidates.sort(key=lambda record: record[:2])
        if not candidates:
            raise ValueError('No petal formula preserves the completed groups')
        minimum = candidates[0][0]
        variants = {}
        for steps, trip, word in candidates:
            if steps > minimum + 6 or len(variants) >= 96:
                break
            variants.setdefault(trip, word)

        protected = set(base) | {int(s) for j, group in enumerate(slots) if completed & (1 << j) for s in group}
        records = []
        for trip, word in variants.items():
            action = apply_word(geometry, word)
            if (any(action[s] != s for s in protected)
                    or {s for s in slots[i] if action[s] != s} != set(trip)
                    or any(action[a] != b for a, b in zip(trip, trip[1:] + trip[:1]))):
                raise ValueError('Short petal formula changes a protected slot')
            certify(word, action)
            records.append(dict(base=trip, word=[(m.axis, m.layer, m.amount) for m in word]))
        primary, *alternates = records
        result.append(dict(slots=stages[i]['slots'], coverage=stages[i]['coverage'],
                           alternates=alternates, **primary))
        completed |= 1 << i
    return result


def _double_swap_words(cube, moves, edges, seeds):
    """Transport coupled edge swaps to other sets of four unsolved edges."""
    g = cube.geometry
    indices = {p: i for i, p in enumerate(edges)}
    routes = []
    for move in moves:
        action = g.permutation(move)
        routes.append(tuple(indices[g.stickers[action[g.pieces[p][0]]].piece] for p in edges))

    def canonical(a, b, c, d):
        left = (a, b) if a < b else (b, a)
        right = (c, d) if c < d else (d, c)
        return left + right if left < right else right + left

    parents, distances, queue = {}, {}, []
    for (first, second), word in seeds.items():
        state = first + second
        distances[state] = len(word)
        parents[state] = None, word
        heappush(queue, (len(word), state))
    while queue:
        distance, state = heappop(queue)
        if distances[state] != distance:
            continue
        a, b, c, d = state
        for move, action in zip(moves, routes):
            child = canonical(action[a], action[b], action[c], action[d])
            if distance + 2 < distances.get(child, float('inf')):
                distances[child] = distance + 2
                parents[child] = state, move
                heappush(queue, (distance + 2, child))
    for state in parents:
        setup, root = [], state
        while parents[root][0] is not None:
            root, move = parents[root]
            setup.append(move)
        setup.reverse()
        word = inverse_word(setup, g.spec.turn_order) + parents[root][1] + tuple(setup)
        yield tuple(edges[i] for i in state), simplify(word, g.spec.turn_order)


def optimize(data, *, reference=False):
    if reference:
        from cube.twins_pcubes import TwinsPCubesState
        from cube import twins_pcubes_aligned as aligned
        cube = aligned.AlignedTwinsPCubes()
        physical = TwinsPCubesState()
        kept = tuple(range(len(cube.colors)))
        source, native, emit = aligned.source_key, aligned.generators, aligned.expand
    else:
        cube = AlignedReducedTwins()
        physical = TwinsState()
        kept, _ = reduction()
        source, native, emit = source_key, generators, expand
    geometry = cube.geometry
    macros = [[list(move) for move in word] for word in data.get('macros', ())]
    expected = [[[m.axis, m.layer, m.amount] for m in word] for _, word in native()]
    if (data.get('version') != 2 or data.get('source') != source()
            or data.get('geometry') != geometry_key(geometry) or macros != expected):
        raise ValueError('Twins table does not match its physical model')
    edges = tuple(p for p, slots in enumerate(geometry.pieces) if len(slots) == 2)
    regular_moves = [move for move in _atoms(cube) if len(emit((move,))) == 1]
    base, rows = list(data['base']), list(data['transversals'])
    petals = tuple(s for s in base if len(geometry.pieces[geometry.stickers[s].piece]) == 1)
    edge_seeds, double_swaps, petal_word = _discover(cube, regular_moves, edges, petals)
    if not edge_seeds or (petals and petal_word is None):
        raise ValueError('No short formulas preserve the mechanical core')

    def certify(word, action):
        full = physical.clone().apply_moves(emit(word)).aligned_permutation()
        if tuple(full[s] for s in kept) != tuple(kept[s] for s in action):
            raise ValueError('Twin formula disagrees with whole-material replay')

    if petals:
        action = apply_word(geometry, petal_word)
        if tuple(base[-len(petals):]) != petals:
            raise ValueError('Petals must form the last stage of the original table')
        base, rows = base[:-len(petals)], rows[:-len(petals)]
        if any(action[s] != s for s in base):
            raise ValueError('Petal formula changes the mechanical core')
        initial = min(s for s in petals if action[s] != s)
        trip = initial, action[initial], action[action[initial]]
        slots = tuple(sorted(petals))
        if set(trip) != {s for s in slots if action[s] != s} or action[trip[-1]] != initial:
            raise ValueError('Petal formula does not perform a three-cycle')
        orbit = tuple(geometry.stickers[s].piece for s in slots)
        root = tuple(geometry.stickers[s].piece for s in trip)
        transport = Transports(cube, orbit, root, both_directions=True)
        while transport._expand():
            pass
        coverage = int(np.count_nonzero(transport.parents >= 0))
        if coverage != len(slots) * (len(slots) - 1) * (len(slots) - 2) // 3:
            raise ValueError('Short petal formula does not reach the entire orbit')
        certify(petal_word, action)
        data['leaf_stages'].insert(0, dict(slots=slots, base=trip, coverage=coverage,
                                          word=[(m.axis, m.layer, m.amount) for m in petal_word]))

    levels = {s: level for level, s in enumerate(base)}
    def cost(word):
        return len(emit(word)) if reference else len(word)

    costs = [{beta: cost(tuple(Move(*m) for m in r['word'])) for beta, r in row.items()}
             for row in rows]
    updates = {}

    def offer(pieces, word):
        level = min(levels[s] for p in pieces for s in geometry.pieces[p])
        steps = cost(word)
        if steps >= max(costs[level].values()):
            return
        action = apply_word(geometry, word)
        beta = str(action[base[level]])
        if beta not in rows[level] or any(action[s] != s for s in base[:level]):
            raise ValueError('Short edge formula is outside its certified stabilizer')
        if steps < costs[level][beta]:
            costs[level][beta] = steps
            updates[level, beta] = action, word

    for pieces, word in _double_swap_words(cube, regular_moves, edges, double_swaps):
        offer(pieces, word)
    roots = sorted(edge_seeds.items(), key=lambda item: (len(item[1]), item[0]))
    (first, primitive), *_ = roots
    alternatives = [(tuple(edges[i] for i in cycle), word) for cycle, word in roots
                    if len(word) <= len(primitive) + 2]
    root = tuple(edges[i] for i in first)
    if reference:
        from solver.weighted_cycle_transport import WeightedCycleTransport
        transport = WeightedCycleTransport(cube, edges, root, primitive, cost, roots=alternatives)
    else:
        transport = Transports(cube, edges, root, both_directions=True,
                               primitive=primitive, cycle_roots=alternatives)
    for triple in permutations(edges, 3):
        if triple[0] == min(triple):
            offer(triple, transport.conjugate(triple, primitive))

    for (level, beta), (action, word) in updates.items():
        certify(word, action)
        rows[level][beta] = dict(permutation=action, word=[(m.axis, m.layer, m.amount) for m in word])
    data.update(base=base, core_points=sorted(base), transversals=rows,
                order=str(prod(len(row) for row in rows)), verified_transversals=sum(map(len, rows)))
    if reference:
        data['leaf_stages'] = _reorder_petals(cube, base, data['leaf_stages'], cost, certify)
    return len(updates), len(primitive), len(petal_word or ())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pcubes', action='store_true')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    asset = ASSET.with_name('twins_pcubes_colour_group.bin') if args.pcubes else ASSET
    data = json.loads(zlib.decompress((args.input or asset).read_bytes()))
    updates, edge, petal = optimize(data, reference=args.pcubes)
    (args.output or asset).write_bytes(zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    print(f'{updates} shorter edge formulas, {edge} moves for the edge cycle, {petal} for the petal cycle')


if __name__ == '__main__':
    main()
