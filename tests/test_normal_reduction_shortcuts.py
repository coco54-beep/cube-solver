import random

import pytest

from cube.conversion import cubies_to_facelets, facelets_to_cubies
from cube.cube4 import Cube4
from cube.cube5 import Cube5
from cube.ghost import band_token, inverse_move
from services.solve_service import CancelToken, SolveService
from solver.solver4 import _rebuild_center_homes, solve_4x4_facelets


def _as_entered(cube):
    n = cube.n
    colours = cubies_to_facelets(cube.cubies, n)
    cubies = facelets_to_cubies(colours, n)
    if n == 4:
        _rebuild_center_homes(cubies)
    return type(cube)(cubies)


def _app_solve_and_replay(entered):
    results = []
    SolveService()._run(entered.clone(), results.append, None, CancelToken())
    result, = results
    assert result.success, result.message
    replay = entered.clone()
    replay.apply_moves(result.moves)
    assert replay.is_solved()
    replay.apply_moves([inverse_move(move) for move in reversed(result.moves)])
    assert replay.cubies == entered.cubies
    return result


@pytest.mark.parametrize(('kind', 'limit'), [(Cube4, 78), (Cube5, 235)])
def test_app_short_reduction_from_entered_colours(kind, limit):
    rng = random.Random(20261201)
    scrambled = kind.solved()
    previous = ''
    for _ in range(30):
        face = rng.choice([candidate for candidate in 'RLUDFB' if candidate != previous])
        scrambled.apply_move((face.lower() if rng.random() < .48 else face) + rng.choice(('', "'", '2')))
        previous = face
    result = _app_solve_and_replay(_as_entered(scrambled))
    assert len(result.moves) <= limit


@pytest.mark.parametrize(('kind', 'sequence', 'max_steps'), [
    (Cube4, ('r', "L'", "u'", 'F', 'd', 'R2', 'x'), 6),
    (Cube5, ('r', 'U', 'f', "R'", 'u2'), 5),
    (Cube5, ('M', 'E2', "u'", 'f', "L'", 'U', 'z'), 6),
    (Cube5, (band_token(0, (3,), -90), 'U'), 2),
])
def test_app_finds_short_words_without_scramble_history(kind, sequence, max_steps):
    source = kind.solved()
    source.apply_moves(sequence)
    result = _app_solve_and_replay(_as_entered(source))
    assert 0 < result.move_count == len(result.moves) <= max_steps


def test_four_facelet_api_accepts_one_uniform_misplaced_centre():
    source = Cube4.solved()
    source.apply_moves("r L' u' F d R2".split())
    colours = cubies_to_facelets(source.cubies, 4)
    result = solve_4x4_facelets(colours)
    assert result.success, result.message
    source.apply_moves(result.moves)
    assert source.is_solved()
