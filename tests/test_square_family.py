import pytest

from cube.square_family import KINDS, SquareFamilyCube
from solver.square_family import solve_square_family


@pytest.mark.parametrize("kind", KINDS)
def test_square_family_scramble_solves_and_replays(kind):
    cube = SquareFamilyCube.solved(kind)
    cube.scramble(30, seed=3)
    word = solve_square_family(cube)
    replay = cube.clone()
    for move in word:
        replay.apply_move(move)
    assert replay.is_solved()
    if kind == "square2":
        assert len(word) <= 320


@pytest.mark.parametrize('kind, ceiling, max_slices', (
    ('square2', 110, 55), ('super_square1', 47, 14),
))
def test_long_square_family_routes_from_manual_input(kind, ceiling, max_slices):
    from cube.square_family_entry import SquareFamilyEntry
    from services.solve_service import CancelToken, SolveService

    source = SquareFamilyCube.solved(kind).scramble(20, 20261204)
    entry = SquareFamilyEntry(SquareFamilyCube.solved(kind), empty=True)
    for layer, start, _, home in source.groups():
        entry.choose_piece(12 * layer + start, home)
    entry.middle = source.middle
    entered = entry.to_cube()
    original = entered.slots, entered.middle
    results = []
    SolveService()._run(entered, results.append, None, CancelToken())
    result, = results
    assert result.success
    assert (entered.slots, entered.middle) == original
    assert 0 < len(result.moves) <= ceiling
    assert sum(m.axis == entered.layer_count for m in result.moves) <= max_slices
    entered.apply_moves(result.moves)
    assert entered.is_solved()
    entered.apply_moves(m.inverse() for m in reversed(result.moves))
    assert (entered.slots, entered.middle) == original


def test_super_combines_a_finished_pair_with_two_extra_slices():
    from cube.square1 import Square1Move
    from solver.square_family import _shared_slices

    source = SquareFamilyCube.solved('super_square1')
    source.apply_move(source.move(4))
    for amount in range(1, 12):
        trial = source.clone()
        trial.apply_move(trial.move(0, amount))
        if trial.can_slice():
            source = trial
            break
    source.apply_move(source.move(4))
    assert source.projection(1).is_solved()
    assert not source.projection(0).is_solved()
    word = _shared_slices(source, (Square1Move(2), Square1Move(0, -amount), Square1Move(2)), ())
    before = source.slots, source.middle
    source.apply_moves(word)
    assert source.is_solved()
    source.apply_moves(m.inverse() for m in reversed(word))
    assert (source.slots, source.middle) == before


def test_square2_short_state_keeps_a_short_solution():
    source = SquareFamilyCube.solved('square2')
    source.apply_moves(source.move(axis, amount) for axis, amount in ((0, 1), (2, 1), (1, 4), (2, 1)))
    entered = source.entered()
    word = solve_square_family(entered)
    assert 0 < len(word) <= 4
    entered.apply_moves(word)
    assert entered.is_solved()


def test_square1_pruning_bounds_real_square_phase_routes():
    from random import Random
    from cube.square1 import Square1Cube, Square1Move
    from solver.square1 import _pattern_tables, rank, tables

    edge, corner, reflected_edge, reflected_corner, depths = _pattern_tables()
    index, _, _, _, shape_depth, *_ = tables()
    cube = Square1Cube.solved()
    moves = [Square1Move(axis, amount) for axis in (0, 1) for amount in range(1, 12)]
    moves.append(Square1Move(2))
    rng = Random(7349)
    for _ in range(64):
        edges, corners, top, bottom, middle = cube.square_coordinates()
        e, c = rank(edges), rank(corners)
        current = (top << 2) | (bottom << 1) | middle
        reflected = ((not bottom) << 2) | ((not top) << 1) | middle
        available = []
        for move in moves:
            trial = cube.clone()
            trial.apply_move(move)
            if not trial.can_slice() or shape_depth[index[trial.solver_shape()]] != 0:
                continue
            te, co, t, b, m = trial.square_coordinates()
            next_e, next_c = rank(te), rank(co)
            goal = (t << 2) | (b << 1) | m
            opposite = ((not b) << 2) | ((not t) << 1) | m
            assert abs(depths[current][336 * edge[e] + corner[c]]
                       - depths[goal][336 * edge[next_e] + corner[next_c]]) <= 1
            assert abs(depths[reflected][336 * reflected_edge[e] + reflected_corner[c]]
                       - depths[opposite][336 * reflected_edge[next_e] + reflected_corner[next_c]]) <= 1
            available.append(trial)
        cube = rng.choice(available)
