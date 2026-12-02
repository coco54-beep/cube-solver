import pytest

from cube.ghost import inverse_move
from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble, scramble_length
from renderer.turn import decompose_move
from services.solve_service import CancelToken, SolveService
from solver.polyhedral import inverse_word


def _app_solution(cube):
    results = []
    SolveService()._run(cube.clone(), results.append, None, CancelToken())
    result, = results
    assert result.success, result.message
    assert result.move_count == len(result.moves)
    return result.moves


@pytest.mark.parametrize('order', (6, 9))
def test_app_replays_direct_inner_turns_from_entered_colours(order):
    from scripts.audit_solvers import make_sample

    cube, _ = make_sample('cube', order, 20261201)
    moves = _app_solution(cube)
    bands = [move for move in moves if move.startswith('@B')]
    assert bands
    for band in bands:
        step, = decompose_move(band, order)
        assert step.layers
    replay = cube.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves([inverse_move(move) for move in reversed(moves)])
    assert replay.cubies == cube.cubies


@pytest.mark.parametrize('strategy', ('_centre_beam_paths', 'wing_followups5'))
def test_five_by_five_joint_search_shortens_complete_solution(monkeypatch, strategy):
    from scripts.audit_solvers import make_sample
    from solver import nxn_optimize

    monkeypatch.setattr('services.solution_cache.lookup', lambda *_: None)
    monkeypatch.setattr('services.solution_cache.remember', lambda *_: None)
    if strategy == '_centre_beam_paths':
        monkeypatch.setattr(nxn_optimize, 'wing_followups5', lambda *_: ())
    cube, _ = make_sample('cube', 5, 81203)
    with monkeypatch.context() as baseline:
        baseline.setattr(nxn_optimize, strategy, lambda *_: ())
        old = _app_solution(cube)
    moves = _app_solution(cube)
    assert len(moves) < len(old)
    if strategy == 'wing_followups5':
        assert len(moves) <= 170
    replay = cube.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves([inverse_move(move) for move in reversed(moves)])
    assert replay.cubies == cube.cubies


@pytest.mark.parametrize(('kind', 'order', 'seed', 'limit'), [
    ('master_brilic', 3, 20261201, 1170),
    ('icosahedron', 2, 72138, 350),
    ('master_pentultimate', 3, 81203, 1000),
    ('football', 5, 73019, 2800),
    ('icosahedron', 3, 72138, 1050),
    ('icosahedron', 4, 72138, 1265),
    ('icosahedron', 5, 2602, 2290),
    ('megaminx', 4, 72138, 780),
    ('megaminx', 5, 72138, 930),
    ('war_drum', 4, 20261201, 420),
    ('war_drum', 5, 20261201, 480),
    ('fto', 5, 20261201, 450),
    ('professor_pentagonal', 5, 72138, 450),
])
def test_complete_puzzle_routes_are_shorter_and_reversible(kind, order, seed, limit, monkeypatch):
    if kind == 'icosahedron' and order >= 4:
        from solver import icosahedron

        # Measure the alternate route's move count independent of machine load.
        monkeypatch.setattr(icosahedron, 'monotonic', lambda: 0.0)
    source = PolyhedralPuzzle(kind, order)
    scramble(source, scramble_length(source), seed)
    entered = source.entered()
    initial = tuple(entered.colors)
    assert not entered.scramble_history
    moves = _app_solution(entered)
    assert 0 < len(moves) < limit
    replay = entered.clone()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, replay.geometry.spec.turn_order):
        replay.apply_move(move)
    assert tuple(replay.colors) == initial


@pytest.mark.parametrize('seed', (20261201, 72138, 7004, 7009))
def test_professor_narrow_miss_uses_the_complete_solver(monkeypatch, seed):
    from solver import expanded_polyhedra

    cube = PolyhedralPuzzle('professor_pentagonal', 5)
    scramble(cube, scramble_length(cube), seed)
    cube = cube.entered()
    monkeypatch.setattr(expanded_polyhedra, '_shorter_chain_word', lambda *args, **kwargs: None)
    monkeypatch.setattr(expanded_polyhedra, '_PROFESSOR_FALLBACK_NODES', 1)
    for move in _app_solution(cube):
        cube.apply_move(move)
    assert cube.is_solved()


def test_professor_rejects_a_locally_valid_single_pair_exchange():
    from solver.expanded_polyhedra import solve_expanded, validate_expanded

    cube = PolyhedralPuzzle('professor_pentagonal', 5)
    cube.colors[2:4], cube.colors[8:10] = cube.colors[8:10], cube.colors[2:4]
    validate_expanded(cube)
    with pytest.raises(ValueError, match='not a legal state'):
        solve_expanded(cube)


def test_two_layer_icosamate_rejects_an_odd_centre_exchange():
    from solver.icosahedron import solve_icosahedron

    cube = PolyhedralPuzzle('icosahedron', 2)
    a, b = [piece[0] for piece in cube.geometry.pieces if len(piece) == 1][:2]
    cube.colors[a], cube.colors[b] = cube.colors[b], cube.colors[a]
    with pytest.raises(ValueError, match='Unreachable Icosamate'):
        solve_icosahedron(cube)
