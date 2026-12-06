"""Solve Mastermorphix cubies and the six visible center orientations.

The basic center-only generators follow Jaap Scherphuis's Supergroup construction:
https://www.jaapsch.net/puzzles/theory.htm (Supergroup).
Repeated turn sequences cover additional combinations of center twists.
All generators are conjugated by proper cube rotations, never reflection.
"""

from functools import lru_cache
from heapq import heappop, heappush
import time

from cube.mastermorphix import (
    MastermorphixCube, ROTATIONS, transform, normalize_input,
    position_kind, piece_colors, equivalent_placements,
)
from cube.coordinates import FACE_NORMALS, FACE_AXIS_SIGN
from cube.conversion import cubies_to_facelets
from cube.notation import parse_move_str
from solver.result import SolveResult, SolveStage


@lru_cache(maxsize=1024)
def _outer_turn(move):
    face, _, count = parse_move_str(move, allow_wide=False)
    return face, FACE_AXIS_SIGN[face][0], count


_FACE_COUNT_MOVE = {(_f, _c): _f + ("" if _c == 1 else ("2" if _c == 2 else "'"))
                    for _f in "URFDLB" for _c in (1, 2, 3)}


def _compact_moves(moves):
    """Combine outer-face turns, commuting opposite faces within one axis.

    This preserves the shaped pieces and visible center frames. It never
    substitutes wide turns or whole-puzzle rotations.
    """
    blocks = []
    for move in moves:
        face, axis, count = _outer_turn(move)
        if not blocks or blocks[-1][0] != axis:
            blocks.append((axis, {}))
        counts = blocks[-1][1]
        counts[face] = (counts.get(face, 0) + count) % 4
        if not counts[face]:
            del counts[face]
        if not counts:
            blocks.pop()
    return [_FACE_COUNT_MOVE[(face, count)]
            for _, counts in blocks for face, count in counts.items()]


@lru_cache(maxsize=2)
def _center_generators(extended=True):
    face_for_normal = {n: face for face, n in FACE_NORMALS.items()}
    pair = "R L' F B' U D' R' U' D F' B R' L U".split()
    half = "R L U2 R' L' U R L U2 R' L' U".split()
    # Each word returns every edge and corner after the specified repeats.
    # The six fixed centers can accumulate several twists in the same word.
    repeated = (
        ("U F' B' D2 L2 D", 3),
        ("U F2 D2 B D2 F2", 3),
        ("U R2 F2 R2 U B2", 3),
        ("U R F' B' L D", 3),
        ("U R L' F2 B2 D'", 3),
        ("U R2 F2 D' R2 F2", 3),
        ("U D L2 U' D' B2", 3),
        ("U2 R2 F2 D2 F2 R2", 3),
        ("U F B D", 6),
    )
    if extended:
        algorithms = tuple(word.split() * repeats for word, repeats in repeated)
        generators = {delta: set(words) for delta, words in _center_generators(False).items()}
    else:
        algorithms = (pair, half)
        generators = {}
    baseline = MastermorphixCube.solved()

    def retain(delta, moves):
        moves = tuple(_compact_moves(moves))
        generators.setdefault(delta, set()).add(moves)

    for frame in ROTATIONS:
        mapping = {f: face_for_normal[transform(frame, n)] for f, n in FACE_NORMALS.items()}
        for algorithm in algorithms:
            moves = tuple(mapping[m[0]] + m[1:] for m in algorithm)
            probe = MastermorphixCube.solved()
            probe.apply_moves(moves)
            # A bad notation convention must fail rather than corrupt a solve.
            if any(c.home != c.pos or c.stickers != baseline.cubies[p].stickers
                   for p, c in probe.cubies.items()):
                raise RuntimeError("Center generator changed movable pieces")
            delta = probe.center_twists()
            retain(delta, moves)
            inverse = tuple(m[0] + ("2" if m.endswith("2") else ("" if m.endswith("'") else "'"))
                            for m in reversed(moves))
            retain(tuple((-v) % 4 for v in delta), inverse)
    return {delta: tuple(sorted(words, key=lambda word: (len(word), word)))
            for delta, words in generators.items()}


