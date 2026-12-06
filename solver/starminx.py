"""Restore oriented edges and pentagons, then the independent petal orbit."""
from functools import lru_cache
from pathlib import Path
import json,zlib
from cube.polyhedral import Move
from solver.lattice_data import geometry_key
from solver.polyhedral import identify,inverse_word,simplify,apply_word,piece_orbits


@lru_cache(maxsize=1)
def asset():
    return json.loads(zlib.decompress((Path(__file__).parent/'data/starminx_i_edges.bin').read_bytes()))


def solve_starminx(cube,cancel=None,progress=None):
    from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations
    from solver.solution_loops import shorten_polyhedral_word

    best = _solve_starminx(cube, cancel, progress)
    if len(best) < 128:
        return shorten_polyhedral_word(cube, best, cancel)
    goal = [sticker.face for sticker in cube.geometry.stickers]
    certified = {axes for axes, _ in _turn_rotations(cube.puzzle_kind, cube.n)}
    rotations = _slot_rotations(cube.puzzle_kind, cube.n)
    for axes, _, slots in rotations[::max(1, len(rotations)//4)][:4]:
        if cancel and cancel():
            raise InterruptedError()
        if axes not in certified:
            continue
        colours = {goal[i]: goal[slot] for i, slot in enumerate(slots)}
        entered = cube.entered()
        for i, slot in enumerate(slots):
            entered.colors[slot] = colours[cube.colors[i]]
        try:
            word = _solve_starminx(entered, cancel)
        except ValueError:
            continue
        if len(word) >= len(best):
            continue
        old_axis = {new: old for old, new in enumerate(axes)}
        candidate = tuple(Move(old_axis[m.axis], m.layer, m.amount) for m in word)
        replay = cube.entered()
        for move in candidate:
            if cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
        if replay.is_solved():
            best = candidate
    best = shorten_polyhedral_word(cube, best, cancel)
    try:
        preparations = _edge_preparations(cube, cancel)
    except ValueError:
        return best
    for prefix in preparations:
        try:
            candidate = _solve_starminx(cube, cancel, prefix=prefix)
        except ValueError:
            continue
        candidate = shorten_polyhedral_word(cube, candidate, cancel)
        if len(candidate) < len(best):
            best = candidate
    return best


def _edge_state(cube, slots):
    local = {s: i for i, s in enumerate(slots)}
    labels = identify(cube)
    state = [None] * len(slots)
    for home in slots:
        state[local[labels[home]]] = local[home]
    return state


def _edge_word(state, data, cancel):
    result = []
    for k, row in zip(data['base'], data['transversals']):
        if cancel and cancel():
            raise InterruptedError()
        record = row.get(str(state.index(k)))
        if record is None:
            raise ValueError('Starminx edge state is unreachable')
        state = [state[i] for i in record['permutation']]
        result.extend(inverse_word(tuple(Move(*m) for m in record['word']), 5))
    return simplify(result, 5)


def _edge_preparations(cube, cancel):
    from solver.polyhedral_optimize import _atoms

    data = asset()
    slots = tuple(data['slots'])
    local = {s: i for i, s in enumerate(slots)}
    g = cube.geometry
    state = _edge_state(cube, slots)
    routes = set()
    for move in _atoms(cube):
        if cancel and cancel():
            raise InterruptedError()
        pull = g.inverse_permutation(move)
        shifted = [state[local[pull[s]]] for s in slots]
        routes.add(simplify((move,) + _edge_word(shifted, data, cancel), 5))
    core = set(slots)
    petals = [i for i in range(len(cube.colors)) if i not in core]
    ranked = []
    for word in sorted(routes, key=lambda word: (len(word), tuple((m.axis,m.layer,m.amount) for m in word)))[:8]:
        work = cube.entered()
        for move in word:
            if cancel and cancel():
                raise InterruptedError()
            work.apply_move(move)
        misplaced = sum(work.colors[s] != g.stickers[s].face for s in petals)
        ranked.append((len(word) + 4 * misplaced, word))
    return [word for _, word in sorted(ranked, key=lambda row: row[0])[:2]]


def _solve_starminx(cube,cancel=None,progress=None,*,prefix=None):
    from solver.expanded_polyhedra import validate_expanded
    from solver.polyhedral_reduction import Transports,orbit_word,color_orbit_word,costed_cycle_word
    from solver.nxn_orbits import three_cycles
    def check():
        if cancel and cancel():raise InterruptedError()
    check();validate_expanded(cube)
    if cube.is_solved():return ()
    g=cube.geometry;data=asset()
    if data.get('version')!=1 or data.get('geometry')!=geometry_key(g):
        raise ValueError('Starminx edge data does not match its mechanism')
    slots=tuple(data['slots'])
    solution = list(_edge_word(_edge_state(cube, slots), data, cancel) if prefix is None else prefix)
    work=cube.entered()
    for move in solution:check();work.apply_move(move)
    if any(work.colors[s]!=g.stickers[s].face for s in slots):
        raise ValueError('Starminx edge replay failed')
    if progress:progress(1,2)
    index,orbit=next((i,o) for i,o in enumerate(piece_orbits(cube.puzzle_kind,cube.n))
                     if len(o)==60 and len(g.pieces[o[0]])==1)
    primitive=tuple(Move(*m) for m in data['centre_word']);base=tuple(data['centre_base'])
    action=apply_word(g,primitive)
    if {p for p,skin in enumerate(g.pieces) if any(action[s]!=s for s in skin)}!=set(base):
        raise ValueError('Starminx centre tool changes an outside piece')
    if any(action[g.pieces[a][0]]!=g.pieces[b][0] for a,b in zip(base,base[1:]+base[:1])):
        raise ValueError('Starminx centre tool direction is invalid')
    labels=identify(work,only=(index,));local={p:i for i,p in enumerate(orbit)};destination=[None]*len(orbit)
    for home in orbit:
        position=g.stickers[labels[g.pieces[home][0]]].piece
        destination[local[position]]=local[home]
    if three_cycles(destination):
        transports=Transports(work,orbit,base,cancel,both_directions=True,primitive=primitive)
        word=orbit_word(transports,orbit,destination,primitive,solution,search_budget=.15)
        word=costed_cycle_word(transports,orbit,destination,primitive,word,solution)
        word=color_orbit_word(work,transports,orbit,primitive,word,solution)
        for move in word:check();work.apply_move(move)
        solution.extend(word)
    if not work.is_solved():raise ValueError('Starminx complete replay failed')
    solution=simplify(solution,5);replay=cube.entered()
    for move in solution:check();replay.apply_move(move)
    if not replay.is_solved():raise ValueError('Starminx simplified replay failed')
    if progress:progress(2,2)
    return solution
