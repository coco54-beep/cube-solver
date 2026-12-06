from random import Random

import pytest

from cube.appearance import frame_for
from cube.conversion import cubies_to_facelets
from cube.ghost import inverse_move
from cube.penrose_entry import Choice, reconstruct, shell_signature, solved, visible_facelets
from cube.scramble import random_scramble
from services.solve_service import CancelToken, SolveService


def _word_from_app(cube):
    results = []
    SolveService()._run(cube, results.append, None, CancelToken())
    result, = results
    assert result.success, result.message
    assert len(result.moves) == result.move_count
    return result.moves


def _physical_shell(cube):
    return {pos: shell_signature(cube.n, pos,
                                 Choice(piece.home, frame_for(piece), tuple(sorted(piece.stickers.items()))))
            for pos, piece in cube.cubies.items()}


@pytest.mark.parametrize(('n', 'seed', 'limit'), (
    (2, 20261205, 4),
    (3, 20261205, 19),
    (4, 20261204, 72),
))
def test_penrose_uses_short_routes_from_independently_entered_pieces(n, seed, limit):
    source = solved(n)
    source.apply_moves(random_scramble(n, Random(seed)))
    visible = visible_facelets(cubies_to_facelets(source.cubies, n))
    entered = reconstruct(visible, n)
    initial = _physical_shell(entered)
    assert initial == _physical_shell(source)
    word = _word_from_app(entered)
    assert 0 < len(word) <= limit
    replay = entered.clone()
    for move in word:
        if move.startswith('@B'):
            from renderer.turn import decompose_move

            step, = decompose_move(move, n)
            moving = {pos for pos in replay.cubies if pos[step.axis] in step.layers}
            before = {pos: frame_for(piece) for pos, piece in replay.cubies.items()}
            replay.apply_move(move)
            assert moving == {pos for pos, piece in replay.cubies.items() if frame_for(piece) != before[pos]}
        else:
            replay.apply_move(move)
    if n == 4:
        assert any(move.startswith('@B') for move in word)
    assert replay.is_solved()
    factory = reconstruct(visible_facelets(cubies_to_facelets(replay.cubies, n)), n)
    assert _physical_shell(replay) == _physical_shell(factory)
    replay.apply_moves(inverse_move(move) for move in reversed(word))
    assert _physical_shell(replay) == _physical_shell(entered) == initial


def test_penrose_solve_uses_the_visible_matching_after_a_live_slice():
    cube = solved(3)
    cube.apply_moves(['M', 'R', 'F2', 'U'])
    before = _physical_shell(cube)
    word = _word_from_app(cube)
    replay = cube.clone()
    replay.apply_moves(word)
    assert replay.is_solved()
    replay.apply_moves(inverse_move(move) for move in reversed(word))
    assert _physical_shell(replay) == _physical_shell(cube) == before


@pytest.mark.parametrize(('n', 'move'), ((3, 'M'), (4, 'r')))
def test_single_penrose_turn_is_restored_in_a_single_physical_move(n, move):
    cube = solved(n)
    cube.apply_move(move)
    entered = reconstruct(visible_facelets(cubies_to_facelets(cube.cubies, n)), n)
    word = _word_from_app(entered)
    assert len(word) == 1
    entered.apply_move(word[0])
    assert entered.is_solved()
