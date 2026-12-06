"""Short state-based solutions for the three-colour Penrose series."""
from collections import defaultdict
from functools import lru_cache
from itertools import permutations, product
from operator import itemgetter
from time import monotonic, perf_counter

from cube.appearance import frame_for, transform_frame
from cube.conversion import cubies_to_facelets
from cube.coordinates import FACE_NORMALS, pos_from_rc
from cube.cubie_model import Cubie
from cube.ghost import inverse_move
from cube.penrose_entry import FACES, VISIBLE, _solved_palettes
from solver.result import SolveResult, SolveStage


def _solve_corners(cube, cancel, progress):
    from solver.solver2 import solve_2x2

    # With no fixed centres, work in the grip of a corner that stays put.
    # Turning its side is equivalent to an opposite-face turn and a regrip.
    anchor = min(cube.cubies.values(), key=lambda piece: piece.home)
    grip = frame_for(anchor)
    inverse = tuple(zip(*grip))
    world = {normal: face for face, normal in FACE_NORMALS.items()}
    work = type(cube)({transform_frame(inverse, pos): Cubie(
        piece.home, transform_frame(inverse, pos),
        {transform_frame(inverse, normal): color for normal, color in piece.stickers.items()})
                       for pos, piece in cube.cubies.items()})
    faces = [index for index, face in enumerate(FACES)
             if sum(a * b for a, b in zip(FACE_NORMALS[face], anchor.home)) < 0]
    result = solve_2x2(work, cancel_event=cancel, progress_callback=progress, search_faces=faces)
    if result.success:
        remap = {face: world[transform_frame(grip, normal)] for face, normal in FACE_NORMALS.items()}
        result.moves = [remap[move[0]] + move[1:] for move in result.moves]
        result.stages = [SolveStage('penrose_corners', '彭罗斯角块还原', result.moves)]
    return result


def _edge_candidates(cubies, edge_colors):
    """Enumerate the legal six-colour interpretations of the same edges."""
    inventory = defaultdict(list)
    positions = defaultdict(list)
    for home, pair in enumerate(edge_colors):
        inventory[tuple(sorted(pair))].append(home)
    for slot, (home, flip) in enumerate(zip(cubies.ep, cubies.eo)):
        pair = edge_colors[home]
        observed = pair[::-1] if flip else pair
        positions[tuple(sorted(pair))].append((slot, observed))
    groups = []
    for kind, slots in positions.items():
        options = []
        for labels in permutations(inventory[kind]):
            flips = [[flip for flip in (0, 1) if edge_colors[home][::(1 - 2 * flip)] == visible]
                     for home, (_, visible) in zip(labels, slots)]
            options.extend(tuple((slot, home, flip) for (slot, _), home, flip in zip(slots, labels, row))
                           for row in product(*flips))
        groups.append(options)
    parity = cubies.corner_parity()
    for combination in product(*groups):
        edges = [0] * 12
        flips = [0] * 12
        for group in combination:
            for slot, home, flip in group:
                edges[slot], flips[slot] = home, flip
        if sum(flips) % 2:
            continue
        inv = sum(a > b for i, a in enumerate(edges) for b in edges[i+1:])
        if inv % 2 == parity:
            yield edges, flips


def _solve_edge_aliases(cube, cancelled, progress):
    from solver.solver3 import _build_cubestring, _tface, _tcubie, short_cubie_words, solve_3x3
    from twophase.coord import CoordCube
    from twophase.defs import edgeColor

    facelets = cubies_to_facelets(cube.cubies, 3)
    result = solve_3x3(facelets)
    if not result.success:
        from cube.penrose_entry import reconstruct

        legal = reconstruct(facelets, 3, cancel=cancelled)
        facelets = cubies_to_facelets(legal.cubies, 3)
        result = solve_3x3(facelets)
    if not result.success or len(result.moves) <= 12:
        return result
    model = _tface.FaceCube()
    model.from_string(_build_cubestring(facelets))
    cubies = model.to_cubie_cube()
    if cubies.verify() != _tcubie.CUBE_OK:
        return result
    visible = [VISIBLE[facelets[face][1][1]] for face in FACES]
    edge_colors = tuple(tuple(visible[color] for color in pair) for pair in edgeColor)
    candidates = []
    phase_one = {}
    for edges, flips in _edge_candidates(cubies, edge_colors):
        if cancelled():
            raise InterruptedError()
        candidate = _tcubie.CubieCube(cubies.cp, cubies.co, edges, flips)
        coords = CoordCube(candidate)
        key = coords.flip, coords.slice_sorted // 24
        depth = phase_one.get(key)
        if depth is None:
            depth = phase_one[key] = coords.get_depth_phase1()
        displaced = sum(home != i or flip for i, (home, flip) in enumerate(zip(edges, flips)))
        candidates.append((depth, displaced, candidate))
    candidates.sort(key=lambda row: row[:2])
    deadline = monotonic() + 1.4
    best = tuple(result.moves)
    if progress:
        progress({'label': 'solver.continuing', 'progress': 0.})
    for _, _, candidate in candidates[:36]:
        budget = min(.045, deadline - monotonic())
        if budget <= 0 or len(best) <= 13:
            break
        words = short_cubie_words(candidate, budget, cancelled, len(best) - 1, grips=(0, 3))
        for word in sorted(words, key=lambda w: (len(w), w)):
            if len(word) < len(best) and _replay(cube, word, cancelled):
                best = word
                break
    if best != tuple(result.moves):
        result.moves = list(best)
        result.move_count = len(best)
        result.message = 'solved'
        result.stages = [SolveStage('penrose_edges', '彭罗斯三色棱块还原', result.moves)]
    return result


