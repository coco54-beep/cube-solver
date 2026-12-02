"""State-based higher order solver using independent piece orbits.

The 3×3 core is solved first. Each wing orbit is then sorted with slice
commutators, and independent center orbits are sorted last. Solutions are
replayed on the original input before being returned to the UI.
"""
import time
from itertools import chain, groupby

from cube.colors import DEFAULT_COLORS
from cube.coordinates import get_d_maxc, FACE_NORMALS, FACE_AXIS_SIGN, coord_values, layer_values
from cube.cubie_model import Cubie
from cube.cube3 import Cube3
from cube.cube_n import CubeN
from cube.conversion import cubies_to_facelets
from solver.result import SolveResult, SolveStage
from solver import nxn_orbits as orbit


class CoreParityError(ValueError):
    """A legal odd-order middle slice has opposite corner/middle-edge parity."""


def canonical_cube(cube):
    work = cube.clone()
    if cube.n % 2:
        _, m = get_d_maxc(cube.n)
        mapping = {}
        for face, normal in FACE_NORMALS.items():
            pos = tuple(v * m for v in normal)
            color = work.cubies[pos].stickers.get(normal)
            if color is None or color in mapping:
                raise ValueError("nxn.error.fixed")
            mapping[color] = DEFAULT_COLORS[face]
        if set(mapping) != set(DEFAULT_COLORS.values()):
            raise ValueError("nxn.error.fixed")
        for cb in work.cubies.values():
            cb.stickers = {normal: mapping[color] for normal, color in cb.stickers.items()}
    return work


def core_facelets(cube):
    from solver.solver3 import _tface, _tcubie, _build_cubestring
    core = Cube3.solved()
    _, m = get_d_maxc(cube.n)
    for pos, cb in cube.cubies.items():
        if len(cb.stickers) == 3 or (cube.n % 2 and len(cb.stickers) == 2 and 0 in pos):
            small = tuple(0 if v == 0 else (1 if v > 0 else -1) for v in pos)
            core.cubies[small] = Cubie(small, small, dict(cb.stickers))
    faces = cubies_to_facelets(core.cubies, 3)
    fc = _tface.FaceCube()
    code = fc.from_string(_build_cubestring(faces))
    if code != _tcubie.CUBE_OK:
        raise ValueError("nxn.error.core")
    cc = fc.to_cubie_cube()
    if not cube.n % 2 and cc.corner_parity():
        # On even cubes the virtual middle edges are synthetic. Give them the
        # corner permutation's parity to form a legal 3×3 search problem.
        cc.ep[0], cc.ep[1] = cc.ep[1], cc.ep[0]
    if cc.verify() != _tcubie.CUBE_OK:
        if cube.n>=5 and cube.n%2 and cc.edge_parity()!=cc.corner_parity():
            cc.ep[0],cc.ep[1]=cc.ep[1],cc.ep[0]
            if cc.verify()==_tcubie.CUBE_OK:
                raise CoreParityError('nxn.error.core')
        raise ValueError("nxn.error.core")
    string = cc.to_facelet_cube().to_string()
    return {face: [[DEFAULT_COLORS[string[k * 9 + r * 3 + c]] for c in range(3)]
                   for r in range(3)] for k, face in enumerate(("U", "R", "F", "D", "L", "B"))}


def inspect_state(cube):
    """Validate visible piece identities, center color orbits, and the core."""
    work = canonical_cube(cube)
    core_facelets(work)
    wings = [ps for ps in orbit.orbits(work.n, 2) if len(ps) == 24]
    centers = [ps for ps in orbit.orbits(work.n, 1) if len(ps) == 24]
    for ps in wings:
        orbit.wing_permutation(work, ps)
    for ps in centers:
        orbit.center_permutation(work, ps)
    return work, wings, centers


def _compress(moves, n, *, inner_turns=False):
    # Removing a zero-turn axis block can bring two earlier blocks together.
    # Repeat until no further player moves disappear (strictly decreasing).
    current = list(moves)
    while True:
        compact = _compress_pass(current, n, inner_turns=inner_turns)
        if len(compact) == len(current):
            return compact
        current = compact


