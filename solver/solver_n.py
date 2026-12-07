"""State-based higher order solver using independent piece orbits.

The 3×3 core is solved first. Each wing orbit is then sorted with slice
commutators, and independent center orbits are sorted last. Solutions are
replayed on the original input before being returned to the UI.
"""
import time
from functools import lru_cache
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


def _face_token(label, width, count):
    return (str(width) if width > 1 else '') + label + ('', '', '2', "'")[count]


@lru_cache(maxsize=2048)
def _turn_entry(n, inner_turns, move):
    # Move words from nearby search branches frequently repeat the same turns.
    from cube.notation import parse_move_full

    if inner_turns and move.startswith('@B'):
        from cube.ghost import custom_move

        _, (axis, layers), angle = custom_move(move)
        return axis, (layers, int(-angle / 90), move)
    face, width, count = parse_move_full(move)
    if face not in FACE_AXIS_SIGN:
        return None
    axis, sign = FACE_AXIS_SIGN[face]
    return axis, (tuple(layer_values(n, face, layers=width)), sign * count,
                  _face_token(face, width, count))


@lru_cache(maxsize=4096)
def _axis_word(values, axis, turns, inner_turns):
    # Same-axis layers commute. Reuse the encoding of their net effect,
    # irrespective of the individual words that reached this turn vector.
    n = len(values)
    face = 'RUF'[axis]
    opposite = 'LDB'[axis]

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

    encoded = [tuple(_face_token(label, width, count)
                     for (label, width), count in sorted(ops.items()) if count)
               for ops in (prefix_ops, suffix_ops)]
    if inner_turns:
        from cube.ghost import band_token

        intervals = []
        for count, group in groupby(range(n), key=turns.__getitem__):
            if not count:
                continue
            layers = list(group)
            if len(layers) == n:
                break
            if layers[0] == 0:
                intervals.append(_face_token(face, len(layers), count))
            elif layers[-1] == n - 1:
                intervals.append(_face_token(opposite, len(layers), (-count) % 4))
            else:
                coordinates = tuple(values[i] for i in layers)
                if 0 in coordinates:
                    break
                intervals.append(band_token(axis, coordinates, {1: -90, 2: 180, 3: 90}[count]))
        else:
            encoded.append(tuple(intervals))
    return min(encoded, key=len)


def _compress_pass(moves, n, *, inner_turns=False):
    result = []
    block_axis = None
    block = []
    values = tuple(sorted(coord_values(n), reverse=True))
    value_index = {value: i for i, value in enumerate(values)}

    def flush():
        nonlocal block_axis, block
        if not block:
            return
        turns = [0] * n
        for layers, count, _ in block:
            for value in layers:
                index = value_index[value]
                turns[index] = (turns[index] + count) % 4

        compact = _axis_word(values, block_axis, tuple(turns), inner_turns)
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
        parsed = _turn_entry(n, inner_turns, move)
        if parsed is None:
            flush()
            result.append(move)
            continue
        axis, entry = parsed
        if block_axis is not None and axis != block_axis:
            flush()
        block_axis = axis
        block.append(entry)
    flush()
    return result


def _reorder_centre_stages(stages, centre_count, n, cancel):
    """Join independent centre-orbit words at boundaries that cancel."""
    prefix = stages[:-centre_count]
    centres = [stage for stage in stages[-centre_count:] if stage.moves]
    if len(centres) < 2:
        return None
    words = [list(chain.from_iterable(stage.moves for stage in prefix)),
             *(stage.moves for stage in centres)]
    heads = [word[:8] for word in words]
    ends = [word[-8:] for word in words]

    def axis(move):
        entry = None if move[0] in 'MES' else _turn_entry(n, True, move)
        return entry[0] if entry is not None else None

    head_axes = [axis(head[0]) if head else None for head in heads]
    weights = {}
    for left, suffix in enumerate(ends):
        cancel()
        if not suffix or (last_axis := axis(suffix[-1])) is None:
            continue
        for right, head in enumerate(heads[1:], 1):
            if left == right or last_axis != head_axes[right]:
                continue
            saving = len(suffix) + len(head) - len(_compress(suffix + head, n, inner_turns=True))
            if saving > 0:
                weights[left, right] = saving
    if not weights:
        return None

    count = len(words)
    best = None
    for direction in (1, -1):
        cancel()
        roots = list(range(count))
        outgoing, incoming = {}, set()

        def root(index):
            while roots[index] != index:
                index = roots[index]
            return index

        ranked = sorted(weights, key=lambda edge: (-weights[edge], direction * edge[1], edge[0]))
        for left, right in ranked:
            if left not in outgoing and right not in incoming and root(left) != root(right):
                outgoing[left] = right
                incoming.add(right)
                roots[root(right)] = root(left)
        order = []
        for index in range(count):
            if index in incoming:
                continue
            order.append(index)
            while order[-1] in outgoing:
                order.append(outgoing[order[-1]])
        moves = _compress(list(chain.from_iterable(words[i] for i in order)), n, inner_turns=True)
        if best is None or len(moves) < len(best[0]):
            best = moves, prefix + [centres[i - 1] for i in order[1:]]
    return best


