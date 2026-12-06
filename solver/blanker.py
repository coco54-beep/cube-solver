"""Resolve invisible labels, solve the eight corners, replay the white shell."""
def solve_blanker(cube,cancel_event=None,progress_callback=None):
    from cube.blanker import normalize_entry
    from cube.cube2 import Cube2
    from cube.mastermorphix import MorphixInputError
    from solver.solver2 import solve_2x2
    from solver.result import SolveResult
    if cancel_event and cancel_event.is_set():raise InterruptedError()
    try:work=normalize_entry(cube)
    except MorphixInputError as exc:return SolveResult(False,[],f'morphix.error.{exc}',0,0,[])
    if cube.is_solved():return SolveResult(True,[],'',0,0,[])
    result=solve_2x2(Cube2(work.cubies),cancel_event=cancel_event,progress_callback=progress_callback)
    if cancel_event and cancel_event.is_set():raise InterruptedError()
    if result.success:
        replay=cube.clone();replay.apply_moves(result.moves)
        if not replay.is_solved():return SolveResult(False,[],'Blanker shape replay failed',result.elapsed_ms,0,[])
    return result
