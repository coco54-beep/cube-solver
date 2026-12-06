"""Produce complete stabilizers and independent orbit cycles, not scrambles."""
import argparse
from collections import defaultdict
from heapq import heappop, heappush
from itertools import zip_longest
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cube.polyhedral import Move, PolyhedralPuzzle
from solver.drum_prism import core_points
from solver.lattice_data import geometry_key
from solver.polyhedral import StabilizerChain, apply_word, compose, inverse, inverse_word, piece_orbits, simplify
from solver.polyhedral_optimize import _atoms
from solver.polyhedral_reduction import primitives, _macro_cost
from scripts.compact_polyhedral_assets import compact


ASSET = ROOT / 'solver' / 'data' / 'drum_prism.bin'


def full_drum_chains(cube):
    """Build short full-action transversals for the two lower drum orders."""
    from sympy.combinatorics import Permutation, PermutationGroup
    from tools.weighted_group_builder import build as build_weighted

    geometry = cube.geometry
    order = geometry.spec.turn_order
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    groups = [[geometry.pieces[piece][0] for piece in orbit] for orbit in orbits if len(orbit) > 1]
    grouped = [slot for group in groups for slot in group]
    interleaved = [slot for row in zip_longest(*groups) for slot in row if slot is not None]
    pool = {geometry.permutation(move): (move,) for move in _atoms(cube)}
    chains = []
    for base in (grouped, interleaved):
        group = PermutationGroup([Permutation(action) for action in pool])
        group._schreier_sims(base=base)
        rows = build_weighted(pool, group.base, group.basic_orbits, [],
                              lambda word: simplify(word, order),
                              lambda word: inverse_word(word, order),
                              limit=110, preserve_group=True, bucket_limit=110)
        encoded = []
        for level, (pivot, row) in enumerate(zip(group.base, rows)):
            if len(row) == 1:
                continue
            words = {}
            for target, entry in row.items():
                word = entry['word']
                action = apply_word(geometry, word)
                if (action != entry['permutation'] or action[pivot] != int(target)
                        or any(action[s] != s for s in group.base[:level])):
                    raise ValueError('Invalid War Drum transversal')
                words[target] = [(move.axis, move.layer, move.amount) for move in word]
            encoded.append((pivot, words))
        chains.append(encoded)
    return chains


def add_full_drum_chains(records):
    for n in (2, 3):
        cube = PolyhedralPuzzle('war_drum', n)
        record = records[f'war_drum:{n}']
        if record['geometry'] != geometry_key(cube.geometry):
            raise ValueError('War Drum data does not match its geometry')
        record['full_chains'] = full_drum_chains(cube)
        print('Prepared full War Drum', n, flush=True)


def save(records):
    ASSET.write_bytes(zlib.compress(json.dumps(records, separators=(',', ':')).encode(), 9))
    print('Saved', ASSET, ASSET.stat().st_size, flush=True)


def _short_transversals(pivot, identity, generators):
    """Shortest paths of the pivot under generators that fix earlier points."""
    shortest = {pivot: (0, identity, ())}
    pending = [(0, pivot)]
    while pending:
        cost, position = heappop(pending)
        distance, action, word = shortest[position]
        if distance != cost:
            continue
        for step, moves in generators:
            destination = step[position]
            next_cost = cost + len(moves)
            if destination != position and (destination not in shortest or next_cost < shortest[destination][0]):
                shortest[destination] = (next_cost, compose(action, step), word + moves)
                heappush(pending, (next_cost, destination))
    return shortest


