import pytest

from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble, scramble_length
from services.solve_service import CancelToken, SolveService
from solver.polyhedral import inverse_word, piece_orbits, solve_polyhedral


def test_super_ivy_geometry_and_orbits():
    cube = PolyhedralPuzzle("super_ivy", 3)
    geometry = cube.geometry
    assert len(geometry.pieces) == 42
    assert len(geometry.stickers) == 54
    sizes = sorted(len(piece) for piece in geometry.pieces)
    assert sizes == [1] * 30 + [2] * 12
    assert sorted(len(orbit) for orbit in piece_orbits("super_ivy", 3)) == [6, 12, 12, 12]


def test_super_ivy_solves_and_replays():
    cube = PolyhedralPuzzle.solved("super_ivy", 3)
    cube.colors = [s.face for s in cube.geometry.stickers]
    scramble(cube, scramble_length(cube), seed=3)
    word = solve_polyhedral(cube)
    replay = cube.clone()
    for move in word:
        replay.apply_move(move)
    assert replay.is_solved()
    assert len(word) <= 80


@pytest.mark.parametrize('kind,maximum', [('super_ivy', 80), ('eight_petals', 26)])
def test_ivy_variants_solve_the_same_entered_state_with_or_without_history(kind, maximum):
    source = PolyhedralPuzzle(kind, 3)
    history = scramble(source, 100, seed=1)
    recorded = tuple(source.colors)
    entered = PolyhedralPuzzle(kind, 3, list(recorded))
    assert entered.scramble_history is None

    results = []
    SolveService()._run(entered, results.append, None, CancelToken())
    result, = results
    assert result.success, result.message
    assert len(result.moves) <= maximum
    assert tuple(entered.colors) == recorded

    replay = entered.entered()
    for move in result.moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(result.moves, replay.geometry.spec.turn_order):
        replay.apply_move(move)
    assert tuple(replay.colors) == recorded

    entered.scramble_history = history
    assert solve_polyhedral(entered) == tuple(result.moves)
