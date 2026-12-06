"""State-based solving for Mosaic/Fadi and the asymmetric Tins Cube."""
from functools import lru_cache
from itertools import combinations, permutations
import json
from pathlib import Path
import zlib

import numpy as np

from cube.polyhedral import Move, PolyhedralPuzzle
from solver.lattice_data import geometry_key
from solver.polyhedral import identify, inverse, inverse_word, piece_orbits, simplify


@lru_cache(maxsize=2)
def prepared(kind):
    if kind not in ('mosaic','tins'):
        raise ValueError('Unsupported corner-turning model')
    return json.loads(zlib.decompress(
        (Path(__file__).parent/'data'/f'{kind}_cycles.bin').read_bytes()))


def prepared_cycles(cube,targets):
    record=prepared(cube.puzzle_kind)
    if record['geometry']!=geometry_key(cube.geometry):
        raise ValueError('Mosaic/Tins formulas do not match the model')
    return {i:(tuple(Move(*m) for m in record['cycles'][str(i)]['word']),
               tuple(record['cycles'][str(i)]['base'])) for i in targets}


@lru_cache(maxsize=2)
def _cycle_roots(kind, n):
    from solver.polyhedral import apply_word
    from solver.polyhedral_optimize import _atoms

    cube = PolyhedralPuzzle(kind, n)
    geometry = cube.geometry
    orbits = piece_orbits(kind, n)
    targets = {i: orbit for i, orbit in enumerate(orbits) if len(orbit) > 1}
    degree = len(cube.colors)
    goal = np.arange(degree, dtype=np.uint8)
    orbit_slots = {i: np.asarray([s for p in orbit for s in geometry.pieces[p]])
                   for i, orbit in targets.items()}
    orbit_bits = np.zeros(degree, dtype=np.uint8)
    for i, slots in orbit_slots.items():
        orbit_bits[slots] = 1 << i
    roots = {i: {} for i in targets}

    def inspect(action, word):
        support = action != goal
        if np.any(support & (orbit_bits == 0)):
            return
        affected_orbits = int(np.bitwise_or.reduce(orbit_bits[support], initial=0))
        for index, slots in orbit_slots.items():
            active = slots[support[slots]]
            if len(active) != 6 or np.any(action[action[action[active]]] != active):
                continue
            first = int(active[0])
            cycle = tuple(geometry.stickers[s].piece for s in (first, action[first], action[action[first]]))
            if len(set(cycle)) != 3:
                continue
            a, b, c = cycle
            cycle = min((a, b, c), (b, c, a), (c, a, b))
            key = affected_orbits, cycle
            previous = roots[index].get(key)
            reduced = simplify(word, 3)
            if previous is None or len(reduced) < len(previous):
                roots[index][key] = reduced

    moves = tuple(_atoms(cube))
    actions = {m: np.asarray(geometry.permutation(m), dtype=np.uint8) for m in moves}
    for move in moves:
        inspect(actions[move], (move,))
    for a, b in combinations(moves, 2):
        ab = actions[b][actions[a]]
        ai, bi = a.inverse(3), b.inverse(3)
        commutator = actions[bi][actions[ai][ab]]
        for action, word, powers in ((ab, (a, b), 4), (commutator, (a, b, ai, bi), 2)):
            p = action
            for i in range(1, powers + 1):
                if np.array_equal(p, goal):
                    break
                inspect(p, word * i)
                inspect(np.argsort(p), inverse_word(word * i, 3))
                p = action[p]
    for word, _ in prepared_cycles(cube, targets).values():
        inspect(np.asarray(apply_word(geometry, word)), word)
    return targets, roots


@lru_cache(maxsize=18)
def _transport(kind, n, target, protected):
    from solver.weighted_cycle_transport import WeightedCycleTransport

    targets, roots = _cycle_roots(kind, n)
    # Setup turns preserve orbit membership, so undoing the setup also preserves the guard.
    choices = sorted(((cycle, word) for (support, cycle), word in roots[target].items()
                      if not support & protected), key=lambda row: len(row[1]))
    cycle, formula = choices[0]
    transport = WeightedCycleTransport(PolyhedralPuzzle(kind, n), targets[target], cycle,
                                       formula, len, roots=choices)
    return transport, formula


