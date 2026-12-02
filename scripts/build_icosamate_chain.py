"""Build the complete labelled action for the two-layer Icosamate."""
import json
from pathlib import Path
import sys
import zlib

from sympy.combinatorics import Permutation, PermutationGroup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cube.polyhedral import Move, PolyhedralPuzzle
from solver.lattice_data import geometry_key
from solver.polyhedral import apply_word, inverse_word, piece_orbits, simplify
from solver.polyhedral_optimize import _atoms
from tools.weighted_group_builder import build
from tools.shorten_stabilizer_rows import shorten_rows


def build_chain(cube, pool, base, *, interleaved=False):
    geometry = cube.geometry
    group = PermutationGroup([Permutation(p) for p in pool])
    group._schreier_sims(base=base)
    if group.base != base:
        raise ValueError('Icosamate base does not determine every sticker')
    options = dict(limit=240, preserve_group=True, bucket_limit=120) if interleaved else dict(limit=160)
    rows = build(pool, base, group.basic_orbits, [], lambda w: simplify(w, 5),
                 lambda w: inverse_word(w, 5), **options)
    for row in rows:
        for entry in row.values():
            entry['word'] = [(m.axis, m.layer, m.amount) for m in entry['word']]
    shorten_rows(cube, base, rows)
    encoded = []
    for level, (pivot, row) in enumerate(zip(base, rows)):
        words = {}
        for slot, entry in row.items():
            word = tuple(Move(*m) for m in entry['word'])
            action = apply_word(geometry, word)
            if (action != entry['permutation'] or action[pivot] != int(slot)
                    or any(action[i] != i for i in base[:level])):
                raise ValueError('Invalid Icosamate transversal')
            words[slot] = [[m.axis, m.layer, m.amount] for m in word]
        encoded.append((pivot, words))
    return encoded


def main():
    from itertools import zip_longest

    cube = PolyhedralPuzzle('icosahedron', 2)
    geometry = cube.geometry
    pool = {geometry.permutation(m): (m,) for m in _atoms(cube)}
    # One oriented sticker determines the placement of each rigid piece.
    groups = [[geometry.pieces[p][0] for p in orbit] for orbit in piece_orbits('icosahedron', 2)]
    grouped = [slot for group in groups for slot in group]
    interleaved = [slot for pair in zip_longest(*groups) for slot in pair if slot is not None]
    record = dict(geometry=geometry_key(geometry),
                  chains=[build_chain(cube, pool, grouped),
                          build_chain(cube, pool, interleaved, interleaved=True)])
    path = ROOT / 'solver/data/icosamate_chain.bin'
    path.write_bytes(zlib.compress(json.dumps(record, separators=(',', ':')).encode(), 9))


if __name__ == '__main__':
    main()
