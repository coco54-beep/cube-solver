"""Solve entered Flower Dodecahedron colours using regular edge half turns."""
from functools import lru_cache
import json
from pathlib import Path
import zlib

import numpy as np

from cube.polyhedral import Move
from solver.lattice_data import geometry_key
from solver.polyhedral import identify, piece_orbits, simplify, _parity
from solver.polyhedral_reduction import Transports, orbit_word


@lru_cache(maxsize=4)
def _assets(kind='blossom'):
    path = Path(__file__).parent / 'data' / (kind + '_cycles.bin')
    return json.loads(zlib.decompress(path.read_bytes()))


def solve_blossom(cube, cancel=None, progress=None):
    """Orient fixed-position edge caps, then independently reduce six orbits.

    Each prepared macro fixes every sticker outside its ten-petal orbit.
    The conjugating turns cancel too, including their edge-cap flips.
    """
    return _solve_edge_petals(cube, _assets(), cancel, progress)


@lru_cache(maxsize=1)
def _short_petal_macros():
    """Use the six-move no-centre macros for petals, centres last.

    The no-centre word cycles three petals and three centres. Petals solve
    first; the final ten-move centre macro fixes every petal again.
    """
    from cube.polyhedral import PolyhedralPuzzle
    full = PolyhedralPuzzle.solved('petal_icosahedron', 3)
    full.colors = [s.face for s in full.geometry.stickers]
    g = full.geometry
    orbits = piece_orbits('petal_icosahedron', 3)
    centre = max(range(len(orbits)), key=lambda i: len(orbits[i]))
    full_record = _assets('petal_icosahedron')
    short_record = _assets('petal_icosahedron_nocentre')
    macros = {}
    for key, macro in short_record['cycles'].items():
        work = full.clone()
        for move in macro['word']:
            work.apply_move(Move(*move))
        state = identify(work)
        changed = sorted({g.stickers[i].piece for i, (a, b) in
                          enumerate(zip(work.colors, full.colors)) if a != b})
        petals = [piece for piece in changed if piece not in set(orbits[centre])]
        if len(petals) != 3:
            raise ValueError('Petal short macro is not an isolated petal cycle')
        position = {piece: g.stickers[state[g.pieces[piece][0]]].piece
                    for piece in petals}
        first = petals[0]
        second = position[first]
        third = position[second]
        if position[third] != first:
            raise ValueError('Petal short macro has an unexpected cycle')
        index = next(i for i, orbit in enumerate(orbits)
                     if set(petals) <= set(orbit))
        macros[index] = (tuple(Move(*move) for move in macro['word']),
                         (first, second, third))
    record = full_record['cycles'][str(centre)]
    centre_macro = (tuple(Move(*move) for move in record['word']),
                    tuple(record['base']))
    return macros, centre, centre_macro


def _solve_petal_icosahedron_short(cube, cancel, progress):
    macros, centre, centre_macro = _short_petal_macros()
    orbits = piece_orbits('petal_icosahedron', 3)
    targets = {i: orbit for i, orbit in enumerate(orbits) if len(orbit) > 1}
    if set(macros) != set(targets) - {centre}:
        raise ValueError('Petal short macros do not cover every petal orbit')
    order = [index for index in targets if index != centre] + [centre]
    plan = [(targets[i],*(centre_macro if i == centre else macros[i])) for i in order]
    return _petal_routes(cube,plan,cancel,progress)


def solve_petal_icosahedron(cube, cancel=None, progress=None):
    """Solve six petal orbits, the movable centre orbit and edge-cap flips."""
    if cube.puzzle_kind == 'petal_icosahedron':
        try:
            return _solve_petal_icosahedron_short(cube, cancel, progress)
        except (ValueError, KeyError):
            pass
    return _solve_edge_petals(cube, _assets(cube.puzzle_kind), cancel, progress)


