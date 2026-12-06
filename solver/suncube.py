"""Observed-state solving on the independent suncube material profile."""
from functools import lru_cache
from heapq import heappop,heappush

import numpy as np

from cube.polyhedral import Move
from cube.suncube import SunCube
from cube.suncube_aligned import AlignedSunCube,generators,source_key,expand,observed_colors
from solver.rigid_colours import MaterialSolver
from solver.polyhedral import apply_word,inverse_word


@lru_cache(maxsize=1)
def _paired_exchanges():
    """A short quotient relation exchanges two pairs on each of two leaf orbits."""
    cube=AlignedSunCube()
    geometry=cube.geometry
    root=tuple(Move(a) for a in (0,1,0,6)*3)
    effect=apply_word(geometry,root)
    identity=np.arange(len(cube.colors))
    active={i for i,j in enumerate(effect) if i!=j}
    leaves=_profile.data()['leaf_stages']
    first=set(leaves[0]['slots'])
    allowed={s for row in leaves for s in row['slots']}
    if not active<=allowed or len(active&first)!=4 or len(active)!=8:
        raise ValueError('SunCube paired exchange changes protected material')
    full=np.asarray([geometry.permutation(m) for m in cube.moves()],dtype=np.uint8)
    inverses=np.argsort(full,axis=1)
    costs=[len(expand((m,))) for m in cube.moves()]
    moves=tuple(cube.moves())
    current=bytes(effect)
    paths={current:(0,())}
    queue=[(0,current)]
    while queue:
        cost,key=heappop(queue)
        if cost!=paths[key][0]:
            continue
        action=np.frombuffer(key,dtype=np.uint8)
        permutations=np.take_along_axis(full,action[inverses],axis=1)
        for index,other in enumerate(permutations):
            length=cost+costs[index]
            if length>4:
                continue
            target=other.tobytes()
            if target not in paths or length<paths[target][0]:
                paths[target]=(length,paths[key][1]+(moves[index],))
                heappush(queue,(length,target))
    destinations=[]
    pulls=[]
    words=[]
    weights=[]
    for action,(_,setup) in paths.items():
        perm=np.frombuffer(action,dtype=np.uint8)
        dst=np.flatnonzero(perm!=identity)
        destinations.append(dst)
        pulls.append(np.argsort(perm)[dst])
        words.append(inverse_word(setup,2)+root+setup)
        weights.append([5 if slot in first else 1 for slot in dst])
    return np.asarray(destinations),np.asarray(pulls),np.asarray(weights),tuple(words)


def _prepare_sun_leaves(cube,slots,guard):
    if tuple(_profile.data()['leaf_stages'][0]['slots'])!=slots:
        return ()
    destinations,pulls,weights,words=_paired_exchanges()
    goal=np.asarray([s.face for s in cube.geometry.stickers])[destinations]
    costs=np.fromiter((len(expand(word)) for word in words),dtype=np.int32)
    state=np.asarray(cube.colors)
    result=[]
    for _ in range(12):
        guard()
        before=state[destinations]==goal
        after=state[pulls]==goal
        gain=np.sum((after.astype(np.int8)-before)*weights,axis=1)
        idx=int(np.argmax(gain/costs))
        if gain[idx]<4:
            break
        result.extend(words[idx])
        state[destinations[idx]]=state[pulls[idx]]
    return tuple(result)

_profile=MaterialSolver(SunCube,AlignedSunCube,generators,source_key,expand,observed_colors,
                        'suncube_colour_group.bin',physical_leaf_costs=True,short_routes=True)
_profile.leaf_preparation = _prepare_sun_leaves


def _improve_sun_leaves(cube, guard):
    from solver.edge_exchanges import improve_leaves, prepared_exchanges

    stages = _profile.data()['leaf_stages']
    priorities = [0] * len(cube.colors)
    for stage, weight in zip(stages, (10, 3, 3, 3)):
        for slot in stage['slots']:
            priorities[slot] = weight
    slots = tuple(i for i, weight in enumerate(priorities) if weight)
    exchanges = prepared_exchanges(AlignedSunCube, expand, slots, triplets=True)
    return improve_leaves(cube.colors, [s.face for s in cube.geometry.stickers],
                          exchanges, guard, priorities, minimum=6)


@lru_cache(maxsize=1)
def _short_inner_cycles():
    from solver.edge_exchanges import prepared_exchanges

    cube = AlignedSunCube()
    geometry = cube.geometry
    stages = _profile.data()['leaf_stages']
    slots = tuple(sorted(i for stage in stages for i in stage['slots']))
    target = tuple(stages[0]['slots'])
    identity = np.arange(len(cube.colors), dtype=np.intp)
    outside = np.setdiff1d(identity, target)
    atoms = tuple(move for move in cube.moves() if len(expand((move,))) == 1)
    actions = np.asarray([geometry.permutation(move) for move in atoms], dtype=np.intp)
    _, _, prices, exchanges = prepared_exchanges(AlignedSunCube, expand, slots, triplets=True)
    roots = {}
    for price, word in zip(prices, exchanges):
        if price > 16:
            break
        action = np.asarray(apply_word(geometry, word), dtype=np.intp)
        inverse = np.argsort(action)
        commutators = actions[np.arange(len(atoms))[:, None], inverse[actions[:, action]]]
        isolated = np.flatnonzero(np.all(commutators[:, outside] == outside, axis=1) &
                                  (np.count_nonzero(commutators != identity, axis=1) == 3))
        for index in isolated:
            effect = commutators[index]
            a = int(np.flatnonzero(effect != identity)[0])
            b, c = int(effect[a]), int(effect[effect[a]])
            corner = atoms[index]
            formula = word + (corner,) + inverse_word(word, 2) + (corner,)
            key = tuple(geometry.stickers[s].piece for s in (a, b, c))
            cost = len(expand(formula))
            if key not in roots or cost < roots[key][0]:
                roots[key] = cost, formula
    return tuple((cycle, word) for cycle, (cost, word) in roots.items() if cost <= 32)


def _extra_sun_roots(slots, guard):
    if slots != tuple(_profile.data()['leaf_stages'][0]['slots']):
        return ()
    guard()
    return _short_inner_cycles()


_profile.leaf_improvement = _improve_sun_leaves
_profile.extra_leaf_roots = _extra_sun_roots
_profile.deeper_routes = True
ASSET=_profile.asset
prepared=_profile.prepared
local_patterns=_profile.local_patterns
validate=_profile.validate
solve_colours=_profile.solve_colours
solve=_profile.solve
