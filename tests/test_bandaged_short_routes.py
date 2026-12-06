import pytest

from cube.bandaged_cube import BandagedCube
from cube.bandaged_entry import plates, reconstruct
from cube.conversion import cubies_to_facelets
from cube.ghost import inverse_move
from cube.polyhedral import PolyhedralPuzzle
from cube.polyhedral_scramble import scramble
from services.solve_service import CancelToken, SolveService
from solver.bandaged_routes import _return_routes
from solver.bandaged_state import model
from solver.polyhedral import inverse_word


def _solve(cube):
    out = []
    SolveService()._run(cube, out.append, None, CancelToken())
    result, = out
    assert result.success, result.message
    assert result.move_count == len(result.moves)
    return result.moves


@pytest.mark.parametrize(('kind', 'length', 'seed', 'limit'), (
    ('fused_cube', 24, 20261206, 60),
    ('two_bar_cube', 24, 20261205, 70),
    ('bandaged_c', 90, 2, 90),
    ('ai_cube', 90, 2, 60),
    ('burr_cube', 90, 1, 150),
))
def test_entered_bandages_use_short_legal_playback(kind, length, seed, limit):
    source = BandagedCube.random_scramble(kind, length, seed)
    entered = reconstruct(kind, cubies_to_facelets(source.cubies, source.n),
                          {(panel.face, panel.cells) for panel in plates(source)})
    grid = model(kind)
    before = grid.encode(entered)
    assert not entered.history
    word = _solve(entered)
    assert 0 < len(word) < limit
    replay = entered.clone()
    replay.apply_moves(word)
    assert replay.is_solved()
    replay.apply_moves(inverse_move(move) for move in reversed(word))
    assert grid.encode(replay) == grid.encode(entered) == before


def test_live_bandage_solves_in_its_initial_grip_without_a_history_lookup(monkeypatch):
    cube = BandagedCube.random_scramble('bandaged_c', 24, 20261204)
    cube.apply_moves(['x', "z'"])

    def unexpected_history(_cube):
        pytest.fail('The observed solver should also solve a live puzzle')

    monkeypatch.setattr(BandagedCube, 'solution_from_history', unexpected_history)
    word = _solve(cube)
    assert not any(move[0] in 'xyz' for move in word)
    replay = cube.clone()
    replay.apply_moves(word)
    assert replay.is_solved()


def test_bicube_shortest_paths_cover_its_complete_native_graph():
    paths = _return_routes('bicube')
    assert len(paths) == 121 * 60
    assert max(map(len, paths.values())) == 32


@pytest.mark.parametrize(('kind', 'seed', 'limit'), (
    ('siamese_a', 20261207, 19),
    ('siamese_b', 20261206, 19),
))
def test_siamese_separate_legal_core_routes_replay(kind, seed, limit):
    source = PolyhedralPuzzle(kind, 3)
    scramble(source, 30, seed)
    entered = source.entered()
    before = tuple(entered.colors)
    assert not entered.scramble_history
    word = _solve(entered)
    assert 0 < len(word) < limit
    replay = entered.clone()
    for move in word:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(word, 4):
        replay.apply_move(move)
    assert tuple(replay.colors) == tuple(entered.colors) == before