def shorten_prism_rows(cube, points, rows):
    """Rebuild long prism transversals using shorter Schreier generators."""
    geometry = cube.geometry
    order = geometry.spec.turn_order
    identity = tuple(range(len(points)))
    point_index = {point: i for i, point in enumerate(points)}
    levels = defaultdict(dict)
    max_word = 100
    max_active = 100

    def projected(action):
        return tuple(point_index[action[point]] for point in points)

    def add_generator(level, action, word):
        table = levels[level]
        for permutation, moves in ((action, word), (inverse(action), inverse_word(word, order))):
            previous = table.get(permutation)
            if previous is None or len(moves) < len(previous):
                table[permutation] = moves
        if len(table) > 6 * max_active:
            levels[level] = dict(sorted(table.items(), key=lambda item: len(item[1]))[:3 * max_active])

    for move in _atoms(cube):
        action = projected(geometry.permutation(move))
        if action != identity:
            level = max(i for i, target in enumerate(action) if target != i)
            add_generator(level, action, (move,))

    original = [{int(slot): (tuple(action), tuple(Move(*move) for move in word))
                 for slot, (action, word) in row.items()} for row in rows]
    for level, row in enumerate(original):
        for action, word in row.values():
            if 0 < len(word) <= max_word:
                add_generator(level, action, word)

    rebuilt = [dict(row) for row in original]
    for pivot in range(len(points) - 1, -1, -1):
        row = rebuilt[pivot]
        if len(row) <= 1:
            continue
        active = [(action, word) for level in range(pivot + 1) for action, word in levels[level].items()
                  if any(action[slot] != slot for slot in row)]
        active.sort(key=lambda item: len(item[1]))
        active = active[:max_active]
        for slot, (_, action, word) in _short_transversals(pivot, identity, active).items():
            word = simplify(word, order)
            if len(word) < len(row[slot][1]):
                row[slot] = action, word

        returning = {slot: (inverse(action), inverse_word(word, order))
                     for slot, (action, word) in row.items()}
        for slot, (outward, prefix) in row.items():
            for action, word in active:
                inward, suffix = returning[action[slot]]
                if len(prefix) + len(word) + len(suffix) > 2 * max_word:
                    continue
                # Visit the slot, apply a generator, then return the pivot.
                # The closed walk supplies an action for a deeper stabilizer.
                combined = tuple(inward[action[point]] for point in outward)
                level = next((i for i in range(pivot - 1, -1, -1) if combined[i] != i), None)
                if level is None:
                    continue
                word = simplify(prefix + word + suffix, order)
                if len(word) <= max_word:
                    add_generator(level, combined, word)

    result = []
    for pivot, (previous, row) in enumerate(zip(original, rebuilt)):
        if row.keys() != previous.keys():
            raise ValueError('Prism stabilizer row lost a reachable slot')
        entries = {}
        for slot, (action, word) in row.items():
            if (projected(apply_word(geometry, word)) != action or action[pivot] != slot
                    or action[pivot + 1:] != identity[pivot + 1:]):
                raise ValueError('Prism stabilizer word does not realize its declared action')
            entries[str(slot)] = [list(action), [[move.axis, move.layer, move.amount] for move in word]]
        result.append(entries)
    return result


def build_cycles(cube, points, targets):
    """Prepared orbit macros, solved hardest first with the rest protected.

    A long isolating commutator becomes short once the solved core is protected
    and the still-unsolved orbits may be disturbed. The cycles are stored in the
    order the solver applies them, so each later macro was built to leave the
    already-solved orbits fixed.
    """
    g = cube.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    baseline = primitives(cube, targets, use_prepared=False, deep=True)
    if not any(len(baseline[i][0]) > 8 for i in baseline):
        return baseline
    order = sorted(targets, key=lambda i: (-len(baseline[i][0]), i))
    guarded = set(points)
    protected = {}
    for index in order:
        protected[index] = set(guarded)
        guarded.update(s for p in orbits[index] for s in g.pieces[p])
    ordered = {i: targets[i] for i in order}
    try:
        staged = primitives(cube, ordered, use_prepared=False, deep=True,
                            protected=protected)
    except ValueError:
        return baseline
    if _macro_cost(staged) < _macro_cost(baseline):
        return {i: staged[i] for i in order}
    return baseline


def build():
    records = {}
    for kind in ('war_drum', 'pentahedron'):
        for n in (2, 3, 4, 5):
            cube = PolyhedralPuzzle(kind, n)
            g = cube.geometry
            points = core_points(cube)
            point_index = {s: i for i, s in enumerate(points)}
            def core_permutation(move):
                full = g.permutation(move)
                return tuple(point_index[full[s]] for s in points)
            core = SimpleNamespace(spec=g.spec, stickers=points, permutation=core_permutation)
            chain = StabilizerChain(cube, points=points)
            rows = []
            for row in chain.trans:
                entries = {}
                for destination, (permutation, word) in row.items():
                    moves = simplify(word.flatten(g.spec.turn_order), g.spec.turn_order)
                    moves = compact(core, moves)
                    # A producer integrity guard prevents corrupt words shipping.
                    full = apply_word(g, moves)
                    if tuple(point_index[full[s]] for s in points) != permutation:
                        raise ValueError('Stabilizer asset word mismatch')
                    entries[str(destination)] = [list(permutation),
                        [[m.axis, m.layer, m.amount] for m in moves]]
                rows.append(entries)
            if kind == 'pentahedron' and n in (4, 5):
                rows = shorten_prism_rows(cube, points, rows)
            targets = {i: orbit for i, orbit in enumerate(piece_orbits(kind, n))
                       if kind == 'war_drum' and len(orbit) > 6
                       and len(g.pieces[orbit[0]]) < 3}
            if not targets:
                cycles = {}
            else:
                cycles = build_cycles(cube, points, targets)
            records[f'{kind}:{n}'] = {'geometry': geometry_key(g),
                'points': list(points), 'rows': rows,
                'cycles': {str(i): {'word': [[m.axis, m.layer, m.amount] for m in word],
                                    'base': list(base)}
                           for i, (word, base) in cycles.items()}}
            print('Prepared', kind, n, 'stickers', len(g.stickers), flush=True)
    add_full_drum_chains(records)
    save(records)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extend-existing', action='store_true')
    args = parser.parse_args()
    if args.extend_existing:
        records = json.loads(zlib.decompress(ASSET.read_bytes()))
        add_full_drum_chains(records)
        save(records)
    else:
        build()
