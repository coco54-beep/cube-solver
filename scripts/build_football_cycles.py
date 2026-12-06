"""Generate state-independent Tuttminx cycles and edge flip relations."""
from pathlib import Path
from functools import lru_cache
import json
import math
import sys
import zlib
import argparse

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from cube.polyhedral import PolyhedralPuzzle, Move
from solver.football import EdgePositions, edge_orbit, edge_units
from solver.icosahedron import orientation_vector, independent_relation
from solver.polyhedral import (piece_orbits, apply_word, compose, inverse,
                              inverse_word, simplify)
from solver.polyhedral_reduction import primitives, Transports
from solver.lattice_data import geometry_key
from solver.nxn_orbits import three_cycles
from solver.polyhedral_optimize import _atoms


ASSET = ROOT / 'solver' / 'data' / 'football_cycles.bin'


def encoded(word):
    return [[m.axis,m.layer,m.amount] for m in word]


def shorten_schedule(cube, record):
    """Find a cheaper order of guarded one-turn and commutator cycles."""
    g = cube.geometry
    order = g.spec.turn_order
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    indices = tuple(record['order'])
    slots = [np.asarray([s for p in orbits[i] for s in g.pieces[p]]) for i in indices]
    reps = [np.asarray([g.pieces[p][0] for p in orbits[i]]) for i in indices]
    core = np.asarray([s for i, orbit in enumerate(orbits) if i not in indices
                       for p in orbit for s in g.pieces[p]])
    owner = np.asarray([s.piece for s in g.stickers])
    bits = 1 << np.arange(len(indices))
    banks = [{} for _ in indices]
    atoms = _atoms(cube)
    actions = np.asarray([g.permutation(move) for move in atoms])
    inverse_actions = np.argsort(actions, axis=1)
    rows = np.arange(len(atoms))[:, None]

    def inspect(permutations, formula):
        candidates = np.flatnonzero(np.all(permutations[:, core] == core, axis=1))
        if not len(candidates):
            return
        batch = permutations[candidates]
        support = np.stack([np.count_nonzero(batch[:, s] != s, axis=1) for s in slots], axis=1)
        touched = (support > 0) @ bits
        for i, markers in enumerate(reps):
            matches = np.flatnonzero(np.count_nonzero(owner[batch[:, markers]] != owner[markers], axis=1) == 3)
            for j in matches:
                action = batch[j]
                moved = slots[i][action[slots[i]] != slots[i]]
                if len(set(owner[moved])) != 3 or np.any(action[action[action[moved]]] != moved):
                    continue
                first = int(min(owner[moved]))
                second = int(owner[action[g.pieces[first][0]]])
                third = int(owner[action[g.pieces[second][0]]])
                base = first, second, third
                if len(set(base)) != 3 or owner[action[g.pieces[third][0]]] != first:
                    continue
                word = simplify(formula(int(candidates[j])), order)
                mask = int(touched[j] ^ bits[i])
                collateral = int(sum(support[j]) - support[j, i])
                cost = len(word), collateral
                previous = banks[i].get(mask)
                if previous is None or cost < previous[0]:
                    banks[i][mask] = cost, word, base

    for index in indices:
        word = tuple(Move(*m) for m in record['cycles'][str(index)]['word'])
        inspect(np.asarray([apply_word(g, word)]), lambda _: word)
    inspect(actions, lambda j: (atoms[j],))
    for i, action in enumerate(actions):
        after_pair = actions[:, action]
        commutator = inverse_actions[rows, inverse_actions[i, after_pair]]
        prepare = atoms[i]
        undo = prepare.inverse(order)
        inspect(commutator, lambda j: (prepare, atoms[j], undo, atoms[j].inverse(order)))

    @lru_cache(maxsize=None)
    def plan(done):
        if done == (1 << len(indices)) - 1:
            return (0, 0), ()
        best = (float('inf'), float('inf')), ()
        for i in range(len(indices)):
            bit = 1 << i
            if done & bit:
                continue
            for mask, (cost, word, base) in banks[i].items():
                if done & mask:
                    continue
                remaining, tail = plan(done | bit)
                total = cost[0] + remaining[0], cost[1] + remaining[1]
                if total < best[0]:
                    best = total, ((i, word, base),) + tail
        return best

    best, stages = plan(0)
    old_cost = sum(len(row['word']) for row in record['cycles'].values())
    if best[0] >= old_cost:
        return record
    fixed = set(map(int, core))
    cycles = {}
    for i, word, base in stages:
        action = apply_word(g, word)
        moved = {s for s in slots[i] if action[s] != s}
        if (any(action[s] != s for s in fixed)
                or moved != {s for p in base for s in g.pieces[p]}
                or any(action[action[action[s]]] != s for s in moved)
                or any({action[s] for s in g.pieces[a]} != set(g.pieces[b])
                       for a, b in zip(base, base[1:] + base[:1]))):
            raise ValueError('The shorter football schedule leaves its certified orbits')
        cycles[str(indices[i])] = {'word': encoded(word), 'base': list(base)}
        fixed.update(map(int, slots[i]))
    print('Cycle budget', cube.n, old_cost, '->', best[0], flush=True)
    alternate = {'order': [indices[i] for i, _, _ in stages], 'cycles': cycles}
    return {**record, 'alternate_schedule': alternate}


