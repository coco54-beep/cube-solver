import random

import pytest

from cube.ghost import inverse_move
from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble, scramble_length
from cube.scramble import random_scramble
from demo.expanded_support import make_cube
from services.solve_service import CancelToken, SolveService
from solver.polyhedral import inverse_word
from tests.test_lanlan_photo_models import reenter, visible


@pytest.mark.parametrize('kind,n,limit', (
    ('fto', 2, 10), ('fto', 3, 175), ('fto', 4, 205), ('fto', 5, 382),
    ('pyraminx_diamond', 3, 10), ('jewel_fto', 3, 110),
    ('trajber', 4, 185), ('caneball_4', 4, 185),
))
def test_octahedral_short_solution_restores_and_reverses_the_entered_state(kind, n, limit):
    shell = kind in ('trajber', 'caneball_4')
    if shell:
        source = make_cube(kind, n)
        source.apply_moves(random_scramble(n, random.Random(20261204), kind))
        signature = visible
    else:
        source = PolyhedralPuzzle.solved(kind, n)
        scramble(source, scramble_length(source), 20261204)
        signature = lambda cube: tuple(cube.colors)
    entered = reenter(source)
    before = signature(entered)
    assert not getattr(entered, 'scramble_history', ())
    answers = []
    SolveService()._run(entered, answers.append, None, CancelToken())
    result, = answers
    assert result.success, result.message
    assert 0 < result.move_count <= limit
    assert signature(entered) == before
    replay = entered.clone()
    for move in result.moves:
        replay.apply_move(move)
    assert replay.is_solved()

    backward = ([inverse_move(move) for move in reversed(result.moves)] if shell else
                inverse_word(result.moves, replay.geometry.spec.turn_order))
    for move in backward:
        replay.apply_move(move)
    assert signature(replay) == before
