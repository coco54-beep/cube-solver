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


def test_four_by_four_revisits_centre_choices_for_a_long_solution(monkeypatch):
    from scripts.audit_solvers import make_sample
    from solver import solver4

    entered, _ = make_sample('cube', 4, 55433)
    monkeypatch.setattr(solver4, '_CENTER_BRANCH_MIN_STEPS', float('inf'))
    monkeypatch.setattr(solver4, '_JOINT_CENTER_MIN_STEPS', float('inf'))
    with monkeypatch.context() as baseline:
        baseline.setattr(solver4, '_LONG_SOLUTION', float('inf'))
        original = _app_solve_and_replay(entered)
    improved = _app_solve_and_replay(entered)
    assert len(improved.moves) <= len(original.moves) - 8


def test_four_by_four_uses_a_shorter_solved_orientation():
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('cube', 4, 90144)
    result = _app_solve_and_replay(entered)
    assert result.move_count <= 60


def test_four_by_four_rebuilds_wing_parity_from_entered_colors():
    from solver.solver4 import _wing_perm_parity

    cube = Cube4.solved()
    cube.apply_move('r')
    entered = _as_entered(cube)
    assert _wing_perm_parity(entered) == 1


def test_four_by_four_branches_from_entered_state_on_a_long_solve():
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('cube', 4, 19981)
    result = _app_solve_and_replay(entered)
    assert result.move_count <= 64


def test_four_by_four_uses_both_inner_layers_without_rotating_the_cube():
    from solver.solver4 import _rotation_free_moves

    moves = ['R2', 'L2', 'U', "D'", 'F2', 'B2', '2R', "U'"]
    input_cube = Cube4.solved()
    input_cube.apply_moves([inverse_move(move) for move in reversed(moves)])
    entered = _as_entered(input_cube)
    shorter = _rotation_free_moves(moves)
    assert len(shorter) == 5
    assert shorter[0] == band_token(0, (1, -1), 180)
    replay = entered.clone()
    replay.apply_moves(shorter)
    assert replay.is_solved()
    replay.apply_moves([inverse_move(move) for move in reversed(shorter)])
    assert replay.cubies == entered.cubies


def test_four_by_four_joint_centres_keep_valid_wing_parity():
    from scripts.audit_solvers import make_sample
    from solver.reduction.center_solver import centers_solved
    from solver.reduction.joint_centres import centre_words
    from solver.solver4 import _wing_perm_parity

    entered, _ = make_sample('cube', 4, 90331)
    options = centre_words(entered, _wing_perm_parity(entered), None)
    assert len(options) > 1
    for word in options:
        replay = entered.clone()
        replay.apply_moves(word)
        assert centers_solved(replay)
        assert _wing_perm_parity(replay) == 0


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