@lru_cache(maxsize=2)
def _center_paths(extended):
    generators = _center_generators(extended)
    zero = (0,) * 6
    paths = {zero: None}
    costs = {zero: 0}
    queue = [(0, zero)]
    while queue:
        cost, state = heappop(queue)
        if cost != costs[state]:
            continue
        for delta, alternatives in generators.items():
            moves = alternatives[0]
            nxt = tuple((a+b) % 4 for a, b in zip(state, delta))
            candidate_cost = cost + len(moves)
            if candidate_cost < costs.get(nxt, float("inf")):
                costs[nxt] = candidate_cost
                paths[nxt] = (state, moves)
                heappush(queue, (candidate_cost, nxt))
    if len(paths) != 2048:
        raise RuntimeError("Center generators do not cover the supercube subgroup")
    return paths


@lru_cache(maxsize=4096)
def _center_chunks(twists, extended):
    target = tuple((-v) % 4 for v in twists)
    paths = _center_paths(extended)
    if target not in paths:
        raise ValueError("Invalid center orientation parity")
    chunks = []
    while paths[target] is not None:
        previous, moves = paths[target]
        delta = tuple((a-b) % 4 for a, b in zip(target, previous))
        chunks.append((delta, moves))
        target = previous
    return tuple(reversed(chunks))


@lru_cache(maxsize=2048)
def _center_solution(twists):
    options = (tuple(_compact_moves(move for _, chunk in _center_chunks(twists, extended)
                                    for move in chunk))
               for extended in (False, True))
    return min(options, key=len)


def center_solution(twists):
    # Cache immutable words; callers always receive their own mutable list.
    return list(_center_solution(tuple(twists)))


def _join_centers(pieces, twists, deadline, cancelled):
    """Try orders and equivalent spellings of both center plans.

    Their effects commute on the fixed centers. A bounded beam for each subset
    keeps more distinct formula endings, allowing cancellations at macro joins
    and at the join with the movable-piece solution. Always retain the basic
    weighted path, even if this optional search runs out of time.
    """
    twists = tuple(twists)
    centers = center_solution(twists)
    best = (tuple(_compact_moves(list(pieces) + centers)), tuple(centers))
    classic = _center_chunks(twists, False)
    extended = _center_chunks(twists, True)
    if not classic:
        return best
    for chunks in (classic, extended):
        suffix = tuple(move for _, chunk in chunks for move in chunk)
        joined = tuple(_compact_moves(tuple(pieces) + suffix))
        if len(joined) < len(best[0]):
            best = joined, suffix
    if extended == classic:
        return _join_center_chunks(pieces, classic, best, deadline, cancelled,
                                   _center_generators(True))
    classic_deadline = (time.perf_counter() + deadline) / 2
    best = _join_center_chunks(pieces, classic, best, classic_deadline, cancelled,
                               _center_generators(False))
    return _join_center_chunks(pieces, extended, best, deadline, cancelled,
                               _center_generators(True))


def _join_center_chunks(pieces, chunks, best, deadline, cancelled, generators):
    full_mask = (1 << len(chunks)) - 1
    beams = {0: [(tuple(pieces), ())]}
    for mask in range(full_mask):
        cancelled()
        if time.perf_counter() >= deadline:
            break
        for word, suffix in beams.get(mask, ()):
            for index, (delta, _) in enumerate(chunks):
                if mask & (1 << index):
                    continue
                next_mask = mask | (1 << index)
                for macro in generators[delta]:
                    if time.perf_counter() >= deadline:
                        return best
                    joined = tuple(_compact_moves(word + macro))
                    next_suffix = suffix + macro
                    if next_mask == full_mask:
                        if len(joined) < len(best[0]):
                            best = (joined, next_suffix)
                        continue
                    beam = beams.setdefault(next_mask, [])
                    if any(existing[0] == joined for existing in beam):
                        continue
                    beam.append((joined, next_suffix))
                    beam.sort(key=lambda entry: (len(entry[0]), entry[0]))
                    del beam[8:]
    return best


