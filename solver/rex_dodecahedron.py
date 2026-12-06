"""Staged, history-independent restoration of the Bauhinia's regular state."""
from functools import lru_cache
from pathlib import Path
from collections import deque
import json
import zlib
from cube.polyhedral import Move
from solver.polyhedral import identify,piece_orbits,apply_word,simplify,_parity
from solver.lattice_data import geometry_key


def cycle_data(cube):
    kind = cube.puzzle_kind
    g = cube.geometry
    data=json.loads(zlib.decompress((Path(__file__).parent/'data'/(kind+'_cycles.bin')).read_bytes()))
    if data.get('version')!=1 or data.get('geometry')!=geometry_key(g):
        raise ValueError('Bauhinia formula data does not match its geometry')
    return data


def certified_cycle(geometry, orbit, prior, row):
    word = tuple(Move(*move) for move in row['word'])
    base = tuple(row['base'])
    if len(set(base)) != 3 or not set(base) <= set(orbit):
        raise ValueError('Invalid curved-cap three-cycle')
    action = apply_word(geometry, word)
    if any(action[s] != s for s in prior):
        raise ValueError('Curved-cap three-cycle changes a completed stage')
    target = [s for p in orbit for s in geometry.pieces[p]]
    moved = {s for s in target if action[s] != s}
    if moved != {s for p in base for s in geometry.pieces[p]}:
        raise ValueError('Curved-cap three-cycle changes extra target pieces')
    for a, b in zip(base, base[1:] + base[:1]):
        if {action[s] for s in geometry.pieces[a]} != set(geometry.pieces[b]):
            raise ValueError('Curved-cap three-cycle splits a piece')
    if any(action[action[action[s]]] != s for s in moved):
        raise ValueError('Curved-cap three-cycle leaves a residual twist')
    return word, base


@lru_cache(maxsize=2)
def prepared(kind='mf8_bauhinia_minx',n=3):
    from cube.polyhedral import PolyhedralPuzzle
    cube=PolyhedralPuzzle(kind,n);g=cube.geometry
    data = cycle_data(cube)
    orbits=piece_orbits(cube.puzzle_kind,n)
    prior={s for o in orbits if len(o)==1 for p in o for s in g.pieces[p]}
    if sorted(data['order'])!=[i for i,o in enumerate(orbits) if len(o)>1]:raise ValueError('Incomplete curved-cap stages')
    macros={}
    for i in data['order']:
        macros[i] = certified_cycle(g, orbits[i], prior, data['cycles'][str(i)])
        prior.update(s for p in orbits[i] for s in g.pieces[p])
    flip=data['edge_flip'];word=tuple(Move(*m) for m in flip['word']);base=tuple(flip['base'])
    edges=next(o for o in orbits if len(o)==30 and len(g.pieces[o[0]])==2);action=apply_word(g,word)
    changed={p for p in edges if any(action[s]!=s for s in g.pieces[p])}
    if len(base)!=2 or changed!=set(base) or any(g.stickers[action[s]].piece!=p for p in edges for s in g.pieces[p]):
        raise ValueError('Bauhinia edge orientation formula is not a two-edge flip')
    return tuple(data['order']),macros,word,base


@lru_cache(maxsize=2)
def flip_paths(kind='mf8_bauhinia_minx',n=3):
    from cube.polyhedral import PolyhedralPuzzle
    cube=PolyhedralPuzzle(kind,n);g=cube.geometry
    _,_,_,base=prepared(kind,n);root=tuple(sorted(base));paths={root:()};queue=deque([root])
    actions=[]
    for atom in cube.moves():
        for amount in (1,2):
            move=Move(atom.axis,atom.layer,amount);p=g.permutation(move)
            actions.append((move,tuple(g.stickers[p[slots[0]]].piece for slots in g.pieces)))
    while queue:
        state=queue.popleft()
        for move,point in actions:
            child=tuple(sorted(point[p] for p in state))
            if child not in paths:paths[child]=paths[state]+(move,);queue.append(child)
    if len(paths)!=30*29//2:raise ValueError('Bauhinia edge flips do not cover every pair')
    return paths


def validate(cube):
    """Check the complete regular group invariants without doing a search."""
    g=cube.geometry;state=identify(cube)
    for orbit in piece_orbits(cube.puzzle_kind,3):
        local={p:i for i,p in enumerate(orbit)}
        points=[local[g.stickers[state[g.pieces[h][0]]].piece] for h in orbit]
        if _parity(points):raise ValueError('rex.error.orbit_parity')
        if len(g.pieces[orbit[0]])==2:
            flips=sum(state[g.pieces[h][0]]!=g.pieces[g.stickers[state[g.pieces[h][0]]].piece][0] for h in orbit)
            if flips%2:raise ValueError('rex.error.edge_flip')
    return state


