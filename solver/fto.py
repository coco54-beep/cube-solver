"""Prepared core stabilizers and orbit cycles for Face-Turning Octahedra."""
from functools import lru_cache
from itertools import chain
import json
from pathlib import Path
import zlib

from cube.polyhedral import Move
from solver.lattice_data import geometry_key
from solver.polyhedral import apply_word,compose,identify,inverse,inverse_word,piece_orbits,simplify


def core_points(cube):
    g=cube.geometry
    # Diamond's two four-piece centre orbits move too. They must be solved
    # here: the subsequent three-cycle reduction only handles larger orbits.
    return tuple(s for orbit in piece_orbits('fto',cube.n)
                 if len(g.pieces[orbit[0]])==4 or len(orbit)<=6
                 for piece in orbit for s in g.pieces[piece])


@lru_cache(maxsize=1)
def _assets():
    path=Path(__file__).parent/'data'/'fto_core.bin'
    try:
        return json.loads(zlib.decompress(path.read_bytes()))
    except (OSError,ValueError,zlib.error):
        return {}


@lru_cache(maxsize=1)
def _cycle_assets():
    path=Path(__file__).parent/'data'/'fto_cycles.bin'
    try:
        return json.loads(zlib.decompress(path.read_bytes()))
    except (OSError,ValueError,zlib.error):
        return {}


def prepared_cycles(cube,targets):
    record=_cycle_assets().get(str(cube.n))
    if not record or record.get('geometry')!=geometry_key(cube.geometry):
        return None
    try:
        return {index:(tuple(Move(*move) for move in record['cycles'][str(index)]['word']),
                       tuple(record['cycles'][str(index)]['base'])) for index in targets}
    except (KeyError,TypeError,ValueError):
        return None


def prepared_stages(cube,targets):
    record=_cycle_assets().get(str(cube.n),{})
    if record.get('geometry')!=geometry_key(cube.geometry): return None
    order=record.get('stage_order',())
    rows=record.get('staged',{})
    if len(order)!=len(targets) or set(order)!=set(targets): return None
    try:
        macros={i:(tuple(Move(*m) for m in rows[str(i)]['word']),tuple(rows[str(i)]['base']))
                for i in order}
    except (KeyError,ValueError,TypeError): return None
    return macros,order


def solve_prepared_core(cube,cancel=None,progress=None):
    """Return a core word, or None if this geometry needs runtime preparation."""
    record=_assets().get(str(cube.n))
    points=core_points(cube)
    if not record or record['geometry']!=geometry_key(cube.geometry) or tuple(record['points'])!=points:
        return None
    indices={s:i for i,s in enumerate(points)}
    full=identify(cube)
    state=tuple(indices[full[s]] for s in points)
    identity=tuple(range(len(points)))
    solution=[]
    rows=record['rows']
    for k in range(len(points)-1,-1,-1):
        if cancel and cancel():
            raise InterruptedError()
        j=state[k]
        if j!=k:
            entry=rows[k].get(str(j))
            if entry is None:
                raise ValueError('The entered puzzle is not a legal state')
            permutation,word=entry
            state=compose(state,inverse(permutation))
            solution.extend(inverse_word(tuple(Move(*m) for m in word),3))
        if progress:
            progress(len(points)-k,len(points))
    if state!=identity:
        raise ValueError('The entered puzzle is not a legal state')
    return simplify(solution,3)


def short_small_octahedron(cube, cancel=None, progress=None):
    """Search the entire entered state of the two small octahedral mechanisms."""
    from solver.polyhedral_search import _search_core

    try:
        word=_search_core(cube,cancel,progress,max_seconds=1.1,finish_depth=4)
    except (TimeoutError,ValueError):
        return None
    work=cube.entered()
    for move in word:
        if cancel and cancel():
            raise InterruptedError()
        work.apply_move(move)
    return word if work.is_solved() else None


_THREE_LAYER_PLANS={}
# Each word is a pair of short legal paths with the same action on the
# guarded stickers. Their difference cycles just three pieces of the target.
_FTO3_CYCLES = {
    0: ((4,1),(1,1),(4,1),(1,2),(4,2),(1,2)),
    1: ((1,1),(0,1),(7,1),(5,2),(7,2),(1,2),(7,1),(5,1),(7,2),(0,2)),
    3: ((1,1),(0,1),(1,1),(5,2),(2,2),(1,2),(2,1),(5,1),(1,2),(0,2)),
}


def _certified_fto3_cycles(cube, targets, protected):
    g=cube.geometry
    result={}
    if targets.keys()!=_FTO3_CYCLES.keys():
        return None
    for i,orbit in targets.items():
        word=tuple(Move(axis,0,amount) for axis,amount in _FTO3_CYCLES[i])
        action=apply_word(g,word)
        if any(action[s]!=s for s in protected[i]):
            return None
        slots=[s for piece in orbit for s in g.pieces[piece]]
        affected={g.stickers[s].piece for s in slots if action[s]!=s}
        if len(affected)!=3 or any(action[action[action[s]]]!=s for s in slots):
            return None
        a=min(affected)
        b=g.stickers[action[g.pieces[a][0]]].piece
        c=g.stickers[action[g.pieces[b][0]]].piece
        if {a,b,c}!=affected:
            return None
        result[i]=word,(a,b,c)
    return result


