"""State reduction for the 32-face Tuttminx and double-layered Rayminx."""
from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace
import zlib
import numpy as np

from cube.polyhedral import Move
from solver.polyhedral import apply_word, identify, inverse, inverse_word, piece_orbits, simplify
from solver.polyhedral_reduction import Transports, color_orbit_word, costed_cycle_word, orbit_word
from solver.icosahedron import orientation_vector, relation_coefficients
from solver.lattice_data import geometry_key
from solver.nxn_orbits import three_cycles


def edge_orbit(cube):
    if cube.n not in (3,5):
        return None
    return next((i for i,o in enumerate(piece_orbits('football',cube.n))
                 if len(o)==30 and len(cube.geometry.pieces[o[0]])==2),None)


class EdgePositions:
    """The thirty hexagon/hexagon edge positions, without their flips."""
    def __init__(self,cube):
        g=cube.geometry
        self.puzzle_kind=cube.puzzle_kind
        self.n=cube.n
        self.orbit_index=edge_orbit(cube)
        self.originals=piece_orbits(cube.puzzle_kind,cube.n)[self.orbit_index]
        ids={p:i for i,p in enumerate(self.originals)}
        self.geometry=SimpleNamespace(spec=g.spec,
            pieces=tuple((i,) for i in range(len(ids))),
            stickers=tuple(SimpleNamespace(piece=i,face=0) for i in range(len(ids))),
            centres=tuple(g.centres[p] for p in self.originals))
        def permutation(move):
            full=g.permutation(move)
            return tuple(ids[g.stickers[full[g.pieces[p][0]]].piece]
                         for p in self.originals)
        self.geometry.permutation=permutation
        self.moves=cube.moves


def edge_units(cube):
    index=edge_orbit(cube)
    orbit=piece_orbits(cube.puzzle_kind,cube.n)[index]
    points=tuple(s for p in orbit for s in cube.geometry.pieces[p])
    ids={s:i for i,s in enumerate(points)}
    return points,{2:[tuple(ids[s] for s in cube.geometry.pieces[p]) for p in orbit]}


@lru_cache(maxsize=1)
def _assets():
    return json.loads(zlib.decompress((Path(__file__).parent/'data'/'football_cycles.bin').read_bytes()))


def _football_beam_start(cube, cancel, progress):
    from solver.high_minx_reduction import native_beam
    work=cube.entered()
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    positions=[p for o in orbits if len(o)>1 for p in o]
    beam=tuple(native_beam(work,positions,cancel,progress,width=64,max_depth=40))
    return work, beam


def _solve_football_with_beam(cube,cancel=None,progress=None,*,improve_flips=True,cycle_roots=None,
                              start=None,prepare_orbits=False,transport_cache=None):
    """Try native layer turns before starting the orbit reduction."""
    work, beam = _football_beam_start(cube, cancel, progress) if start is None else start
    if not beam:
        return None
    tail=_solve_football(work,cancel,progress,improve_flips=improve_flips,
                         cycle_roots=cycle_roots,alternate_schedule=True,prepare_orbits=prepare_orbits,
                         transport_cache=transport_cache)
    return simplify(beam+tuple(tail),cube.geometry.spec.turn_order)


def _solve_deep_football(cube, cancel, progress, improve_flips, cycle_roots, refine):
    """Use the stronger orbit schedule first for deeply scrambled states."""
    from solver.solution_loops import _replay_solved

    start = _football_beam_start(cube, cancel, progress)
    transport_cache = {}
    best = _solve_football_with_beam(cube, cancel, progress, improve_flips=improve_flips,
                                    cycle_roots=cycle_roots, start=start,
                                    transport_cache=transport_cache)
    if best is None or not _replay_solved(cube, best, cancel):
        return None
    options = [best]
    try:
        other = _solve_football_with_beam(cube, cancel, progress, improve_flips=improve_flips,
                                         cycle_roots=cycle_roots, start=start, prepare_orbits=True,
                                         transport_cache=transport_cache)
    except ValueError:
        other = None
    if other is not None and len(other) <= len(best) + 30 and _replay_solved(cube, other, cancel):
        options.append(other)
    return min((refine(word) for word in options), key=len) if refine else min(options, key=len)