def _finish_orbit(state, cube, orbit, transport, formula, prefix, cancel):
    from solver.polyhedral_reduction import _cycle_splits, _oriented_triples

    geometry = cube.geometry
    indices = {piece: i for i, piece in enumerate(orbit)}
    slots = [geometry.pieces[p][0] for p in orbit]
    remaining = np.asarray([indices[geometry.stickers[state[s]].piece] for s in slots])
    goal = np.arange(len(orbit))
    if np.array_equal(remaining, goal):
        return ()
    triples = _oriented_triples(len(orbit))
    a, b, c = triples.T
    prices = transport.distances[a * transport.size2 + b * transport.size + c]
    result = ()
    while not np.array_equal(remaining, goal):
        if cancel and cancel():
            raise InterruptedError()
        picks = np.flatnonzero((prices > 0) & _cycle_splits(remaining, triples))
        if not picks.size:
            return None
        ranked = picks[np.argsort(prices[picks], kind='stable')[:20]]
        tail = (prefix[-8:] + result[-8:])[-8:]
        best = None
        for i in ranked:
            x, y, z = map(int, triples[i])
            targets = (orbit[x], orbit[y], orbit[z])
            word = transport.conjugate(targets, formula)
            joined = len(simplify(tail + word, 3)) - len(tail)
            placed = (int(remaining[z] == x) + int(remaining[x] == y) + int(remaining[y] == z))
            score = joined, -placed
            if best is None or score < best[0]:
                best = score, (x, y, z), word
        _, (x, y, z), word = best
        remaining[[x, y, z]] = remaining[[z, x, y]]
        result = simplify(result + word, 3)
    return result


def _staged_word(cube, start, goal, targets, limit, cancel):
    from solver.polyhedral_reduction import ordered_cap_turns

    best = None
    orders = tuple(permutations(targets))
    for cap_state, lead in ordered_cap_turns(cube, start, goal, cancel):
        for order in orders:
            state, word = cap_state, lead
            protected = 0
            for index in order:
                transport, formula = _transport(cube.puzzle_kind, cube.n, index, protected)
                moves = _finish_orbit(state, cube, targets[index], transport, formula, word, cancel)
                if moves is None:
                    break
                for move in moves:
                    state = state[list(cube.geometry.inverse_permutation(move))]
                word = simplify(word + moves, 3)
                protected |= 1 << index
            if len(word) < limit and np.array_equal(state, goal):
                best = word
                limit = len(word)
    return best


def solve_mosaic(cube, cancel=None, progress=None):
    from solver.polyhedral_optimize import _verify
    from solver.polyhedral_reduction import solve_tetrahedral
    from solver.polyhedral_shallow import solve_shallow
    from solver.solution_loops import shorten_polyhedral_word

    if cancel and cancel():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    short = solve_shallow(cube, cancel, seconds=.1)
    if short is not None and _verify(cube, short):
        return short
    start = np.asarray(inverse(identify(cube)), dtype=np.uint8)
    goal = np.arange(len(start), dtype=np.uint8)
    targets, _ = _cycle_roots(cube.puzzle_kind, cube.n)
    baseline = solve_tetrahedral(cube, cancel, progress)
    candidates = [baseline]
    forward = _staged_word(cube, start, goal, targets, len(baseline), cancel)
    if forward is not None:
        candidates.append(forward)
    # Invert the observed sticker permutation to search from the other end.
    reverse = _staged_word(cube, np.argsort(start), goal, targets, len(baseline), cancel)
    if reverse is not None:
        candidates.append(inverse_word(reverse, 3))
    best = min((shorten_polyhedral_word(cube, word, cancel) for word in candidates), key=len)
    if not _verify(cube, best):
        raise ValueError('Mosaic/Tins solution replay failed')
    return best
