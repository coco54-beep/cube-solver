import pytest

from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble, scramble_length
from solver.polyhedral import solve_polyhedral


def test_app_scramble_history_is_a_short_complete_solution():
    for kind, n in (("super_ivy", 3), ("dino_skewb", 4), ("mosaic", 4)):
        cube = PolyhedralPuzzle.solved(kind, n)
        cube.colors = [s.face for s in cube.geometry.stickers]
        word = scramble(cube, scramble_length(cube), seed=2)
        cube.scramble_history = word
        original = cube.clone()
        solution = solve_polyhedral(cube)
        replay = original.clone()
        for move in solution:
            replay.apply_move(move)
        assert replay.is_solved()
        assert len(solution) <= 40


@pytest.mark.parametrize('kind,n', [('icosahedron', 2), ('master_brilic', 3),
                                   ('starminx_i', 3), ('kairis_star_finder', 3)])
def test_shallow_input_finds_short_word_without_recorded_turns(kind, n):
    from demo.expanded_support import scramble as demo_scramble

    cube = demo_scramble(PolyhedralPuzzle(kind, n), 20261104, 6).entered()
    initial = tuple(cube.colors)
    assert cube.scramble_history is None
    word = solve_polyhedral(cube)
    assert len(word) <= 6
    assert tuple(cube.colors) == initial
    for move in word:
        cube.apply_move(move)
    assert cube.is_solved()


def test_shallow_route_obeys_deadline_and_cancellation():
    from solver.polyhedral_shallow import solve_shallow

    cube = PolyhedralPuzzle('starminx_i', 3)
    scramble(cube, 4, seed=54)
    assert solve_shallow(cube, seconds=0) is None
    with pytest.raises(InterruptedError):
        solve_polyhedral(cube, cancel=lambda: True)