def _placing_cycle_word(transports, orbit, destination, primitive, fallback, prefix):
    """Search cycles that place a piece directly, including interchangeable centres."""
    from solver.polyhedral_reduction import _cycle_splits, joined_length

    size = len(orbit)
    centres = transports.centre_goal is not None
    goal = np.asarray(transports.centre_goal if centres else range(size))
    state = goal[list(destination)].copy()
    order = transports.order
    word = ()
    prefix = simplify(prefix, order)
    limit = joined_length(prefix, fallback, order)
    while np.any(state != goal):
        if transports.cancel and transports.cancel():
            raise InterruptedError()
        wrong = np.flatnonzero(state != goal)
        # x moves to y and fixes it. Any improving three-cycle has such a link.
        x, y = np.nonzero(state[:, None] == goal[wrong])
        y = wrong[y]
        spare = np.arange(size) if centres else wrong
        a, b, c = np.broadcast_arrays(x[:, None], y[:, None], spare)
        distinct = (a != b) & (a != c) & (b != c)
        a, b, c = a[distinct], b[distinct], c[distinct]
        codes = np.minimum.reduce(((a*size+b)*size+c, (b*size+c)*size+a, (c*size+a)*size+b))
        codes = np.unique(codes)
        a, b, c = codes // (size*size), (codes // size) % size, codes % size
        gain = ((state[c] == goal[a]).astype(int) + (state[a] == goal[b]) + (state[b] == goal[c])
                - (state[a] == goal[a]) - (state[b] == goal[b]) - (state[c] == goal[c]))
        valid = (gain > 0) & (transports.parents[codes] >= 0)
        if not centres:
            valid &= _cycle_splits(state, np.column_stack((a, b, c)))
        candidates = np.flatnonzero(valid)
        if not len(candidates):
            return fallback
        cursor = codes[candidates]
        cost = np.full(len(cursor), len(primitive))
        while True:
            parent = transports.parents[cursor]
            moving = parent != cursor
            if not moving.any():
                break
            cost += 2 * moving
            cursor = parent
        ranked = np.argsort(6 * cost // gain[candidates], kind='stable')
        best = None
        # Only the turns at the join can cancel a short setup. Compare the
        # complete prefix once when deciding whether to accept this route.
        joined = simplify(prefix[-32:] + word[-32:], order) if len(word) < 32 else word[-32:]
        for i in candidates[ranked[:12]]:
            triple = int(a[i]), int(b[i]), int(c[i])
            macro = transports.conjugate(tuple(orbit[p] for p in triple), primitive)
            extra = joined_length(joined, macro, order) - len(joined)
            score = (extra / gain[i], extra, -gain[i])
            if best is None or score < best[0]:
                best = score, triple, macro
        _, (x, y, z), macro = best
        state[x], state[y], state[z] = state[z], state[x], state[y]
        word = simplify(word + macro, order)
    return word if joined_length(prefix, word, order) < limit else fallback


def solve_football(cube,cancel=None,progress=None,optimize_flips=True,*,refine=None):
    """Keep the shortest verified reduction from the attempted routes."""
    import logging
    if cancel and cancel():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    fifth_order = cube.n == 5
    if fifth_order:
        from solver.football_short_search import solve_close
        short = solve_close(cube, cancel)
        if short is not None:
            check = cube.entered()
            for move in short:
                if cancel and cancel():
                    raise InterruptedError()
                check.apply_move(move)
            if check.is_solved():
                if progress:
                    progress(1, 1)
                return short
    cycle_roots = {} if fifth_order else None
    if fifth_order:
        from cube.polyhedral import solved_colors

        changed = sum(entered != goal for entered, goal in zip(cube.colors, solved_colors(cube)))
        if changed * 10 >= len(cube.colors) * 7:
            try:
                preferred = _solve_deep_football(cube, cancel, progress, optimize_flips, cycle_roots, refine)
            except ValueError as exc:
                logging.getLogger(__name__).warning('Football advanced schedule rejected: %s', exc)
            else:
                if preferred is not None and len(preferred) <= 2800:
                    return preferred
    try:
        baseline=_solve_football(cube,cancel,progress,cycle_roots=cycle_roots)
    except ValueError:
        if not fifth_order:
            raise
        baseline=_solve_football(cube,cancel,progress,cycle_roots=cycle_roots,costed_cycles=False)
    best=baseline
    preferred_start = None
    preferred_flips = False
    if fifth_order:
        try:
            start = _football_beam_start(cube, cancel, progress)
            candidate=_solve_football_with_beam(cube,cancel,progress,improve_flips=optimize_flips,
                                               cycle_roots=cycle_roots,start=start)
        except InterruptedError:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning('Football beam solve rejected: %s',exc)
            candidate=None
        if candidate is not None and len(candidate)<len(best):
            check=cube.entered()
            for i,move in enumerate(candidate):
                if i%128==0 and cancel and cancel():
                    raise InterruptedError()
                check.apply_move(move)
            if check.is_solved():
                best=candidate
                preferred_start = start
                preferred_flips = optimize_flips
    if optimize_flips and best is baseline:
        try:
            improved=_solve_football(cube,cancel,progress,improve_flips=True,
                                      cycle_roots=cycle_roots,require_shorter_flip=True)
        except InterruptedError:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning('Football flip optimization rejected: %s',exc)
            improved=None
        if improved is not None and len(improved)<len(best):
            best=improved
            preferred_flips = True
    prepared = None
    if fifth_order and len(best) >= 1400:
        try:
            if preferred_start is None:
                prepared = _solve_football(cube, cancel, progress, improve_flips=preferred_flips,
                                           cycle_roots=cycle_roots, prepare_orbits=True)
            else:
                prepared = _solve_football_with_beam(cube, cancel, progress, improve_flips=preferred_flips,
                                                     cycle_roots=cycle_roots, start=preferred_start,
                                                     prepare_orbits=True)
            if prepared is not None and len(prepared) < len(best):
                from solver.solution_loops import _replay_solved
                if not _replay_solved(cube, prepared, cancel):
                    prepared = None
            else:
                prepared = None
        except ValueError as exc:
            logging.getLogger(__name__).warning('Football orbit preparation rejected: %s', exc)
            prepared = None
    if refine is not None:
        best = refine(best)
        if prepared is not None:
            prepared = refine(prepared)
    return prepared if prepared is not None and len(prepared) < len(best) else best


def _solve_football(cube,cancel=None,progress=None,improve_flips=False,*,cycle_roots=None,
                    require_shorter_flip=False,alternate_schedule=False,costed_cycles=True,
                    prepare_orbits=False,transport_cache=None):
    if cancel and cancel():
        raise InterruptedError()
    work=cube.entered()
    g=work.geometry
    record=_assets().get(str(cube.n))
    if record is None or record['geometry']!=geometry_key(g):
        raise ValueError('The Tuttminx solver assets do not match this model')
    alternate = record.get('alternate_schedule') if alternate_schedule else None
    if alternate:
        record = {**record, **alternate}
    identify(work)
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    core=edge_orbit(work)
    expected={i for i,orbit in enumerate(orbits) if len(orbit)>1 and i!=core}
    stage_order = tuple(map(int, record.get('order') or record.get('cycles', ())))
    if (len(stage_order) != len(expected) or set(stage_order) != expected
        or {int(index) for index in record.get('cycles',{})}!=expected or (
        core is not None and not all(key in record for key in ('edge_cycle','edge_flips')))):
        raise ValueError('The Tuttminx solver assets do not match this model')
    solution=[]
    def execute(word):
        for i,move in enumerate(word):
            if i%128==0 and cancel and cancel():
                raise InterruptedError()
            work.apply_move(move)
        solution.extend(word)
    def reduce_orbit(index,macro,protected=None):
        if cancel and cancel():
            raise InterruptedError()
        orbit=orbits[index]
        labeled=identify(work,only=(index,))
        ids={p:i for i,p in enumerate(orbit)}
        destination=[None]*len(orbit)
        for home in orbit:
            position=g.stickers[labeled[g.pieces[home][0]]].piece
            destination[ids[position]]=ids[home]
        cycles=three_cycles(destination)
        if not cycles:
            return
        primitive=tuple(Move(*m) for m in macro['word'])
        roots = None
        key = bool(alternate), index
        if cycle_roots is not None and protected is not None:
            if key not in cycle_roots:
                from solver.polyhedral_cycle_symmetry import cycle_variants
                variants = tuple(cycle_variants(work, orbit, primitive, protected, cancel))
                cycle_roots[key] = variants or None
            roots = cycle_roots[key]
        transports = None if transport_cache is None else transport_cache.get(key)
        if transports is None:
            transports=Transports(work,orbit,tuple(macro['base']),cancel,both_directions=True,
                                  primitive=primitive,cycle_roots=roots)
            if transport_cache is not None:
                transport_cache[key] = transports
        centres = len(g.pieces[orbit[0]]) == 1
        word = orbit_word(transports,orbit,destination,primitive,solution,alternatives=centres)
        direct = prepare_orbits and bool(alternate) and protected is not None
        if direct:
            candidate = _placing_cycle_word(transports, orbit, destination, primitive, word, solution)
            if candidate is not word:
                slots = (*protected, *(s for piece in orbit for s in g.pieces[piece]))
                probe = work.entered()
                for step, move in enumerate(candidate):
                    if step % 64 == 0 and cancel and cancel():
                        raise InterruptedError()
                    probe.apply_move(move)
                if all(probe.colors[s] == g.stickers[s].face for s in slots):
                    word = candidate
        if not direct and costed_cycles and cube.n == 5 and protected is not None and len(word) >= 140:
            shorter = costed_cycle_word(transports, orbit, destination, primitive, word, solution, budget=.085)
            if shorter is not word:
                slots = (*protected, *(s for piece in orbit for s in g.pieces[piece]))
                old, new = (inverse(apply_word(g, turns)) for turns in (word, shorter))
                if all(work.colors[old[s]] == work.colors[new[s]] for s in slots):
                    word = shorter
        if not direct and cycle_roots is not None and centres:
            word = color_orbit_word(work, transports, orbit, primitive, word, solution,
                                    budget=.055, protected=protected)
        execute(word)

    if core is not None:
        reduce_orbit(core,record['edge_cycle'])
        points,units=edge_units(work)
        ids={s:i for i,s in enumerate(points)}
        full=identify(work,only=(core,))
        flips=orientation_vector(tuple(ids[full[s]] for s in points),units)[2]
        relations=record['edge_flips']
        coefficients=relation_coefficients(flips,relations,2)
        flip_word=simplify((Move(*m) for coefficient,relation in zip(coefficients,relations)
                            if coefficient for m in relation['word']),g.spec.turn_order)
        if improve_flips:
            candidate = None
            if flip_word:
                from solver.football_flips import paired_flip_word
                try:
                    candidate=paired_flip_word(work,record,flips,cancel)
                except ValueError:
                    pass
            if candidate is not None and len(candidate)<len(flip_word):
                flip_word=candidate
            elif require_shorter_flip:
                return None
        execute(flip_word)

    future = {s for index in expected for p in orbits[index] for s in g.pieces[p]}
    protected_mask = 0
    if prepare_orbits:
        from solver.football_preparation import prepare
    for stage,index in enumerate(stage_order):
        if progress:
            progress(stage,len(record['cycles']))
        protected = tuple(s for s in range(len(g.stickers)) if s not in future)
        if prepare_orbits:
            execute(prepare(work, protected_mask, 1 << index, cancel))
        reduce_orbit(index,record['cycles'][str(index)],protected)
        future.difference_update(s for p in orbits[index] for s in g.pieces[p])
        protected_mask |= 1 << index
    if not work.is_solved():
        raise ValueError('Tuttminx reduction replay failed')
    return simplify(solution,15)