def curved_stage_word(work, orbit, destination, primitive, base, prefix, finished, cancel, roots=None):
    """Use certified rotations and cheaper cycle splits within a guarded stage."""
    from itertools import chain
    from solver.polyhedral_cycle_symmetry import cycle_variants, rotated_cycles
    from solver.polyhedral_reduction import Transports, orbit_word, costed_cycle_word, color_orbit_word

    protected = tuple(sorted(finished))
    if roots is None:
        roots = chain(rotated_cycles(work, base, primitive, cancel),
                      cycle_variants(work, orbit, primitive, protected, cancel))
    transport = Transports(work, orbit, base, cancel, both_directions=True,
                           primitive=primitive, cycle_roots=roots)
    centres = len(work.geometry.pieces[orbit[0]]) == 1
    word = orbit_word(transport, orbit, destination, primitive, prefix,
                      alternatives=True, search_budget=.10)
    word = costed_cycle_word(transport, orbit, destination, primitive, word, prefix, budget=.13)
    if centres:
        word = color_orbit_word(work, transport, orbit, primitive, word, prefix,
                                budget=.16, protected=protected)
    return word


def prepare_curved_finish(work, orbits, finished, cancel):
    """Place pieces with exchanges that preserve all completed stickers."""
    from solver.high_minx_reduction import native_beam
    from solver.polyhedral_optimize import _atoms
    from solver.polyhedral_reduction import _core_preserving_exchanges

    positions = [p for orbit in orbits for p in orbit]
    exchanges = _core_preserving_exchanges(work, _atoms(work), finished, cancel)
    return native_beam(work, positions, cancel, width=16, max_depth=7, allowed_words=exchanges)


def compare_curved_finishes(cube, solver, cancel, progress):
    from solver.solution_loops import shorten_polyhedral_word

    original = shorten_polyhedral_word(cube, solver(cube, cancel, progress), cancel)
    if len(original) < 96:
        return original
    try:
        candidate = solver(cube, cancel, None, optimize=True)
    except ValueError:
        return original
    candidate = shorten_polyhedral_word(cube, candidate, cancel)
    best = min((original, candidate), key=len)
    if cube.puzzle_kind == 'mf8_bauhinia_minx':
        try:
            prepared = solver(cube, cancel, None, optimize=True, prepare=True)
        except ValueError:
            return best
        prepared = shorten_polyhedral_word(cube, prepared, cancel)
        best = min((best, prepared), key=len)
    return best


def solve(cube,cancel=None,progress=None):
    return compare_curved_finishes(cube, _solve, cancel, progress)


def _solve(cube,cancel=None,progress=None,*,optimize=False,prepare=False,cycle_roots=None):
    from solver.polyhedral_reduction import Transports,orbit_word,color_orbit_word
    from solver.polyhedral import inverse_word
    if cancel and cancel():raise InterruptedError()
    work=cube.entered();g=work.geometry;orbits=piece_orbits(cube.puzzle_kind,3)
    validate(work)
    if work.is_solved():return ()
    order,macros,flip_word,flip_base=prepared(cube.puzzle_kind,cube.n);solution=[]
    finished=[s for orbit in orbits if len(orbit)==1 for p in orbit for s in g.pieces[p]]
    for stage,i in enumerate(order):
        if cancel and cancel():raise InterruptedError()
        if progress:progress(stage,len(order))
        orbit=orbits[i];state=identify(work,only=(i,));local={p:j for j,p in enumerate(orbit)}
        destination=[None]*len(orbit)
        for home in orbit:
            position=g.stickers[state[g.pieces[home][0]]].piece
            destination[local[position]]=local[home]
        if _parity(destination):raise ValueError('rex.error.orbit_parity')
        if destination!=list(range(len(orbit))):
            primitive,base=macros[i]
            if optimize:
                roots = cycle_roots.get(i) if cycle_roots else None
                if roots:
                    base, primitive = roots[0]
                word = curved_stage_word(work, orbit, destination, primitive, base, solution, finished, cancel, roots)
            else:
                transport=Transports(work,orbit,base,cancel,both_directions=True)
                word=orbit_word(transport,orbit,destination,primitive,solution,
                                alternatives=len(g.pieces[orbit[0]])==1,search_budget=.04)
                if len(g.pieces[orbit[0]])==1:
                    word=color_orbit_word(work,transport,orbit,primitive,word,solution,budget=.08)
            for move in word:
                if cancel and cancel():raise InterruptedError()
                work.apply_move(move)
            solution.extend(word)
        if len(g.pieces[orbit[0]])==2:
            flipped=[p for p in orbit if any(work.colors[s]!=g.stickers[s].face for s in g.pieces[p])]
            if len(flipped)%2:raise ValueError('rex.error.edge_flip')
            for a,b in zip(flipped[::2],flipped[1::2]):
                path=flip_paths(cube.puzzle_kind,cube.n)[tuple(sorted((a,b)))];word=inverse_word(path,3)+flip_word+path
                for move in word:
                    if cancel and cancel():raise InterruptedError()
                    work.apply_move(move)
                solution.extend(word)
        finished.extend(s for p in orbit for s in g.pieces[p])
        if any(work.colors[s]!=g.stickers[s].face for s in finished):
            raise ValueError('Bauhinia stage replay does not match the entered state')
        if prepare and stage == 0:
            solution.extend(prepare_curved_finish(work, (orbits[j] for j in order[1:]), finished, cancel))
    solution=simplify(solution,3);replay=cube.entered()
    for move in solution:
        if cancel and cancel():raise InterruptedError()
        replay.apply_move(move)
    if not replay.is_solved():raise ValueError('Bauhinia full replay failed')
    if progress:progress(len(order),len(order))
    return solution
