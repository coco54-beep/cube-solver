import pytest

from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble
from services.solve_service import CancelToken, SolveService
from solver.polyhedral import inverse_word


@pytest.mark.parametrize('kind,order,limit', [('mosaic', 4, 65), ('tins', 5, 60)])
def test_mosaic_series_solves_entered_colours_with_short_native_turns(kind, order, limit):
    source = PolyhedralPuzzle(kind, order)
    scramble(source, 100, seed=1)
    start = tuple(source.colors)
    entered = PolyhedralPuzzle(kind, order, list(start))
    assert entered.scramble_history is None

    results = []
    SolveService()._run(entered, results.append, None, CancelToken())
    solution, = results
    assert solution.success, solution.message
    assert len(solution.moves) <= limit
    assert tuple(entered.colors) == start

    replay = entered.clone()
    for move in solution.moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(solution.moves, replay.geometry.spec.turn_order):
        replay.apply_move(move)
    assert tuple(replay.colors) == start

    unrelated = PolyhedralPuzzle(kind, order)
    entered.scramble_history = scramble(unrelated, 4, seed=3)
    results.clear()
    SolveService()._run(entered, results.append, None, CancelToken())
    assert results[0].success, results[0].message
    assert results[0].moves == solution.moves