def _compress_pass(moves, n, *, inner_turns=False):
    from cube.notation import parse_move_full
    if inner_turns:
        from cube.ghost import band_token, custom_move
    result = []
    block_axis = None
    block = []
    values = sorted(coord_values(n), reverse=True)
    value_index = {value: i for i, value in enumerate(values)}
    suffix = {1: "", 2: "2", 3: "'"}

    def face_token(label, width, count):
        return (str(width) if width > 1 else '') + label + suffix[count]

    def flush():
        nonlocal block_axis, block
        if not block:
            return
        turns = [0] * n
        for layers, count, _ in block:
            for value in layers:
                index = value_index[value]
                turns[index] = (turns[index] + count) % 4

        # Same-axis layers commute. Encode the per-slice turn vector from both
        # outer faces and keep whichever direction needs fewer visible turns.
        face = {0: "R", 1: "U", 2: "F"}[block_axis]
        opposite = {0: "L", 1: "D", 2: "B"}[block_axis]
        alternatives = []

        prefix_ops = {}
        for width in range(1, n):
            count = (turns[width - 1] - turns[width]) % 4
            if count:
                prefix_ops[(face, width)] = count
        whole = turns[-1]
        if whole:
            key = (face, n - 1)
            prefix_ops[key] = (prefix_ops.get(key, 0) + whole) % 4
            prefix_ops[(opposite, 1)] = (-whole) % 4
        alternatives.append(prefix_ops)

        suffix_ops = {}
        for width in range(1, n):
            count = (turns[n - width] - turns[n - width - 1]) % 4
            if count:
                suffix_ops[(opposite, width)] = (-count) % 4
        whole = turns[0]
        if whole:
            key = (opposite, n - 1)
            suffix_ops[key] = (suffix_ops.get(key, 0) - whole) % 4
            suffix_ops[(face, 1)] = whole
        alternatives.append(suffix_ops)

        encoded = []
        for ops in alternatives:
            encoded.append([face_token(label, width, count)
                            for (label, width), count in sorted(ops.items()) if count])
        if inner_turns:
            intervals = []
            for count, group in groupby(range(n), key=turns.__getitem__):
                if not count:
                    continue
                layers = list(group)
                if len(layers) == n:
                    break
                if layers[0] == 0:
                    intervals.append(face_token(face, len(layers), count))
                elif layers[-1] == n - 1:
                    intervals.append(face_token(opposite, len(layers), (-count) % 4))
                else:
                    coordinates = tuple(values[i] for i in layers)
                    if 0 in coordinates:
                        break
                    intervals.append(band_token(block_axis, coordinates,
                                                {1: -90, 2: 180, 3: 90}[count]))
            else:
                encoded.append(intervals)
        compact = min(encoded, key=len)
        if len(compact) < len(block):
            result.extend(compact)
        else:
            result.extend(token for _, _, token in block)
        block_axis, block = None, []

    for move in moves:
        if move and move[0] in 'MES':
            # Physical middle slices preserve fixed centres. They cannot be
            # folded into the rigid wide-turn vector used below.
            flush()
            result.append(move)
            continue
        if inner_turns and move.startswith('@B'):
            _, (axis, layers), angle = custom_move(move)
            entry = layers, int(-angle / 90), move
        else:
            face, width, count = parse_move_full(move)
            if face not in FACE_AXIS_SIGN:
                flush()
                result.append(move)
                continue
            axis, sign = FACE_AXIS_SIGN[face]
            entry = layer_values(n, face, layers=width), sign * count, face_token(face, width, count)
        if block_axis is not None and axis != block_axis:
            flush()
        block_axis = axis
        block.append(entry)
    flush()
    return result


def solve_nxn(cube, cancel_event=None, progress_callback=None, optimize_shapes=True, *, direct_inner_turns=False):
    # Shape puzzles use the same core/wing prefix for both centre plans.
    # Compare the two centre suffixes inside one solve instead of solving the
    # whole puzzle twice.
    return _solve_nxn(cube, cancel_event, progress_callback,
                      compare_shape_centers=optimize_shapes, direct_inner_turns=direct_inner_turns)