def _equivalent_cubes(work, deadline, cancelled):
    """Yield legal virtual labelings with exactly the same visible geometry.

    Three-cycles of same-color wedges preserve permutation parity. Paired
    invisible twists of the small triangles can preserve corner twist sum.
    Every proposed labeling is checked against the 3x3 constraints.
    """
    from solver.solver3 import verify_3x3

    def legal(trial):
        return verify_3x3(cubies_to_facelets(trial.cubies, 3))[0]

    groups = {}
    for piece in work.cubies.values():
        if position_kind(piece.pos) == "edge":
            groups.setdefault(piece_colors(piece.home, work.palette), []).append(piece)
    for group in groups.values():
        cancelled()
        if time.perf_counter() >= deadline:
            return
        if len(group) != 3:
            continue
        options = [equivalent_placements(piece, work.palette) for piece in group]
        for shift in (1, 2):
            trial = work.clone()
            for index, piece in enumerate(group):
                home = group[(index + shift) % 3].home
                replacement = next((c for c in options[index] if c.home == home), None)
                if replacement is None:
                    break
                trial.cubies[piece.pos] = replacement
            else:
                if legal(trial):
                    yield trial
    triangles = [piece for piece in work.cubies.values()
                 if position_kind(piece.pos) == "corner"
                 and len(piece_colors(piece.home, work.palette)) == 1]
    for index, first in enumerate(triangles):
        cancelled()
        if time.perf_counter() >= deadline:
            return
        first_options = [c for c in equivalent_placements(first, work.palette)
                         if c.home == first.home and c.frame != first.frame]
        for second in triangles[index + 1:]:
            if time.perf_counter() >= deadline:
                return
            second_options = [c for c in equivalent_placements(second, work.palette)
                              if c.home == second.home and c.frame != second.frame]
            for a in first_options:
                for b in second_options:
                    trial = work.clone()
                    trial.cubies[first.pos], trial.cubies[second.pos] = a, b
                    if legal(trial):
                        yield trial


@lru_cache(maxsize=12)
def piece_equivalence_classes(n, sticker_count):
    """Group pieces in each orbit whose full shapes and paints can coincide."""
    from solver.nxn_orbits import orbits

    solved = MastermorphixCube.solved(n=n)
    classes = {}
    for positions in orbits(n, sticker_count):
        if len(positions) != 24:
            continue
        orbit_positions = set(positions)
        for position in positions:
            if position not in classes:
                label = len(classes)
                for piece in equivalent_placements(solved.cubies[position], solved.palette, n):
                    if piece.home in orbit_positions:
                        classes[piece.home] = label
    return classes


def _shorten_four(cube, best, cancel_event, progress_callback, *, piece_classes=None,
                  compare_body_centres=False):
    """Compare 4×4 reductions after restoring exact centre identities."""
    from cube.cube4 import Cube4
    from cube.cubie_model import Cubie
    from solver import nxn_orbits as orbit
    from solver.messages import tr
    from solver.nxn_optimize import center_atoms
    from solver.reduction.center_solver import CenterSolveError, solve_centers, solve_centers_variant
    from solver.reduction.parity import apply_parity_fixes
    from solver.reduction.reduced_cube import build_reduced_facelets
    from solver.reduction.rotated_pairing import pairing_routes
    from solver.solver3 import solve_3x3
    from solver.solver_n import _compress

    def cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError()

    started = time.perf_counter()
    baseline_ms = best.elapsed_ms
    virtual = Cube4({p: Cubie(piece.home, p, dict(piece.stickers))
                     for p, piece in cube.cubies.items()})
    centers, = orbit.orbits(4, 1)
    classes = piece_equivalence_classes(4, 1) if piece_classes is None else piece_classes
    seen = set()
    endings = {}
    reductions = []

    def finish_prefix(prefix):
        nonlocal best
        work = cube.clone()
        work.apply_moves(prefix)
        if work.is_solved():
            tails = ((),)
        else:
            tails = [center_atoms(work, centers, cancel, inner_turns=True,
                                  weighted_labels=True, exact_pieces=True)]
            try:
                tails.append(center_atoms(work, centers, cancel, inner_turns=True,
                                          weighted_labels=True, piece_classes=classes))
            except ValueError:
                cancel()
        shortest = float('inf')
        for atoms in tails:
            tail = _compress(orbit.expand(atoms, 4, inner_turns=True), 4, inner_turns=True)
            moves = _compress(prefix + tail, 4, inner_turns=True)
            shortest = min(shortest,len(moves))
            if best.success and len(moves) >= best.move_count:
                continue
            replay = cube.clone()
            replay.apply_moves(moves)
            if replay.is_solved():
                stages = [SolveStage("morphix_pieces", "morphix.solving.pieces", prefix),
                          SolveStage("morphix_centers", "morphix.solving.centers", tail)]
                if moves != prefix + tail:
                    stages = [SolveStage("morphix_optimized", "morphix.solving.optimized", moves)]
                best = SolveResult(True, moves, "", 0, len(moves), stages)
        return shortest

    for trial in range(4):
        cancel()
        if progress_callback:
            progress_callback({"label": tr("morphix.solving.optimizing"), "progress": .55 + .11 * trial})
        try:
            centre_moves = (solve_centers_variant(virtual, trial, cancel_event=cancel_event)
                            if trial else solve_centers(virtual, cancel_event=cancel_event))
        except (CenterSolveError, OSError):
            cancel()
            continue
        key = tuple(centre_moves)
        if key in seen:
            continue
        seen.add(key)
        centred = virtual.clone()
        centred.apply_moves(centre_moves)
        for wing_moves in pairing_routes(centred, cancel_event, width=32, short_exchanges=True, limit=2):
            cancel()
            paired = centred.clone()
            paired.apply_moves(wing_moves)
            try:
                parity_moves = [token for word in apply_parity_fixes(paired, cancel_event)
                                for token in word.split()]
                paired.apply_moves(parity_moves)
                facelets = build_reduced_facelets(paired)
                key = tuple(color for grid in facelets.values() for row in grid for color in row)
                if key not in endings:
                    endings[key] = solve_3x3(facelets, timeout=.15)
                finish = endings[key]
                if not finish.success:
                    continue
                leading = centre_moves + wing_moves + parity_moves
                prefix = _compress(leading + finish.moves, 4, inner_turns=True)
                length = finish_prefix(prefix)
                if compare_body_centres:
                    reductions.append((length,_compress(leading,4,inner_turns=True),facelets))
            except ValueError:
                cancel()
                continue
    for _,leading,facelets in sorted(reductions,key=lambda row:row[0])[:2]:
        for word in _four_body_choices(cube,leading,facelets,centers,classes,cancel):
            try:
                finish_prefix(_compress(leading + list(word),4,inner_turns=True))
            except ValueError:
                cancel()
    cancel()
    best.elapsed_ms = baseline_ms + int((time.perf_counter() - started) * 1000)
    return best


