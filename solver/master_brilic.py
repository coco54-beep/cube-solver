"""Restore the ordinary Minx core, then Brilic's three sixty-piece orbits."""
from functools import lru_cache
import json
from pathlib import Path
import zlib

from cube.polyhedral import PolyhedralPuzzle,Move
from solver.polyhedral import piece_orbits,identify,solve_minx,simplify,apply_word
from solver.lattice_data import geometry_key


@lru_cache(maxsize=1)
def _asset():
    return json.loads(zlib.decompress((Path(__file__).parent/'data/master_brilic_cycles.bin').read_bytes()))


def checked_cycle(geometry, orbit, record, protected=None):
    word = tuple(Move(*move) for move in record['word'])
    base = tuple(record['base'])
    if len(base) != 3 or len(set(base)) != 3 or not set(base) <= set(orbit):
        raise ValueError('Invalid Brilic cycle base')
    action = apply_word(geometry, word)
    orbit_slots = {s for p in orbit for s in geometry.pieces[p]}
    fixed = set(range(len(action))) - orbit_slots if protected is None else protected
    changed = {s for s in orbit_slots if action[s] != s}
    wanted = {s for p in base for s in geometry.pieces[p]}
    if changed != wanted or any(action[s] != s for s in fixed):
        raise ValueError('Brilic cycle changes a protected piece')
    for a, b in zip(base, base[1:] + base[:1]):
        if {action[s] for s in geometry.pieces[a]} != set(geometry.pieces[b]):
            raise ValueError('Brilic cycle splits a piece')
    if any(action[action[action[s]]] != s for s in orbit_slots):
        raise ValueError('Brilic cycle has a residual twist')
    return word, base


def prepared_cycles(cube,targets):
    data=_asset()
    if data.get('version')!=1 or data.get('geometry')!=geometry_key(cube.geometry):
        raise ValueError('Master Brilic cycle data does not match its mechanism')
    return {index: checked_cycle(cube.geometry, orbit, data['cycles'][str(index)])
            for index, orbit in targets.items()}


def prepared_plan(cube, targets):
    cycles = prepared_cycles(cube, targets)
    staged = _asset().get('staged')
    if staged is None:
        return [(i, *cycles[i], ()) for i in targets]
    if sorted(staged['order']) != sorted(targets):
        raise ValueError('Invalid Brilic solve order')
    g = cube.geometry
    pending = {s for orbit in targets.values() for p in orbit for s in g.pieces[p]}
    fixed = set(range(len(g.stickers))) - pending
    plan = []
    for index in staged['order']:
        record = staged['cycles'].get(str(index))
        word, base = (checked_cycle(g, targets[index], record, fixed)
                      if record else cycles[index])
        roots = []
        for extra in staged.get('alternates', {}).get(str(index), ()):
            alternative, trip = checked_cycle(g, targets[index], extra, fixed)
            if len(alternative) != len(word):
                raise ValueError('Brilic route roots must have the same cost')
            roots.append((trip, alternative))
        plan.append((index, word, base, tuple(roots)))
        fixed.update(s for p in targets[index] for s in g.pieces[p])
    return plan


def _stage_cycles(cube, orbit, primitive, protected, cancel):
    """Only disturb future centres, preserving the core and completed stages."""
    from solver.polyhedral import inverse_word
    from solver.polyhedral_cycle_symmetry import cycle_variants

    fixed = ()
    if len(cube.geometry.pieces[orbit[0]]) == 2 and len(primitive) > 12:
        # A two-turn setup lets the outer turn meet the inner slice on one
        # wing. Their commutator may also move centres yet to be solved.
        setup = (Move(1, 0), Move(0, 1))
        left = inverse_word(setup, 5) + (Move(0, 0),) + setup
        right = Move(7, 1)
        primitive = left + (right,) + inverse_word(left, 5) + (right.inverse(5),)
        fixed = tuple((m.axis, m.layer) for m in setup)
    return tuple(cycle_variants(cube, orbit, primitive, protected, cancel, fixed_layers=fixed))


