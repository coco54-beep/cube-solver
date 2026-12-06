"""Shortest solutions for both regular edge-turn tetrahedra."""
from functools import lru_cache
from itertools import permutations
import json
from pathlib import Path
import zlib

import numpy as np

from cube.polyhedral import PolyhedralPuzzle
from solver.lattice_data import geometry_key
from solver.polyhedral import _parity, identify, inverse, piece_orbits


@lru_cache(maxsize=2)
def prepared(kind='petal_tetrahedron'):
    if kind not in ('petal_tetrahedron', 'petal_tetrahedron_nocentre'):
        raise ValueError('Unsupported edge-turn tetrahedron variant')
    path = Path(__file__).parent / 'data' / (kind + '_chain.bin')
    return json.loads(zlib.decompress(path.read_bytes()))


@lru_cache(maxsize=2)
def _coordinates(kind):
    cube=PolyhedralPuzzle(kind,3)
    g=cube.geometry
    moves=tuple(cube.moves())
    petal_slots=tuple(tuple(g.pieces[p][0] for p in orbit) for orbit in piece_orbits(kind,3)
                     if len(orbit)==4)
    caps=tuple(slots for slots in g.pieces if len(slots)==2)
    states=tuple(tuple(p for p in permutations(range(4)) if _parity(p)==sign)
                 for sign in (0,1))
    ranks={p:i for group in states for i,p in enumerate(group)}
    shifts=[]
    toggles=[]
    signs=[0]*len(petal_slots)
    for move in moves:
        action=g.inverse_permutation(move)
        mask=sum((action[slots[0]]==slots[1])<<i for i,slots in enumerate(caps))
        if mask.bit_count()!=1 or mask in toggles:
            raise ValueError('Tetrahedron cap flips do not distinguish its generators')
        toggles.append(mask)
        tables=[]
        for orbit,slots in enumerate(petal_slots):
            pullback=tuple(slots.index(action[s]) for s in slots)
            if _parity(pullback):
                signs[orbit]|=mask
            tables.append([[ranks[tuple(p[i] for i in pullback)] for p in group] for group in states])
        shifts.append(tables)
    # Each petal orbit's sign is determined by the independent cap flips.
    phase=np.asarray([[(mask&sign).bit_count()%2 for mask in range(1<<len(caps))]
                      for sign in signs],dtype=np.int32)
    return moves,petal_slots,caps,ranks,np.asarray(shifts,dtype=np.int32),tuple(toggles),phase


def _next(state, tables, mask, cap_count, phase):
    caps=state & ((1<<cap_count)-1)
    result=caps ^ mask
    state=state>>cap_count
    stride=1<<cap_count
    for table,sign in zip(tables,phase):
        result=result+stride*table[sign[caps],state%12]
        state=state//12
        stride*=12
    return result


@lru_cache(maxsize=2)
def _optimal_table(kind):
    _,petals,caps,_,actions,masks,phase=_coordinates(kind)
    size=(1<<len(caps))*12**len(petals)
    routes=np.full(size,255,dtype=np.uint8)
    routes[0]=254
    frontier=np.zeros(1,dtype=np.int32)
    while len(frontier):
        children=[]
        for index,(action,mask) in enumerate(zip(actions,masks)):
            target=_next(frontier,action,mask,len(caps),phase)
            target=target[routes[target]==255]
            routes[target]=index
            children.append(target)
        frontier=np.concatenate(children)
    if np.count_nonzero(routes!=255)!=size:
        raise ValueError('Tetrahedron coordinates do not cover the certified group')
    return routes


def solve_petal_tetrahedron(cube, cancel=None, progress=None):
    if cancel and cancel():
        raise InterruptedError()
    record = prepared(cube.puzzle_kind)
    if record['geometry'] != geometry_key(cube.geometry):
        raise ValueError('Petal tetrahedron solver data do not match its geometry')
    labels=inverse(identify(cube))
    moves,petals,caps,ranks,actions,masks,phase=_coordinates(cube.puzzle_kind)
    cap_state=sum((labels[a]==b)<<i for i,(a,b) in enumerate(caps))
    state=cap_state
    stride=1<<len(caps)
    for slots,sign in zip(petals,phase):
        permutation=tuple(slots.index(labels[s]) for s in slots)
        if permutation not in ranks or _parity(permutation)!=sign[cap_state]:
            raise ValueError('The entered pieces violate the tetrahedron turn constraints')
        state+=stride*ranks[permutation]
        stride*=12
    if not state:
        return ()
    routes=_optimal_table(cube.puzzle_kind)
    solution=[]
    while state:
        if cancel and cancel():
            raise InterruptedError()
        index=int(routes[state])
        if index==255:
            raise ValueError('The entered pieces violate the tetrahedron turn constraints')
        solution.append(moves[index])
        state=int(_next(state,actions[index],masks[index],len(caps),phase))
    check = cube.entered()
    for move in solution:
        if cancel and cancel():
            raise InterruptedError()
        check.apply_move(move)
    if not check.is_solved():
        raise ValueError('Petal tetrahedron solution replay failed')
    if progress:
        progress(1,1)
    return tuple(solution)