def _solve_edge_petals(cube, record, cancel, progress):
    if cancel and cancel():
        raise InterruptedError()
    g = cube.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    targets = {i: orbit for i, orbit in enumerate(orbits) if len(orbit) > 1}
    if record['geometry'] != geometry_key(g) or set(record['cycles']) != {
            str(i) for i in targets}:
        raise ValueError('The Blossom solver assets do not match this model')
    stages=[]
    for index,orbit in targets.items():
        macro=record['cycles'][str(index)]
        stages.append((orbit,tuple(Move(*m) for m in macro['word']),tuple(macro['base'])))
    return _petal_routes(cube,stages,cancel,progress)


def _cap_orders(cube,goal,cancel):
    """Reorder the necessary cap flips to reduce the petal permutation."""
    g=cube.geometry
    moves=[]
    for axis, layers in enumerate(g.layers):
        cap = next(piece for piece in layers[0] if len(g.pieces[piece]) == 2)
        a = g.pieces[cap][0]
        if cube.colors[a] != goal[a]:
            moves.append(Move(axis))
    original=tuple(moves)
    if len(moves)<3:
        return (original,)
    pullbacks=np.asarray([g.inverse_permutation(m) for m in moves],dtype=np.intp)
    beam=[(np.asarray(cube.colors,dtype=np.uint8),(),(1<<len(moves))-1)]
    for _ in moves:
        if cancel and cancel():
            raise InterruptedError()
        following={}
        for state,path,mask in beam:
            options=[i for i in range(len(moves)) if mask>>i&1]
            states=state[pullbacks[options]]
            for i,child,wrong in zip(options,states,np.count_nonzero(states!=goal,axis=1)):
                following.setdefault(child.tobytes(),(int(wrong),child,path+(moves[i],),mask^(1<<i)))
        beam=[(child,path,mask) for _,child,path,mask in
              sorted(following.values(),key=lambda row:row[0])[:12]]
    return tuple(dict.fromkeys((original,*(row[1] for row in beam[:3]))))


def _petal_routes(cube,stages,cancel,progress):
    from solver.polyhedral_reduction import costed_cycle_word
    from solver.polyhedral_cycle_symmetry import cycle_variants

    identify(cube)
    g=cube.geometry
    goal=np.asarray([s.face for s in g.stickers],dtype=np.uint8)
    remaining={s for orbit,_,_ in stages for p in orbit for s in g.pieces[p]}
    tables=[]
    for orbit,primitive,base in stages:
        slots=tuple(g.pieces[p][0] for p in orbit)
        protected=tuple(s for s in range(len(goal)) if s not in remaining)
        variants=tuple(cycle_variants(cube,orbit,primitive,protected,cancel))
        transport=Transports(cube,orbit,base,cancel,both_directions=True,
                             primitive=primitive,cycle_roots=variants or None)
        tables.append((orbit,slots,{goal[s]:i for i,s in enumerate(slots)},primitive,transport))
        remaining.difference_update(slots)
    best=None
    for index,prefix in enumerate(_cap_orders(cube,goal,cancel)):
        work=cube.entered()
        solution=list(prefix)
        for move in prefix:work.apply_move(move)
        for stage,(orbit,slots,homes,primitive,transport) in enumerate(tables):
            if cancel and cancel():
                raise InterruptedError()
            if progress and index==0:
                progress(stage,len(tables))
            destination=[homes[work.colors[s]] for s in slots]
            if _parity(destination):
                raise ValueError('The entered puzzle is not a legal state')
            word=orbit_word(transport,orbit,destination,primitive,solution,search_budget=.014)
            word=costed_cycle_word(transport,orbit,destination,primitive,word,solution,budget=.018)
            for move in word:
                if cancel and cancel():raise InterruptedError()
                work.apply_move(move)
            solution.extend(word)
        if work.is_solved():
            candidate=simplify(solution,2)
            if best is None or len(candidate)<len(best):
                best=candidate
    if best is None:
        raise ValueError('Petal reduction replay failed')
    if progress:
        progress(1,1)
    return best
