"""Prepare isolated three-cycles for Master Brilic's three sixty-piece orbits."""
import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys
import zlib

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cube.polyhedral import Move, PolyhedralPuzzle
from solver.master_brilic import checked_cycle
from solver.polyhedral import piece_orbits,apply_word,inverse_word,simplify
from solver.polyhedral_cycle_symmetry import _slot_rotations
from solver.polyhedral_optimize import _atoms
from solver.polyhedral_reduction import primitives
from solver.polyhedral_reduction import Transports
from solver.lattice_data import geometry_key

ASSET = Path('solver/data/master_brilic_cycles.bin')


def _record(word, base):
    return dict(base=tuple(base), word=[(m.axis, m.layer, m.amount) for m in word])


def _period(word):
    for size in range(1, len(word)):
        if len(word) % size == 0 and word[:size] * (len(word) // size) == word:
            return word[:size]
    return word


def _wing_formulas(cube, orbit, original):
    """Pair cycles with the same outside action to cancel their side effects."""
    g = cube.geometry
    order = g.spec.turn_order
    period = _period(original)
    if len(period) == len(original):
        return {}
    slots = np.asarray([s for p in orbit for s in g.pieces[p]])
    outside = np.setdiff1d(np.arange(len(g.stickers)), slots)
    piece_for_slot = np.asarray([sticker.piece for sticker in g.stickers])
    atoms = _atoms(cube)
    actions = [np.asarray(g.permutation(move)) for move in atoms]
    conjugations = list(zip(atoms, actions, map(np.argsort, actions)))
    axes = [tuple(range(len(g.spec.axes)))]
    axes.extend(axis_map for axis_map, _, _ in _slot_rotations(cube.puzzle_kind, cube.n))
    actions_to_words = {}

    def remember(permutation, word):
        key = permutation.tobytes()
        word = simplify(word, order)
        previous = actions_to_words.get(key)
        if previous is None or len(word) < len(previous[1]):
            actions_to_words[key] = permutation, word

    for axis_map in axes:
        rotated = tuple(Move(axis_map[m.axis], m.layer, m.amount) for m in period)
        for word in (rotated, inverse_word(rotated, order)):
            action = np.asarray(apply_word(g, word))
            remember(action, word)
            for move, step, reverse in conjugations:
                remember(step[action[reverse]], (move.inverse(order),) + word + (move,))

    by_outside = defaultdict(list)
    for permutation, word in actions_to_words.values():
        by_outside[permutation[outside].tobytes()].append((permutation, np.argsort(permutation), word))
    roots = {}
    for candidates in by_outside.values():
        for (p, _, word), (_, inverse, other) in combinations(candidates, 2):
            moved = slots[inverse[p[slots]] != slots]
            if len(moved) != 6 or len(set(piece_for_slot[moved])) != 3:
                continue
            action = inverse[p]
            first = int(min(piece_for_slot[moved]))
            second = int(piece_for_slot[action[g.pieces[first][0]]])
            third = int(piece_for_slot[action[g.pieces[second][0]]])
            if (len({first, second, third}) != 3
                    or np.any(action[action[action[moved]]] != moved)):
                continue
            trip = first, second, third
            formula = simplify(word + inverse_word(other, order), order)
            if trip not in roots or len(formula) < len(roots[trip]):
                roots[trip] = formula
    return roots


def shorten(data, cube, targets):
    if data.get('geometry') != geometry_key(cube.geometry) or data.get('version') != 1:
        raise ValueError('Brilic formula table does not match the current model')
    if 'staged' in data:
        return data
    g = cube.geometry
    cycles = data['cycles']
    original, _ = checked_cycle(g, targets[1], cycles['1'])
    wings = _wing_formulas(cube, targets[1], original)
    wing_roots = sorted(wings, key=lambda trip: (len(wings[trip]), trip))
    if wing_roots and len(wings[wing_roots[0]]) < len(original):
        first = wing_roots[0]
        cycles['1'] = _record(wings[first], first)
        checked_cycle(g, targets[1], cycles['1'])
        # Include different relative triples in addition to the body's rotated
        # copies of the primary formula. Keep the on-device table bounded.
        selected = {first}
        frames = _slot_rotations(cube.puzzle_kind, cube.n)
        alternates = []

        def include_rotations(trip):
            for permutation in (tuple(range(len(g.pieces))), *(pieces for _, pieces, _ in frames)):
                moved = tuple(permutation[p] for p in trip)
                a, b, c = moved
                selected.add(min(moved, (b, c, a), (c, a, b)))
                selected.add(min((a, c, b), (c, b, a), (b, a, c)))

        include_rotations(first)
        for trip in wing_roots:
            if len(wings[trip]) != len(wings[first]) or len(alternates) == 64:
                break
            if trip in selected:
                continue
            include_rotations(trip)
            record = _record(wings[trip], trip)
            checked_cycle(g, targets[1], record)
            alternates.append(record)
    else:
        alternates = []

    centre, base = checked_cycle(g, targets[0], cycles['0'])
    period = _period(centre)
    action = apply_word(g, period)
    first = min(base)
    second = g.stickers[action[g.pieces[first][0]]].piece
    third = g.stickers[action[g.pieces[second][0]]].piece
    shorter = _record(period, (first, second, third))
    allowed = {s for index in (0, 3) for p in targets[index] for s in g.pieces[p]}
    checked_cycle(g, targets[0], shorter, set(range(len(g.stickers))) - allowed)
    data['staged'] = dict(order=[1, 0, 3], cycles={'0': shorter}, alternates={'1': alternates})
    return data


def run(output=ASSET, source=None):
    cube=PolyhedralPuzzle('master_brilic',3);g=cube.geometry
    targets={i:o for i,o in enumerate(piece_orbits(cube.puzzle_kind,3)) if len(o)==60}
    if source is not None:
        data = json.loads(zlib.decompress(source.read_bytes()))
        data = shorten(data, cube, targets)
        output.write_bytes(zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
        print('SAVED', output, 'wing', len(data['cycles']['1']['word']),
              'centre', len(data['staged']['cycles']['0']['word']), flush=True)
        return
    words=primitives(cube,targets,use_prepared=False,deep=True,
                     progress=lambda done,total:print('discovery',done,total,flush=True) if done%2048==0 else None)
    records={}
    for index,(word,base) in words.items():
        permutation=apply_word(g,word);orbit=set(targets[index])
        moved={p for p,slots in enumerate(g.pieces) if any(permutation[s]!=s for s in slots)}
        if moved!=set(base) or len(moved)!=3 or not moved<=orbit:
            raise ValueError('Master Brilic primitive is not isolated')
        for a,b in zip(base,base[1:]+base[:1]):
            if {permutation[s] for s in g.pieces[a]}!=set(g.pieces[b]):
                raise ValueError('Master Brilic primitive splits a piece')
        if any(permutation[permutation[permutation[s]]]!=s for s in range(len(g.stickers))):
            raise ValueError('Master Brilic primitive has an extra orientation action')
        records[str(index)]=dict(base=base,word=[(m.axis,m.layer,m.amount) for m in word])
        transport=Transports(cube,targets[index],base)
        while transport._expand():pass
        reachable=int((transport.parents>=0).sum())
        if reachable!=60*59*58//3:raise ValueError('Brilic does not transport every ordered three-cycle')
        print('verified',index,len(word),base,'triple coverage',reachable,flush=True)
    if set(map(int,records))!=set(targets):raise ValueError('Missing Master Brilic orbit')
    data = shorten(dict(version=1, geometry=geometry_key(g), cycles=records), cube, targets)
    output.write_bytes(zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    print('SAVED',output,output.stat().st_size,flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ASSET)
    parser.add_argument('--input', type=Path)
    args = parser.parse_args()
    run(args.output, args.input)