def _solve_nxn(cube, cancel_event=None, progress_callback=None,short_shape_centers=False,
               compare_shape_centers=False, *, direct_inner_turns=False):
    started = time.perf_counter()
    all_moves, stages = [], []
    batch_centers = type(cube) is CubeN and cube.n >= 14
    inner_turns = batch_centers or direct_inner_turns
    centre_candidates = None

    def cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("nxn.cancelled")

    def emit(key, progress, **values):
        if progress_callback:
            from solver.messages import tr
            progress_callback({"stage": "nxn", "progress": progress,
                               "label": tr(key, **values)})

    def player_moves(atoms):
        return _compress(orbit.expand(atoms, work.n, inner_turns=inner_turns), work.n,
                         inner_turns=inner_turns)

    def apply(atoms):
        moves = player_moves(atoms)
        for move in moves:
            cancel()
            work.apply_move(move)
        all_moves.extend(moves)
        return moves

    try:
        cancel()
        emit("nxn.solving.inspect", .02)
        try:
            work, wings, centers = inspect_state(cube)
        except CoreParityError:
            # Independent physical middle slices can give a 5x5 (or larger
            # odd cube) a 3x3 core with odd edge parity. Correct it on the
            # real cube; do not silently swap entered edge colours.
            cancel()
            corrected=cube.clone();corrected.apply_move('M')
            work,wings,centers=inspect_state(corrected)
            all_moves.append('M')
            stages.append(SolveStage('nxn_core_parity','nxn.solving.core',['M']))
        emit("nxn.solving.core", .05)
        from solver.solver3 import solve_3x3
        core = solve_3x3(core_facelets(work))
        if not core.success:
            raise ValueError("nxn.error.core")
        for move in core.moves:
            cancel()
            work.apply_move(move)
        all_moves.extend(core.moves)
        stages.append(SolveStage("nxn_core", "nxn.solving.core", core.moves))
        wing_backup = None
        alternate_wings = None
        joint_wings = []
        for k, positions in enumerate(wings):
            cancel()
            emit("nxn.solving.wings", .12 + .38 * k / max(1, len(wings)),
                 i=k + 1, total=len(wings))
            before = len(all_moves)
            perm = orbit.wing_permutation(work, positions)
            if orbit.parity(perm):
                _, m = get_d_maxc(work.n)
                offset = next(abs(v) for v in positions[0] if abs(v) < m)
                apply([("R", offset, 1)])
                perm = orbit.wing_permutation(work, positions)
            targets = orbit.three_cycles(perm)
            if targets:
                base, start = orbit.primitive(work.n, positions, True, cancel)
                if getattr(work, "puzzle_kind", None) is None:
                    from solver.nxn_optimize import wing_atoms
                    algorithms = wing_atoms(work.n, positions, base, start, targets, cancel,
                                            inner_turns=inner_turns)
                    if direct_inner_turns and work.n == 5:
                        from solver.nxn_optimize import short_wing_plan, wing_followups5
                        prior = list(algorithms)
                        fallback = [atom for word in prior for atom in word]
                        plan = short_wing_plan(work.n, positions, base, start, perm, fallback, cancel)
                        other = short_wing_plan(work.n, positions, base, start, perm, fallback, cancel,
                                                reverse_ties=True)
                        # Reserve the extra search for substantial wing reductions.
                        if len(plan) >= 36:
                            followups = wing_followups5(work, positions, centers, base, start, perm,
                                                       (fallback, plan, other), cancel)
                            for trial_work, trial_moves in followups:
                                wing_stage = SolveStage('nxn_wings', 'nxn.solving.wings',
                                                        all_moves[before:] + trial_moves)
                                joint_wings.append((trial_work, all_moves + trial_moves,
                                                    stages + [wing_stage]))
                        algorithms = prior
                        if plan != fallback:
                            prior_work = work.clone()
                            prior_moves = [move for word in prior for move in player_moves(word)]
                            prior_work.apply_moves(prior_moves)
                            prior_stage = SolveStage('nxn_wings', 'nxn.solving.wings',
                                                     all_moves[before:] + prior_moves)
                            wing_backup = prior_work, all_moves + prior_moves, stages + [prior_stage]
                            algorithms = [plan]
                        if other != plan and other != fallback:
                            other_work = work.clone()
                            other_moves = player_moves(other)
                            other_work.apply_moves(other_moves)
                            if orbit.wing_permutation(other_work, positions) == list(range(len(positions))):
                                other_stage = SolveStage('nxn_wings', 'nxn.solving.wings',
                                                         all_moves[before:] + other_moves)
                                alternate_wings = other_work, all_moves + other_moves, stages + [other_stage]
                else:
                    algorithms = orbit.conjugates(work.n, positions, base, start, targets, cancel)
                for atoms in algorithms:
                    apply(atoms)
            if orbit.wing_permutation(work, positions) != list(range(len(positions))):
                raise RuntimeError("nxn.error.replay")
            stages.append(SolveStage("nxn_wings", "nxn.solving.wings", all_moves[before:]))
        def solve_center_orbits(strategies=(0,1,2)):
            for k, positions in enumerate(centers):
                cancel()
                emit("nxn.solving.centers", .5 + .46 * k / max(1, len(centers)),
                     i=k + 1, total=len(centers))
                before = len(all_moves)
                if getattr(work, "puzzle_kind", None) is None:
                    from solver.nxn_optimize import center_atoms
                    apply(center_atoms(work, positions, cancel,strategies=strategies))
                else:
                    if short_shape_centers:
                        from solver.nxn_optimize import identity_center_atoms
                        apply(identity_center_atoms(work,positions,cancel))
                    else:
                        targets = orbit.three_cycles(orbit.center_permutation(work, positions))
                        if targets:
                            base, start = orbit.primitive(work.n, positions, False, cancel)
                            for atoms in orbit.conjugates(work.n, positions, base, start, targets, cancel):
                                apply(atoms)
                stages.append(SolveStage("nxn_centers", "nxn.solving.centers", all_moves[before:]))

        if getattr(work, "puzzle_kind", None) == "mastermorphix" and work.n % 2:
            # Shape pieces expose the twist of each fixed odd-order center,
            # even though an ordinary cube solver treats those centers as
            # unoriented. The proven 3x3 supercenter macros correct those six
            # arrows and only disturb the movable centre orbits, so orient the
            # fixed centres first and sort the centre orbits once afterwards.
            from solver.mastermorphix import center_solution
            for _ in range(3):
                cancel()
                twists = work.center_twists()
                if not any(twists):
                    break
                correction = center_solution(twists)
                for move in correction:
                    cancel()
                    work.apply_move(move)
                all_moves.extend(correction)
                stages.append(SolveStage("nxn_center_orientation",
                                          "morphix.solving.centers", correction))
        if getattr(work,'puzzle_kind',None) is None:
            # Orbit-local savings can lose cancellations at stage boundaries.
            # Compare the complete centre suffix from the same core/wing state.
            from solver.nxn_optimize import center_atoms
            alternate_work=None if inner_turns else work.clone()
            alternate_moves=list(all_moves)
            alternate_stages=list(stages)
            batches = []
            def prepare_batches(wing_work, prefix, prefix_stages):
                try:
                    if batch_centers:
                        from solver.nxn_center_batches import prepare_centres
                        preparations = [prepare_centres(wing_work, cancel)]
                    else:
                        from solver.nxn_optimize import prepare_centres5
                        preparations = list(prepare_centres5(wing_work, centers, cancel))
                except (ImportError, ValueError):
                    # Batch preparation is optional. The isolated formulas
                    # still cover every case accepted by the colour solver.
                    pass
                else:
                    for preparation, prepared in preparations:
                        if preparation:
                            batch_moves = prefix + preparation
                            batch_stages = prefix_stages + [SolveStage('nxn_centers', 'nxn.solving.centers', preparation)]
                            batches.append((prepared, batch_moves, batch_stages))

            if batch_centers or (direct_inner_turns and work.n == 5):
                prepare_batches(work, all_moves, stages)
            if alternate_wings is not None:
                # A comparable wing word may leave an easier centre position.
                # Finish each reachable prefix before comparing total length.
                prepare_batches(*alternate_wings)
                batches.append(alternate_wings)
            for trial in joint_wings:
                prepare_batches(*trial)
                batches.append(trial)
            for k,positions in enumerate(centers):
                cancel()
                emit('nxn.solving.centers',.5+.46*k/max(1,len(centers)),i=k+1,total=len(centers))
                baseline,best=center_atoms(work,positions,cancel,return_options=True,
                                           inner_turns=inner_turns)
                if inner_turns:
                    # Isolated centre plans read disjoint groups. Build their
                    # words from the shared state and replay only the chosen
                    # complete candidate, with the others available to retry.
                    moves=player_moves(baseline)
                    all_moves.extend(moves)
                else:
                    moves=apply(baseline)
                stages.append(SolveStage('nxn_centers','nxn.solving.centers',moves))
                other=player_moves(best)
                if not inner_turns:
                    for move in other:
                        cancel();alternate_work.apply_move(move)
                alternate_moves.extend(other)
                alternate_stages.append(SolveStage('nxn_centers','nxn.solving.centers',other))
                for batch_work, batch_moves, batch_stages in batches:
                    remaining = center_atoms(batch_work, positions, cancel, inner_turns=True,
                                             weighted_labels=True)
                    short = player_moves(remaining)
                    batch_moves.extend(short)
                    batch_stages.append(SolveStage('nxn_centers', 'nxn.solving.centers', short))
            baseline_moves=_compress(all_moves,work.n,inner_turns=inner_turns)
            alternate_moves=_compress(alternate_moves,work.n,inner_turns=inner_turns)
            if inner_turns:
                centre_candidates = [(baseline_moves, stages), (alternate_moves, alternate_stages)]
                for _, batch_moves, batch_stages in batches:
                    compact_batch = _compress(batch_moves, work.n, inner_turns=True)
                    centre_candidates.append((compact_batch, batch_stages))
                if wing_backup is not None:
                    prior_work, prior_moves, prior_stages = wing_backup
                    prior_options = [(prior_moves[:], prior_stages[:]), (prior_moves, prior_stages)]
                    for positions in centers:
                        options = center_atoms(prior_work, positions, cancel, return_options=True,
                                               inner_turns=True)
                        for (moves, route_stages), option in zip(prior_options, options):
                            centre_moves = player_moves(option)
                            moves.extend(centre_moves)
                            route_stages.append(SolveStage('nxn_centers', 'nxn.solving.centers', centre_moves))
                    centre_candidates.extend((_compress(moves, work.n, inner_turns=True), route_stages)
                                             for moves, route_stages in prior_options)
                if direct_inner_turns and work.n == 5 and len(centers) == 2:
                    # The last two words fix disjoint centre orbits. Try the
                    # other order to expose cancellations at both boundaries.
                    for moves, route_stages in tuple(centre_candidates):
                        cancel()
                        reordered = route_stages[:-2] + route_stages[-2:][::-1]
                        tokens = chain.from_iterable(stage.moves for stage in reordered)
                        reordered_moves = _compress(tokens, work.n, inner_turns=True)
                        if len(reordered_moves) < len(moves):
                            centre_candidates.append((reordered_moves, reordered))
                centre_candidates.sort(key=lambda candidate: len(candidate[0]))
            elif alternate_work.is_solved() and len(alternate_moves)<len(baseline_moves):
                all_moves[:]=alternate_moves
                stages[:]=alternate_stages
                work=alternate_work
        else:
            # Both centre plans start after the same core, wing and fixed-centre
            # prefix. Build the alternative suffix from a clone, then pick the
            # shorter complete word. This avoids a second full reduction.
            prefix_work = work.clone()
            prefix_moves = list(all_moves)
            prefix_stages = list(stages)
            solve_center_orbits()
            if compare_shape_centers:
                try:
                    from solver.nxn_optimize import identity_center_atoms
                    alternate_work = prefix_work.clone()
                    alternate_moves = list(prefix_moves)
                    alternate_stages = list(prefix_stages)
                    for k, positions in enumerate(centers):
                        cancel()
                        emit('nxn.solving.centers', .5 + .46 * k / max(1, len(centers)),
                             i=k + 1, total=len(centers))
                        other = _compress(orbit.expand(
                            identity_center_atoms(alternate_work, positions, cancel),
                            alternate_work.n), alternate_work.n)
                        for move in other:
                            cancel()
                            alternate_work.apply_move(move)
                        alternate_moves.extend(other)
                        alternate_stages.append(SolveStage('nxn_centers',
                                                            'nxn.solving.centers', other))
                    baseline_moves = _compress(all_moves, work.n)
                    alternate_moves = _compress(alternate_moves, alternate_work.n)
                    if alternate_work.is_solved() and len(alternate_moves) < len(baseline_moves):
                        all_moves[:] = alternate_moves
                        stages[:] = alternate_stages
                        work = alternate_work
                except (ValueError, RuntimeError):
                    # Keep the already verified baseline centres.
                    pass
        emit("nxn.solving.replay", .98)
        if centre_candidates is None:
            if not work.is_solved():
                raise RuntimeError("nxn.error.replay")
            centre_candidates = [(_compress(all_moves, work.n, inner_turns=inner_turns), stages)]
        for moves, candidate_stages in centre_candidates:
            replay = cube.clone()
            for move in moves:
                cancel()
                replay.apply_move(move)
            if replay.is_solved():
                stages = candidate_stages
                break
        else:
            raise RuntimeError("nxn.error.replay")
        emit("nxn.solving.done", 1)
        return SolveResult(True, moves, "", int((time.perf_counter() - started) * 1000),
                           len(moves), stages)
    except Exception as exc:
        key = str(exc)
        message = key
        if key.startswith("nxn."):
            try:
                from solver.messages import tr
            except ImportError:
                # A solver-only process has no Kivy UI/translator installed.
                pass
            else:
                message = tr(key)
        return SolveResult(False, [], message, int((time.perf_counter() - started) * 1000), 0, [])
