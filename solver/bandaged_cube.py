"""Verified state solutions for rigid cube bandages."""

from cube.bandaged_cube import BandagedCube


def solve_bandaged_cube(cube, cancelled=None):
    if not isinstance(cube, BandagedCube):
        raise TypeError('Expected a bandaged cube')
    if cancelled is not None and cancelled():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    from solver.bandaged_routes import short_state_route, shorten_grid_path
    from solver.bandaged_reduction import solve_bandage_reduction
    from solver.bandaged_state import canonical_three, solve_fused

    try:
        work, prefix = canonical_three(cube, cancelled) if cube.n == 3 else (cube, ())
        moves = short_state_route(work, cancelled)
        if moves is None:
            moves = (solve_fused(work, cancelled) if cube.puzzle_kind == 'fused_cube'
                     else solve_bandage_reduction(work, cancelled))
        moves = shorten_grid_path(work, moves, cancelled)
        if prefix:
            moves = _restore_grip(moves, prefix)
    except ValueError:
        # Saved sessions can contain legal custom bands outside the table.
        moves = cube.solution_from_history()
        if not moves:
            raise
    if not moves and not cube.is_solved():
        raise ValueError('bandage.state_unreachable')
    # Merge adjacent turns of the same face before the final verification.
    try:
        combined=_combine_bandaged(moves)
        if cube.n == 4:
            from solver.solver_n import _compress

            compact = _compress(combined, 4, inner_turns=True)
            native = cube.clone()
            try:
                native.apply_moves(compact)
            except ValueError:
                pass
            else:
                if len(compact) < len(combined) and native.is_solved():
                    combined = compact
        trial=cube.clone();trial.history=[]
        trial.apply_moves(combined)
        if trial.is_solved():moves=combined
    except (ValueError,KeyError):
        pass
    from solver.rigid_word import shorten_rigid_word
    moves=shorten_rigid_word(cube,moves,cancelled)
    replay = cube.clone()
    replay.history = []
    # Rewind to the canonical solved state, verifying every step obeys the
    # same bandage constraints. This avoids returning a normal-cube solution
    # that would split one of the glued blocks.
    for move in moves:
        if cancelled is not None and cancelled():
            raise InterruptedError()
        replay.apply_move(move)
    if not replay.is_solved():
        raise ValueError('bandage.search_replay')
    return moves


def _restore_grip(word, prefix):
    """Conjugate face turns back to the input's original holding."""
    from cube.appearance import IDENTITY_FRAME, transform_frame
    from cube.coordinates import FACE_NORMALS, WHOLE_CUBE
    from cube.notation import parse_move_full, suffix_for_count

    frame = IDENTITY_FRAME
    for turn in prefix:
        frame = tuple(WHOLE_CUBE[turn](*axis) for axis in frame)
    inverse = tuple(zip(*frame))
    faces = {normal: face for face, normal in FACE_NORMALS.items()}
    result = []
    for token in word:
        face, layers, amount = parse_move_full(token)
        side = faces[transform_frame(inverse, FACE_NORMALS[face])]
        result.append((str(layers) if layers > 1 else '') + side + suffix_for_count(amount))
    return tuple(result)


def _combine_bandaged(moves):
    from cube.notation import parse_move_full, suffix_for_count
    result = []
    for token in moves:
        try: label, layers, count = parse_move_full(token)
        except (ValueError, KeyError):
            result.append(token); continue
        if result:
            try: prev_label, prev_layers, prev_count = parse_move_full(result[-1])
            except (ValueError, KeyError): prev_label = None
            if prev_label is not None and (label, layers) == (prev_label, prev_layers):
                total = (prev_count + count) % 4
                result.pop()
                if total:
                    prefix = str(layers) if layers > 1 else ''
                    result.append(prefix + label + suffix_for_count(total))
                continue
        result.append(token)
    return result