def solve_three_layer_orbits(cube, prefix, cancel=None, *, transports=None):
    """Resolve the twelve-piece orbits with protected three-cycles."""
    from solver.polyhedral_cycle_symmetry import cycle_variants, rotated_cycles
    from solver.polyhedral_reduction import Transports, color_orbit_word, costed_cycle_word, orbit_word, primitives

    work=cube.entered()
    g=work.geometry
    for move in prefix:
        if cancel and cancel():
            raise InterruptedError()
        work.apply_move(move)
    orbits=piece_orbits(work.puzzle_kind,work.n)
    targets={i:orbit for i,orbit in enumerate(orbits) if len(orbit)==12}
    # The six gold caps of the Jewel all have the same visible colour.
    guard={s for i,orbit in enumerate(orbits) if i not in targets and work.puzzle_kind=='fto'
           for piece in orbit for s in g.pieces[piece]}
    protected={}
    for i,orbit in targets.items():
        protected[i]=tuple(sorted(guard))
        guard.update(s for piece in orbit for s in g.pieces[piece])
    plan=_THREE_LAYER_PLANS.get(work.puzzle_kind)
    if plan is None:
        if work.puzzle_kind=='fto':
            plan=_certified_fto3_cycles(work,targets,protected)
        if plan is None:
            plan=primitives(work,targets,cancel,use_prepared=False,deep=True,protected=protected)
        _THREE_LAYER_PLANS[work.puzzle_kind]=plan

    solution=tuple(prefix)
    for i,orbit in targets.items():
        state=identify(work,only=(i,))
        index={piece:j for j,piece in enumerate(orbit)}
        destination=[0]*len(orbit)
        for home in orbit:
            at=g.stickers[state[g.pieces[home][0]]].piece
            destination[index[at]]=index[home]
        if destination==list(range(len(orbit))):
            continue
        primitive,base=plan[i]
        transport=transports.get(i) if transports is not None else None
        if transport is None:
            roots=chain(rotated_cycles(work,base,primitive,cancel),
                        cycle_variants(work,orbit,primitive,protected[i],cancel))
            transport=Transports(work,orbit,base,cancel,both_directions=True,
                                 primitive=primitive,cycle_roots=roots)
            if transports is not None:
                transports[i]=transport
        word=orbit_word(transport,orbit,destination,primitive,solution,
                        alternatives=True,search_budget=.06)
        word=costed_cycle_word(transport,orbit,destination,primitive,word,solution)
        if len(g.pieces[orbit[0]])==1:
            word=color_orbit_word(work,transport,orbit,primitive,word,solution,
                                  budget=.06,protected=protected[i])
        for move in word:
            if cancel and cancel():
                raise InterruptedError()
            work.apply_move(move)
        solution=simplify(solution+word,3)
    if not work.is_solved():
        raise ValueError('Three-layer octahedron replay failed')
    return solution


def alternate_core_routes(cube,cancel=None,limit=5):
    """Try a legal setup before solving the core, then rank the residuals."""
    from cube.polyhedral import solved_colors
    from solver.polyhedral_optimize import _atoms

    goal=solved_colors(cube)
    candidates={}
    for move in _atoms(cube):
        if move.layer != 0:
            continue
        if cancel and cancel():
            raise InterruptedError()
        work=cube.entered()
        work.apply_move(move)
        word=solve_prepared_core(work,cancel)
        if word is None:
            return []
        prefix=simplify((move,)+word,3)
        if prefix in candidates:
            continue
        work=cube.entered()
        for step in prefix:
            work.apply_move(step)
        matched=sum(a==b for a,b in zip(work.colors,goal))
        candidates[prefix]=matched,work
    ranked=sorted(candidates.items(),key=lambda row:(-row[1][0],len(row[0])))
    return [(work,list(prefix)) for prefix,(_,work) in ranked[:limit]]


def solve_three_layer_fto(cube, cancel=None, progress=None):
    from solver.fto_sgs import solve_candidate
    from solver.polyhedral_reduction import solve_tetrahedral
    from solver.solution_loops import shorten_polyhedral_word

    prefix=solve_prepared_core(cube,cancel,progress)
    best=solve_tetrahedral(cube,cancel,progress)
    if len(best)<=32:
        return best
    table_word = solve_candidate(cube, cancel)
    if prefix is None:
        return min(best, table_word, key=len) if table_word is not None else best
    best=shorten_polyhedral_word(cube,best,cancel)
    routes=[prefix]
    routes.extend(tuple(word) for _,word in alternate_core_routes(cube,cancel) if tuple(word)!=prefix)
    transports={}
    for route in routes:
        try:
            candidate=solve_three_layer_orbits(cube,route,cancel,transports=transports)
        except ValueError:
            continue
        candidate=shorten_polyhedral_word(cube,candidate,cancel)
        if len(candidate)<len(best):
            best=candidate
    return min(best, table_word, key=len) if table_word is not None else best


def solve_jewel(cube, cancel=None, progress=None):
    from solver.expanded_polyhedra import solve_expanded

    baseline=solve_expanded(cube,cancel,progress)
    if len(baseline)<=24:
        return baseline
    try:
        candidate=solve_three_layer_orbits(cube,(),cancel)
    except ValueError:
        return baseline
    return min(baseline,candidate,key=len)
