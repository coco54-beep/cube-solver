import pytest

from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble
from solver.polyhedral import inverse_word, solve_polyhedral


@pytest.mark.parametrize('kind,limit', [('coin_tetrahedron', 20), ('ancient_coin', 48)])
def test_coin_route_solves_long_colour_input_and_ignores_scramble_history(kind, limit):
    cube = PolyhedralPuzzle(kind, 3)
    history = scramble(cube, 100, seed=2)
    original = tuple(cube.colors)
    entered = PolyhedralPuzzle(kind, 3, list(original))
    word = solve_polyhedral(entered)
    assert len(word) <= limit
    assert tuple(entered.colors) == original

    replay = entered.entered()
    for move in word:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(word, replay.geometry.spec.turn_order):
        replay.apply_move(move)
    assert tuple(replay.colors) == original

    entered.scramble_history = history
    assert solve_polyhedral(entered) == word
