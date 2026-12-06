from cube.polyhedral import Move, PolyhedralPuzzle
from solver.polyhedral import inverse_word, solve_polyhedral


def test_void_cube_repairs_middle_slice_parity_in_one_native_turn():
    source = PolyhedralPuzzle('void_cube', 3)
    source.apply_move(Move(0, 1, 1))
    entered = source.entered()
    initial = tuple(entered.colors)
    word = solve_polyhedral(entered)
    assert len(word) == 1
    assert word[0].layer == 1
    entered.apply_move(word[0])
    assert entered.is_solved()
    entered.apply_move(word[0].inverse(4))
    assert tuple(entered.colors) == initial


def test_void_tower_restores_a_diameter_state_with_twelve_turns():
    colors = (3, 0, 3, 1, 0, 3, 1, 3, 2, 0, 3, 2,
              1, 3, 2, 2, 0, 2, 1, 0, 2, 1, 1, 0)
    entered = PolyhedralPuzzle('void_tower', 3, colors)
    word = solve_polyhedral(entered)
    assert len(word) == 12
    assert tuple(entered.colors) == colors
    for move in word:
        entered.apply_move(move)
    assert entered.is_solved()
    for move in inverse_word(word, 3):
        entered.apply_move(move)
    assert tuple(entered.colors) == colors