def _replay(cube, word, cancelled):
    work = cube.clone()
    for move in word:
        if cancelled():
            raise InterruptedError()
        work.apply_move(move)
    return work.is_solved()


@lru_cache(maxsize=2)
def _shallow_model(n):
    if n == 4:
        from solver.normal_shallow import _model

        sites, _, _, turns, _, _ = _model(4)
        actions = tuple((move, pullback) for move, _, _, pullback in turns)
    else:
        from cube.cube3 import Cube3

        sites = tuple((pos_from_rc(n, face, r, c), FACE_NORMALS[face])
                      for face in FACES for r in range(n) for c in range(n))
        template = Cube3.solved()
        for i, (pos, normal) in enumerate(sites):
            template.cubies[pos].stickers[normal] = i
        actions = []
        for face in 'URFDLBMES':
            for suffix in ('', '2', "'"):
                move = face + suffix
                after = template.clone()
                after.apply_move(move)
                actions.append((move, itemgetter(*(after.cubies[p].stickers[d] for p, d in sites))))

    face_index = {FACE_NORMALS[face]: i for i, face in enumerate(FACES)}
    goals = {bytes(ord(palette[face_index[normal]]) for _, normal in sites): ()
             for palette in _solved_palettes()}
    shell = dict(goals)
    for state in goals:
        for move, pullback in actions:
            shell.setdefault(bytes(pullback(state)), (inverse_move(move),))
    return sites, tuple(actions), shell


def _solve_visible_shallow(cube, cancelled):
    sites, actions, shell = _shallow_model(cube.n)
    try:
        state = bytes(ord(VISIBLE[cube.cubies[pos].stickers[normal]]) for pos, normal in sites)
    except (KeyError, TypeError):
        return None
    if state in shell:
        word = shell[state]
        return word if _replay(cube, word, cancelled) else None
    best = None
    for first, apply_first in actions:
        if cancelled():
            raise InterruptedError()
        child = bytes(apply_first(state))
        for second, apply_second in actions:
            suffix = shell.get(bytes(apply_second(child)))
            if suffix is not None:
                word = (first, second, *suffix)
                if (best is None or len(word) < len(best)) and _replay(cube, word, cancelled):
                    best = word
    return best


def solve_penrose(cube, cancel, progress=None):
    started = perf_counter()
    if cancel.is_set():
        raise InterruptedError()
    if cube.is_solved():
        return SolveResult(True, [], 'solved', 0, 0, [])
    if cube.n in (3, 4):
        short = _solve_visible_shallow(cube, cancel.is_set)
        if short is not None:
            return SolveResult(True, list(short), 'solved', int((perf_counter() - started) * 1000),
                               len(short), [])
    if cube.n == 2:
        result = _solve_corners(cube, cancel, progress)
    elif cube.n == 3:
        result = _solve_edge_aliases(cube, cancel.is_set, progress)
    else:
        from solver.solver4 import solve_4x4

        # The visible rounding is attached to each real cubie. Searching in
        # a plain scratch cube enables the standard native inner-layer routes.
        work = cube.clone()
        del work.appearance_kind
        result = solve_4x4(work, cancel_event=cancel, progress_callback=progress, inner_turns=True)
        if not result.success and not cancel.is_set():
            result = solve_4x4(work, cancel_event=cancel, progress_callback=progress)
    if result.success and not _replay(cube, result.moves, cancel.is_set):
        raise ValueError('Penrose solution did not restore the physical shell')
    result.elapsed_ms = int((perf_counter() - started) * 1000)
    return result
