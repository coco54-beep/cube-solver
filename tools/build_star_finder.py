"""Discover original staged cycles on Star Finder's actual panel actions."""
import argparse
import json
from pathlib import Path
import sys
import zlib
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cube.polyhedral import PolyhedralPuzzle,Move
from solver.polyhedral import piece_orbits,apply_word,inverse_word,simplify
from solver.polyhedral_cycle_symmetry import _turn_rotations
from solver.polyhedral_optimize import _atoms
from solver.polyhedral_reduction import Transports
from solver.lattice_data import geometry_key
from tools.build_rex_cycles import discover,flip_pair


def centre_cycles(cube, data):
    """Find additional guarded centre cycles and store one formula per symmetry class."""
    g = cube.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    stages = tuple(data['order'])
    centres = [i for i in stages if len(g.pieces[orbits[i][0]]) == 1]
    owner = np.array([sticker.piece for sticker in g.stickers])
    identity = np.arange(len(owner), dtype=np.uint16)
    atoms = tuple((move,) for move in _atoms(cube))
    native = np.asarray([g.permutation(word[0]) for word in atoms], dtype=np.uint16)
    native_inverse = np.argsort(native, axis=1).astype(np.uint16)
    commutators = {}

    def commutator(a, b):
        return a + b + inverse_word(a, 3) + inverse_word(b, 3)

    for p, a in zip(native, atoms):
        actions = np.take_along_axis(native_inverse, np.argsort(p)[native[:, p]], axis=1)
        for action, b in zip(actions, atoms):
            if np.any(action != identity):
                commutators.setdefault(action.tobytes(), commutator(a, b))
    comm_words = tuple(commutators.values())
    comm_actions = np.asarray([np.frombuffer(key, dtype=np.uint16) for key in commutators])

    def discover_cycles(index, left_actions, left_words, right_actions, right_words, limit):
        earlier = stages[:stages.index(index)]
        guard = np.asarray([s for i in earlier for p in orbits[i] for s in g.pieces[p]])
        slots = np.asarray([g.pieces[p][0] for p in orbits[index]])
        result = {}
        right_inverse = np.argsort(right_actions, axis=1)
        for p, a in zip(left_actions, left_words):
            compatible = np.flatnonzero(np.all(right_actions[:, p[guard]] == p[right_actions[:, guard]], axis=1))
            after = np.argsort(p)[right_actions[compatible][:, p]]
            actions = np.take_along_axis(right_inverse[compatible], after, axis=1)
            for j in np.flatnonzero(np.count_nonzero(actions[:, slots] != slots, axis=1) == 3):
                action = actions[j]
                moved = slots[action[slots] != slots]
                if np.any(action[action[action[moved]]] != moved):
                    continue
                first = moved[0]
                triple = tuple(map(int, owner[[first, action[first], action[action[first]]]]))
                word = simplify(commutator(a, right_words[compatible[j]]), 3)
                old = result.get(triple)
                if len(word) <= limit and (old is None or len(word) < len(old)):
                    result[triple] = word
        return result

    main, last = centres
    main_words = discover_cycles(main, comm_actions, comm_words, comm_actions, comm_words,
                                 len(data['cycles'][str(main)]['word']))
    main_actions = np.asarray([apply_word(g, word) for word in main_words.values()])
    last_words = discover_cycles(last, main_actions, tuple(main_words.values()), native, atoms,
                                 len(data['cycles'][str(last)]['word']))
    rotations = tuple(pieces for _, pieces in _turn_rotations(cube.puzzle_kind, cube.n))
    encoded = {}
    for index, cycles in ((main, main_words), (last, last_words)):
        shortest = min(map(len, cycles.values()))
        seen = set()
        rows = []
        for base, word in cycles.items():
            support = tuple(sorted(base))
            if len(word) != shortest or support in seen:
                continue
            rows.append({'base': base, 'word': [(m.axis, m.layer, m.amount) for m in word]})
            seen.add(support)
            seen.update(tuple(sorted(pieces[p] for p in base)) for pieces in rotations)
        encoded[str(index)] = rows
        print('Centre cycle roots', index, 'length', shortest, 'representatives', len(rows), flush=True)
    return encoded


def run():
    kind='kairis_star_finder';cube=PolyhedralPuzzle(kind,3);g=cube.geometry
    data=discover(kind);orbits=piece_orbits(kind,3);coverage={}
    for i in data['order']:
        orbit=orbits[i];base=tuple(data['cycles'][str(i)]['base'])
        transport=Transports(cube,orbit,base,both_directions=True)
        while transport._expand():pass
        count=int((transport.parents>=0).sum());expected=len(orbit)*(len(orbit)-1)*(len(orbit)-2)//3
        if count!=expected:raise ValueError('Star Finder lacks full triple coverage')
        coverage[str(i)]=count;print('verified',i,count,flush=True)
    edge=next(i for i,o in enumerate(orbits) if len(o)==30)
    word=tuple(Move(*m) for m in data['cycles'][str(edge)]['word'])
    data.update(version=1,geometry=geometry_key(g),coverage=coverage,edge_orbit=edge,
                edge_flip=flip_pair(cube,orbits[edge],word))
    save(cube, data, Path('solver/data/kairis_star_finder_cycles.bin'))


def save(cube, data, path):
    if data['geometry'] != geometry_key(cube.geometry):
        raise ValueError('Star Finder table does not match its geometry')
    data['centre_cycles'] = centre_cycles(cube, data)
    path.write_bytes(zlib.compress(json.dumps(data,separators=(',',':')).encode(),9))
    print('SAVED',path,path.stat().st_size,flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extend-existing', action='store_true')
    args = parser.parse_args()
    if args.extend_existing:
        path = Path('solver/data/kairis_star_finder_cycles.bin')
        data = json.loads(zlib.decompress(path.read_bytes()))
        save(PolyhedralPuzzle('kairis_star_finder', 3), data, path)
    else:
        run()