_WIDE_CENTRE_MIN_ORDER = 12


def _morphix_centre_orientation(work, cancel):
    """Restore the six visible fixed-centre orientations on odd orders."""
    if work.n % 2 == 0:
        return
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
        yield correction


def _morphix_wing_followup(work, wings, prefix, stages, player_moves, cancel):
    """Build another wing prefix using physically interchangeable pieces."""
    from solver.mastermorphix import piece_equivalence_classes
    from solver.nxn_optimize import equivalent_wing_permutations, short_wing_plan, wing_atoms

    classes = piece_equivalence_classes(work.n, 2)
    centres = piece_equivalence_classes(work.n, 1)
    for positions in wings:
        cancel()
        perm = orbit.wing_permutation(work, positions)
        parity_moves = []
        if orbit.parity(perm):
            _, maximum = get_d_maxc(work.n)
            offset = next(abs(v) for v in positions[0] if abs(v) < maximum)
            parity_moves = player_moves([('R', offset, 1)])
            work.apply_moves(parity_moves)
            perm = orbit.wing_permutation(work, positions)
        base, start = orbit.primitive(work.n, positions, True, cancel)
        best = None
        for assignment in chain((perm,), equivalent_wing_permutations(positions, perm, classes)):
            cycles = orbit.three_cycles(assignment)
            moves = []
            if cycles:
                fallback = list(chain.from_iterable(wing_atoms(work.n, positions, base, start, cycles,
                                                              cancel, inner_turns=True)))
                atoms = short_wing_plan(work.n, positions, base, start, assignment, fallback, cancel)
                moves = player_moves(atoms)
            trial = work.clone()
            trial.apply_moves(moves)
            if any(classes[trial.cubies[p].home] != classes[p] for p in positions):
                continue
            wrong_centres = sum(centres[trial.cubies[p].home] != label for p, label in centres.items())
            rank = len(moves) + 2 * wrong_centres, len(moves)
            if best is None or rank < best[0]:
                best = rank, trial, moves
        if best is None:
            raise ValueError('Wing shape replay failed')
        _, work, moves = best
        complete = parity_moves + moves
        prefix.extend(complete)
        stages.append(SolveStage('nxn_wings', 'nxn.solving.wings', complete))
    for correction in _morphix_centre_orientation(work, cancel):
        prefix.extend(correction)
        stages.append(SolveStage('nxn_center_orientation', 'morphix.solving.centers', correction))
    return work, prefix, stages


def _morphix_centre_candidates(work, centres, prefix, prefix_stages, cancel, emit=None):
    """Compare shape-safe centre plans from the same restored core and wings."""
    from solver.mastermorphix import piece_equivalence_classes
    from solver.nxn_optimize import center_atoms, identity_center_atoms

    n = work.n

    def original(state, positions):
        targets = orbit.three_cycles(orbit.center_permutation(state, positions))
        if not targets:
            return []
        base, start = orbit.primitive(n, positions, False, cancel)
        return list(chain.from_iterable(orbit.conjugates(n, positions, base, start, targets, cancel)))

    def weighted(state, positions):
        return identity_center_atoms(state, positions, cancel, inner_turns=True)

    def exact(state, positions):
        return center_atoms(state, positions, cancel, inner_turns=True,
                            weighted_labels=True, exact_pieces=True)

    def by_shape(state, positions):
        return center_atoms(state, positions, cancel, inner_turns=True,
                            weighted_labels=True, piece_classes=classes)

    candidates = []

    def add_route(state, leading, stages, planner, *, report=False):
        stages = list(stages)
        moves = list(leading)
        for index, positions in enumerate(centres):
            cancel()
            if report and emit is not None:
                emit('nxn.solving.centers', .5 + .46 * index / len(centres),
                     i=index + 1, total=len(centres))
            word = _compress(orbit.expand(planner(state, positions), n, inner_turns=True),
                             n, inner_turns=True)
            stages.append(SolveStage('nxn_centers', 'nxn.solving.centers', word))
            moves.extend(word)
        candidates.append((_compress(moves, n, inner_turns=True), stages))

    add_route(work, prefix, prefix_stages, original, report=True)
    if not any(stage.moves for stage in candidates[0][1][-len(centres):]):
        return candidates
    try:
        add_route(work, prefix, prefix_stages, weighted)
        add_route(work, prefix, prefix_stages, exact)
        classes = piece_equivalence_classes(n, 1)
        add_route(work, prefix, prefix_stages, by_shape)
        from solver.nxn_wide_centres import shape_centre_preparations

        for preparation, prepared in shape_centre_preparations(work, classes, cancel):
            stage = SolveStage('nxn_centers', 'nxn.solving.centers', preparation)
            add_route(prepared, prefix + preparation, prefix_stages + [stage], by_shape)
    except (ImportError, ValueError):
        # Isolated cycles still provide a complete exact-identity route.
        pass
    candidates.sort(key=lambda candidate: len(candidate[0]))
    for moves, stages in candidates[:2]:
        reordered = _reorder_centre_stages(stages, len(centres), n, cancel)
        if reordered is not None and len(reordered[0]) < len(moves):
            candidates.append(reordered)
    return sorted(candidates, key=lambda candidate: len(candidate[0]))