def solve_master_brilic(cube,cancel=None,progress=None,*,refine=None):
    from solver.expanded_polyhedra import validate_expanded
    if cancel and cancel():raise InterruptedError()
    validate_expanded(cube)
    if cube.is_solved():return ()
    work=cube.entered();g=work.geometry;orbits=piece_orbits(cube.puzzle_kind,cube.n)
    core_indices={i for i,o in enumerate(orbits) if len(o) in (20,30)}
    targets={i:o for i,o in enumerate(orbits) if i not in core_indices}
    plan=prepared_plan(work,targets)
    identify(work)
    core=PolyhedralPuzzle('megaminx',3)
    core_at={tuple(sorted(core.geometry.stickers[s].face for s in slots)):slots
             for slots in core.geometry.pieces if len(slots)>1}
    for index in core_indices:
        for p in orbits[index]:
            slots=g.pieces[p];target=core_at[tuple(sorted(g.stickers[s].face for s in slots))]
            by_face={core.geometry.stickers[s].face:s for s in target}
            for s in slots:core.colors[by_face[g.stickers[s].face]]=work.colors[s]
    original = solve_minx(core,cancel,progress,optimize=False)
    cycles = {}
    best = _finish_brilic(cube, plan, targets, core_indices, original, cancel, progress, cycles)
    preferred_prefix = original
    if refine is not None:
        best = refine(best)
    if original:
        if progress:progress(-1,0)
        try:
            shorter = solve_minx(core, cancel, optimize_budget=1.2)
            if len(shorter) < len(original):
                preferred_prefix = shorter
                candidate = _finish_brilic(cube, plan, targets, core_indices, shorter, cancel, None, cycles)
                if refine is not None:
                    candidate = refine(candidate)
                if len(candidate) < len(best):
                    best = candidate
        except ValueError:
            pass
    if len(best) >= 350:
        try:
            candidate = _finish_brilic(cube, plan, targets, core_indices, preferred_prefix,
                                       cancel, None, cycles, prepare=True)
        except ValueError:
            candidate = None
        if candidate is not None:
            if refine is not None:
                candidate = refine(candidate)
            if len(candidate) < len(best):
                best = candidate
    if progress:progress(1,1)
    return best


def _finish_brilic(cube, plan, targets, core_indices, prefix, cancel, progress, cycles, *, prepare=False):
    from solver.polyhedral_reduction import Transports,orbit_word,color_orbit_word,costed_cycle_word
    from solver.nxn_orbits import three_cycles

    work = cube.entered()
    g = work.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    solution = list(prefix)
    for move in solution:work.apply_move(move)
    if any(work.colors[s]!=g.stickers[s].face for i in core_indices for p in orbits[i] for s in g.pieces[p]):
        raise ValueError('Master Brilic shallow core replay failed')
    future = {s for orbit in targets.values() for p in orbit for s in g.pieces[p]}
    if prepare:
        from solver.high_minx_reduction import native_beam
        from solver.polyhedral_optimize import _atoms
        from solver.polyhedral_reduction import _core_preserving_exchanges

        guarded = tuple(s for s in range(len(g.stickers)) if s not in future)
        exchanges = _core_preserving_exchanges(work, _atoms(work), guarded, cancel)
        positions = [p for orbit in targets.values() for p in orbit]
        solution.extend(native_beam(work, positions, cancel, width=16, max_depth=7,
                                    allowed_words=exchanges))
    for stage,(index,primitive,base,alternates) in enumerate(plan):
        orbit = targets[index]
        if cancel and cancel():raise InterruptedError()
        if progress:progress(stage,len(targets))
        state=identify(work,only=(index,));local={p:i for i,p in enumerate(orbit)}
        destination=[None]*len(orbit)
        for home in orbit:
            position=g.stickers[state[g.pieces[home][0]]].piece
            destination[local[position]]=local[home]
        protected = tuple(s for s in range(len(g.stickers)) if s not in future)
        future.difference_update(s for p in orbit for s in g.pieces[p])
        if not three_cycles(destination):continue
        if index not in cycles:
            cycles[index] = _stage_cycles(work, orbit, primitive, protected, cancel)
        roots = cycles[index] or None
        if roots:
            base, primitive = roots[0]
        elif alternates:
            from itertools import chain
            from solver.polyhedral_cycle_symmetry import rotated_cycles
            rotations = (rotated_cycles(work, trip, formula, cancel)
                         for trip, formula in ((base, primitive), *alternates))
            roots = chain(alternates, chain.from_iterable(rotations))
        transports=Transports(work,orbit,base,cancel,both_directions=True,primitive=primitive,
                              cycle_roots=roots)
        word=orbit_word(transports,orbit,destination,primitive,solution,
                        alternatives=len(g.pieces[orbit[0]])==1,search_budget=.15)
        if prepare:
            word = costed_cycle_word(transports, orbit, destination, primitive, word, solution, budget=.14)
        word=color_orbit_word(work,transports,orbit,primitive,word,solution,protected=protected)
        for move in word:work.apply_move(move)
        solution.extend(word)
    solution=simplify(solution,5)
    replay=cube.entered()
    for move in solution:
        if cancel and cancel():raise InterruptedError()
        replay.apply_move(move)
    if not replay.is_solved():raise ValueError('Master Brilic full replay failed')
    return solution