def flip_relations(cube,model,cycle):
    g=cube.geometry
    points,units=edge_units(cube)
    ids={s:i for i,s in enumerate(points)}
    atoms=cube.moves()
    maps={m:tuple(ids[g.permutation(m)[s]] for s in points) for m in atoms}
    identity=tuple(range(len(points)))
    basis={}
    relations=[]
    queue=[]
    def add(p,word):
        vector=orientation_vector(p,units)[2]
        if sum(vector)%2:
            raise ValueError('A Tuttminx relation violates the even edge-flip constraint')
        if independent_relation(vector,basis,2):
            relations.append({'vector':list(vector),'word':encoded(simplify(word,15))})
            queue.append((p,word))
            print('FLIP RANK',len(relations),29,flush=True)
    word,base=cycle
    full=apply_word(g,word*3)
    add(tuple(ids[full[s]] for s in points),word*3)
    for a in atoms:
        for b in atoms:
            if a.axis==b.axis or len(relations)==29:
                continue
            word=(a,b,a.inverse(15),b.inverse(15))
            p=compose(compose(compose(maps[a],maps[b]),inverse(maps[a])),inverse(maps[b]))
            projected=apply_word(model.geometry,word)
            seen=set(); lengths=[]
            for start in range(len(projected)):
                if start in seen:
                    continue
                j=start; length=0
                while j not in seen:
                    seen.add(j); length+=1; j=projected[j]
                lengths.append(length)
            power=math.lcm(*lengths)
            if power>60:
                continue
            powered=identity
            for _ in range(power):
                powered=compose(powered,p)
            add(powered,word*power)
    transports=Transports(model,tuple(range(len(model.originals))),base)
    for atom in atoms:
        if len(relations)==29:
            break
        projected=model.geometry.permutation(atom)
        word=[atom]
        destination=[None]*len(projected)
        for home,position in enumerate(projected):
            destination[position]=home
        for target in three_cycles(destination):
            path=transports.path(target)
            correction=inverse_word(path,15)+cycle[0]+path
            projected=compose(projected,apply_word(model.geometry,correction))
            word.extend(correction)
        if projected!=tuple(range(len(projected))):
            raise ValueError('Tuttminx edge position relation is not closed')
        full=apply_word(g,word)
        add(tuple(ids[full[s]] for s in points),tuple(word))
    cursor=0
    while cursor<len(queue) and len(relations)<29:
        p,word=queue[cursor]; cursor+=1
        for atom in atoms:
            conjugated=compose(compose(maps[atom],p),inverse(maps[atom]))
            add(conjugated,(atom,)+word+(atom.inverse(15),))
            if len(relations)==29:
                break
    if len(relations)!=29:
        raise ValueError('Tuttminx edge flip relations do not span the even-flip kernel')
    return relations


def build(orders=(3,5), path=ASSET):
    records=json.loads(zlib.decompress(path.read_bytes())) if path.exists() else {}
    records={key:record for key,record in records.items() if key in ('3','5')}
    for order in orders:
        cube=PolyhedralPuzzle('football',order)
        g=cube.geometry
        orbits=piece_orbits('football',order)
        targets={i:o for i,o in enumerate(orbits) if len(o)==60}
        print('Preparing Tuttminx',order,len(targets),'orbits',flush=True)
        # Rank the orbits by how hard they are to isolate on their own. The
        # hardest go first, while almost nothing is solved yet, so their macros
        # may be short and disturb the still-unsolved orbits. Because piece
        # orbits are invariant under every turn, a macro that fixes the union
        # of already-solved orbits survives conjugation by any setup.
        baseline=primitives(cube,targets)
        solve_order=sorted(targets,key=lambda i:-len(baseline[i][0]))
        protected={}
        guarded=set()
        if edge_orbit(cube) is not None:
            # The core edge orbit is positioned and flipped before the rest.
            guarded.update(edge_units(cube)[0])
        for index in solve_order:
            protected[index]=set(guarded)
            guarded.update(s for p in targets[index] for s in g.pieces[p])
        cycles=primitives(cube,targets,protected=protected)
        for index,(word,base) in cycles.items():
            print('CYCLE',order,index,len(word),flush=True)
        record={'geometry':geometry_key(g),
                'order':solve_order,
                'cycles':{str(i):{'word':encoded(w),'base':list(b)} for i,(w,b) in cycles.items()}}
        if edge_orbit(cube) is not None:
            model=EdgePositions(cube)
            cycle=primitives(model,{0:tuple(range(len(model.originals)))},anchor_axis=12)[0]
            record['edge_cycle']={'word':encoded(cycle[0]),
                                  'base':[model.originals[p] for p in cycle[1]]}
            record['edge_flips']=flip_relations(cube,model,cycle)
        records[str(order)]=shorten_schedule(cube, record)
        temporary=path.with_suffix('.bin.tmp')
        temporary.write_bytes(zlib.compress(json.dumps(records,separators=(',',':')).encode('utf-8'),9))
        temporary.replace(path)
        print('Saved',order,path,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--orders',type=int,nargs='+',choices=(3,5),default=(3,5))
    parser.add_argument('--reschedule-existing', action='store_true')
    parser.add_argument('--output', type=Path, default=ASSET)
    args = parser.parse_args()
    if args.reschedule_existing:
        records = json.loads(zlib.decompress(ASSET.read_bytes()))
        for order in args.orders:
            cube = PolyhedralPuzzle('football', order)
            record = records[str(order)]
            if record['geometry'] != geometry_key(cube.geometry):
                raise ValueError('Football table does not match its geometry')
            records[str(order)] = shorten_schedule(cube, record)
        args.output.write_bytes(zlib.compress(json.dumps(records, separators=(',', ':')).encode(), 9))
    else:
        build(args.orders, args.output)