def solve_nxn(cube, cancel_event=None, progress_callback=None, optimize_shapes=True, *,
              direct_inner_turns=False, guide_five_wings=False):
    # Shape puzzles use the same core/wing prefix for both centre plans.
    # Compare the two centre suffixes inside one solve instead of solving the
    # whole puzzle twice.
    return _solve_nxn(cube, cancel_event, progress_callback,
                      compare_shape_centers=optimize_shapes, direct_inner_turns=direct_inner_turns,
                      guide_five_wings=guide_five_wings)


def _solve_nxn(cube, cancel_event=None, progress_callback=None,short_shape_centers=False,
               compare_shape_centers=False, *, direct_inner_turns=False, guide_five_wings=False):
    started = time.perf_counter()
    all_moves, stages = [], []
    plain_high_order = (type(cube) is CubeN and cube.n >= 6
                        and getattr(cube, 'appearance_kind', None) is None)
    batch_centers = type(cube) is CubeN and (cube.n >= 14 or (plain_high_order and direct_inner_turns))
    inner_turns = batch_centers or direct_inner_turns
    shape_wing_comparison = (inner_turns and compare_shape_centers and 5 <= cube.n <= 9
                             and getattr(cube, 'puzzle_kind', None) == 'mastermorphix')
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
        shape_wing_start = (work.clone(), list(all_moves), list(stages)) if shape_wing_comparison else None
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
                            guidance = {'guide_centres': True} if guide_five_wings else {}
                            followups = wing_followups5(work, positions, centers, base, start, perm,
                                                       (fallback, plan, other), cancel, **guidance)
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
                    elif plain_high_order and inner_turns:
                        from solver.nxn_optimize import short_wing_plan

                        algorithms = list(algorithms)
                        fallback = list(chain.from_iterable(algorithms))
                        plan = short_wing_plan(work.n, positions, base, start, perm, fallback, cancel)
                        if plan != fallback:
                            trial = work.clone()
                            moves = player_moves(plan)
                            for move in moves:
                                cancel()
                                trial.apply_move(move)
                            if orbit.wing_permutation(trial, positions) == list(range(len(positions))):
                                work = trial
                                all_moves.extend(moves)
                                algorithms = ()
                else:
                    if inner_turns and getattr(work, 'puzzle_kind', None) == 'mastermorphix':
                        from solver.nxn_optimize import wing_atoms

                        algorithms = wing_atoms(work.n, positions, base, start, targets, cancel,
                                                inner_turns=True)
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
                        apply(identity_center_atoms(work,positions,cancel,inner_turns=inner_turns))
                    else:
                        targets = orbit.three_cycles(orbit.center_permutation(work, positions))
                        if targets:
                            base, start = orbit.primitive(work.n, positions, False, cancel)
                            for atoms in orbit.conjugates(work.n, positions, base, start, targets, cancel):
                                apply(atoms)
                stages.append(SolveStage("nxn_centers", "nxn.solving.centers", all_moves[before:]))

        if getattr(work, "puzzle_kind", None) == "mastermorphix":
            # Shape pieces expose the twist of each fixed odd-order center,
            # even though an ordinary cube solver treats those centers as
            # unoriented. The proven 3x3 supercenter macros correct those six
            # arrows and only disturb the movable centre orbits, so orient the
            # fixed centres first and sort the centre orbits once afterwards.
            for correction in _morphix_centre_orientation(work, cancel):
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
                        from solver.nxn_center_batches import prepare_centres, prepare_perpendicular_centres
                        preparations = []
                        modes = [{}] if wing_work.n >= 8 else []
                        modes.append({'expanded': True})
                        adjacent = wing_work.n >= 12
                        modes.append({'expanded': True, 'backwards': True, 'adjacent_pairs': adjacent})
                        if adjacent:
                            modes.append({'expanded': True, 'adjacent_pairs': True})
                        for settings in modes:
                            try:
                                preparations.append(prepare_centres(wing_work, cancel, **settings))
                            except ValueError:
                                continue
                        if plain_high_order:
                            for backwards in (False, True):
                                moves, prepared = prepare_perpendicular_centres(wing_work, cancel, backwards=backwards)
                                if moves:
                                    tail, prepared = prepare_centres(prepared, cancel, expanded=True)
                                    preparations.append((_compress(moves + tail, work.n, inner_turns=True), prepared))
                            if wing_work.n >= _WIDE_CENTRE_MIN_ORDER:
                                try:
                                    from solver.nxn_wide_centres import wide_centre_preparations
                                    preparations.extend(wide_centre_preparations(wing_work, cancel))
                                except (ImportError, ValueError):
                                    pass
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
            fast6_batch = None
            if batch_centers and plain_high_order:
                try:
                    from solver.nxn_center_batches import prepare_centres
                    from solver.nxn_gullicube import prepare_fast6_centres

                    # Wide-slice search handles heavily mixed centres on high orders.
                    leading, prepared = prepare_fast6_centres(
                        work, cancel, endgame_only=work.n >= _WIDE_CENTRE_MIN_ORDER)
                    if leading:
                        tail, prepared = prepare_centres(prepared, cancel, expanded=True)
                        preparation = _compress(leading + tail, work.n, inner_turns=True)
                        fast6_batch = (prepared, all_moves + preparation, stages + [
                            SolveStage('nxn_centers', 'nxn.solving.centers', preparation)])
                except (ImportError, OSError, ValueError):
                    pass
            centre_batches = batches + [fast6_batch] if fast6_batch else batches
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
                for batch_work, batch_moves, batch_stages in centre_batches:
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
                if plain_high_order and work.n >= _WIDE_CENTRE_MIN_ORDER and centers:
                    for moves, route_stages in centre_candidates[:2]:
                        reordered = _reorder_centre_stages(route_stages, len(centers), work.n, cancel)
                        if reordered is not None and len(reordered[0]) < len(moves):
                            centre_candidates.append(reordered)
                    centre_candidates.sort(key=lambda candidate: len(candidate[0]))
                if fast6_batch:
                    _, fast6_moves, fast6_stages = fast6_batch
                    compact_fast6 = _compress(fast6_moves, work.n, inner_turns=True)
                    if work.n >= _WIDE_CENTRE_MIN_ORDER and len(compact_fast6) <= len(centre_candidates[1][0]):
                        reordered = _reorder_centre_stages(fast6_stages, len(centers), work.n, cancel)
                        if reordered is not None and len(reordered[0]) < len(compact_fast6):
                            compact_fast6, fast6_stages = reordered
                    centre_candidates.append((compact_fast6, fast6_stages))
                    centre_candidates.sort(key=lambda candidate: len(candidate[0]))
            elif alternate_work.is_solved() and len(alternate_moves)<len(baseline_moves):
                all_moves[:]=alternate_moves
                stages[:]=alternate_stages
                work=alternate_work
        elif (compare_shape_centers and inner_turns and work.n >= 5 and centers
              and getattr(work, 'puzzle_kind', None) == 'mastermorphix'):
            centre_candidates = _morphix_centre_candidates(work, centers, all_moves, stages, cancel, emit)
            if shape_wing_start is not None and any(s.name == 'nxn_wings' and s.moves for s in stages):
                try:
                    start, leading, trial_stages = shape_wing_start
                    trial, leading, trial_stages = _morphix_wing_followup(
                        start, wings, leading, trial_stages, player_moves, cancel)
                    if leading != all_moves:
                        centre_candidates.extend(_morphix_centre_candidates(
                            trial, centers, leading, trial_stages, cancel))
                        centre_candidates.sort(key=lambda candidate: len(candidate[0]))
                except ValueError:
                    pass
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
                        other = player_moves(identity_center_atoms(alternate_work, positions, cancel,
                                                                  inner_turns=inner_turns))
                        for move in other:
                            cancel()
                            alternate_work.apply_move(move)
                        alternate_moves.extend(other)
                        alternate_stages.append(SolveStage('nxn_centers',
                                                            'nxn.solving.centers', other))
                    baseline_moves = _compress(all_moves, work.n, inner_turns=inner_turns)
                    alternate_moves = _compress(alternate_moves, alternate_work.n, inner_turns=inner_turns)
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