def _four_body_choices(cube, leading, facelets, centres, classes, cancel):
    """Prefer reduced 3×3 words that leave fewer misplaced shaped centres."""
    from cube.coordinates import TURNS
    from solver.solver3 import short_body_words

    work = cube.clone()
    work.apply_moves(leading)
    costs = {}
    for face,(axis,sign) in FACE_AXIS_SIGN.items():
        slots = [p for p in centres if p[axis] == 3 * sign]
        group = [classes[work.cubies[p].home] for p in slots]
        costs[face] = []
        for _ in range(4):
            costs[face].append(sum(label != classes[p] for p,label in zip(slots,group)))
            slots = [TURNS[face](*p) for p in slots]

    def rank(word):
        twists = dict.fromkeys(costs,0)
        for move in word:
            face,_,count = _outer_turn(move)
            twists[face] = (twists[face] + count) % 4
        return len(word) + 4*sum(costs[f][twist] for f,twist in twists.items()),word

    def cancelled():
        cancel()
        return False

    return sorted(short_body_words(facelets,.18,cancelled),key=rank)[:5]


def solve_mastermorphix(cube, cancel_event=None, progress_callback=None,
                       optimization_budget=2.5):
    """Compare full solves within an additional, best-effort search budget.

    The bundled two-phase timeout is soft: a call can overrun its allowance
    while finding its first solution. Always keep the best completed result.
    This is a bounded improvement search, not a globally optimal solver.
    """
    if cube.n != 3:
        def solve_and_check(solver, *args, **kwargs):
            result = solver(*args, **kwargs)
            if not result.success:
                return result
            replay = cube.clone()
            replay.apply_moves(result.moves)
            if replay.is_solved():
                return result
            from solver.messages import tr
            return SolveResult(False, [], tr("morphix.error.orientation"),
                               result.elapsed_ms, 0, [])

        if cube.n == 2:
            from cube.cube2 import Cube2
            from solver.solver2 import solve_2x2
            return solve_and_check(solve_2x2,
                                   Cube2({p: c.clone() for p, c in cube.cubies.items()}),
                                   cancel_event=cancel_event)
        # Higher-order shapes need exact piece identities; color-only solvers
        # can leave same-color Mastermorphix pieces in the wrong positions.
        from solver.solver_n import solve_nxn
        compare_four = cube.n == 4 and cube.supports_inner_bands
        report = progress_callback
        if compare_four and progress_callback is not None:
            def report(update):
                if update["progress"] < 1.:
                    progress_callback({**update, "progress": .55 * update["progress"]})

        result = solve_nxn(cube, cancel_event=cancel_event, progress_callback=report,
                           direct_inner_turns=cube.supports_inner_bands)
        if compare_four and result.success and result.move_count > 72:
            result = _shorten_four(cube, result, cancel_event, progress_callback)
        if (cube.supports_inner_bands and not result.success
                and (cancel_event is None or not cancel_event.is_set())):
            return solve_nxn(cube, cancel_event=cancel_event, progress_callback=progress_callback)
        if compare_four and result.success and progress_callback is not None:
            from solver.messages import tr
            progress_callback({"label": tr("nxn.solving.done"), "progress": 1.})
        return result

    from solver.solver3 import solve_3x3
    started = time.perf_counter()

    def cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("cancelled")

    cancelled()
    work = normalize_input(cube)
    if work.is_solved():
        return SolveResult(True, [], "", int((time.perf_counter()-started)*1000), 0, [])
    if progress_callback:
        progress_callback({"label": "morphix.solving.pieces", "progress": .1})
    # Start the optional whole-puzzle search from a stronger 3x3 seed. The
    # two-phase solver first looks for <=18 and <=19 HTM solutions, then falls
    # back to its normal <=20 search, so the baseline is still always a solve.
    result = solve_3x3(cubies_to_facelets(work.cubies, 3), minimize=True)
    if not result.success:
        return result
    cancelled()
    if progress_callback:
        progress_callback({"label": "morphix.solving.centers", "progress": .5})

    def complete(piece_moves, join_deadline=None):
        trial = work.clone()
        pieces = _compact_moves(piece_moves)
        trial.apply_moves(pieces)
        twists = trial.center_twists()
        centers = center_solution(twists)
        if join_deadline is None:
            moves = _compact_moves(pieces + centers)
        else:
            moves, centers = _join_centers(pieces, twists, join_deadline, cancelled)
            moves, centers = list(moves), _compact_moves(centers)
        return moves, pieces, centers

    best = complete(result.moves)

    def retain_proposal(proposal):
        nonlocal best
        if len(proposal[0]) >= len(best[0]):
            return
        check = cube.clone()
        check.apply_moves(proposal[0])
        if check.is_solved():
            best = proposal

    deadline = time.perf_counter() + max(0., optimization_budget)
    if time.perf_counter() < deadline:
        retain_proposal(complete(result.moves, min(deadline, time.perf_counter() + .12)))

    def searches():
        yield work, (), 18
        variants = iter(_equivalent_cubes(work, deadline, cancelled))
        # Alternate geometry-equivalent labels with the existing pre-turn
        # searches so neither class consumes the entire optional budget.
        for face in "URFDLB":
            variant = next(variants, None)
            if variant is not None:
                yield variant, (), 20
            yield work, (face,), 20
        for variant in variants:
            yield variant, (), 20

    def search_key(facelets, target):
        return (target, tuple(color for face in "URFDLB"
                              for row in facelets[face] for color in row))

    solved_searches = {search_key(cubies_to_facelets(work.cubies, 3), 20): result}
    if result.moves:
        for index, (labeling, prefix, target) in enumerate(searches()):
            cancelled()
            remaining = deadline - time.perf_counter()
            if remaining <= 0 or not best[0]:
                break
            if progress_callback:
                progress_callback({"label": "morphix.solving.optimizing",
                                   "progress": min(.9, .6 + .015 * index)})
            trial = labeling.clone()
            trial.apply_moves(prefix)
            facelets = cubies_to_facelets(trial.cubies, 3)
            key = search_key(facelets, target)
            candidate = solved_searches.get(key)
            if candidate is None:
                candidate = solve_3x3(facelets, max_length=target,
                                      timeout=min(.25, remaining))
                solved_searches[key] = candidate
            cancelled()
            if not candidate.success:
                continue
            proposal = complete(list(prefix) + candidate.moves,
                                min(deadline, time.perf_counter() + .08))
            retain_proposal(proposal)

    moves, pieces, centers = best
    cancelled()
    check = cube.clone()
    check.apply_moves(moves)
    if not check.is_solved():
        raise RuntimeError("Mastermorphix shape/color verification failed")
    # Cross-stage cancellations can erase the original phase boundary.
    if moves == pieces + centers:
        stages = [SolveStage("morphix_pieces", "morphix.solving.pieces", pieces),
                  SolveStage("morphix_centers", "morphix.solving.centers", centers)]
    else:
        stages = [SolveStage("morphix_optimized", "morphix.solving.optimized", moves)]
    return SolveResult(True, moves, "", int((time.perf_counter()-started)*1000), len(moves),
                       stages)
