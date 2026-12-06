"""五魔方（2/3 阶）求解后处理优化器回归。

验证 ``solver.polyhedral_optimize.optimize_solution`` 减少步数后仍能还原，
并且不会返回比原解更长的序列。
"""

import pytest

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import scramble, solve_minx


def _solved(cube, solution):
    work = cube.entered()
    for move in solution:
        work.apply_move(move)
    return work.is_solved()


@pytest.mark.parametrize("n,seed", [(3, 1), (2, 1)])
def test_optimizer_shortens_and_still_solves(n, seed):
    cube = PolyhedralPuzzle("megaminx", n)
    scramble(cube, 30 if n == 3 else 12, seed=seed)
    base = solve_minx(cube, optimize=False)
    optimized = solve_minx(cube, optimize=True, optimize_budget=1.5)
    assert _solved(cube, optimized)
    assert len(optimized) <= len(base)
    assert len(optimized) < len(base)


def test_optimizer_never_lengthens():
    cube = PolyhedralPuzzle("megaminx", 3)
    scramble(cube, 25, seed=4)
    base = solve_minx(cube, optimize=False)
    for budget in (0.0, 0.3):
        optimized = solve_minx(cube, optimize=True, optimize_budget=budget)
        assert _solved(cube, optimized)
        assert len(optimized) <= len(base)


def test_megaminx_rotated_and_inverse_routes_replay_on_the_entered_state():
    from math import inf
    from solver.megaminx_routes import _byte_chain, _routes, _shortest
    from solver.polyhedral import identify

    cube = PolyhedralPuzzle("megaminx", 3)
    scramble(cube, 100, seed=73)
    cube = cube.entered()
    state = identify(cube)
    frames = _routes(cube.geometry)
    assert len(frames) == 60
    for frame in frames:
        for reverse in (False, True):
            word = _shortest(state, [(frame, reverse)], _byte_chain(), inf, None)
            assert _solved(cube, word)


@pytest.mark.parametrize("frame_index,reverse", [(0, False), (11, True)])
@pytest.mark.parametrize("commuting,preview", [(False, False), (True, False), (True, True)])
def test_megaminx_alternative_stage_words_shorten_the_same_route(frame_index, reverse, commuting, preview):
    from math import inf

    from solver.megaminx_routes import (_alternative_chain, _beam_sift, _byte_chain,
                                        _native_word, _orient, _routes, _shortest)
    from solver.polyhedral import identify

    cube = PolyhedralPuzzle("megaminx", 3)
    scramble(cube, 100, seed=73)
    cube = cube.entered()
    state = identify(cube)
    frame = _routes(cube.geometry)[frame_index]
    original = _shortest(state, [(frame, reverse)], _byte_chain(), inf, None)
    encoded = _beam_sift(_orient(state, frame, reverse), _alternative_chain(commuting),
                         12, 5, inf, None, commuting=commuting, preview=preview)
    candidate = _native_word(encoded, frame, reverse)
    assert len(candidate) < len(original)
    assert _solved(cube, candidate)


def test_megaminx_commuting_turns_preserve_the_full_permutation():
    from solver.megaminx_routes import _commuting_faces, _decode_turns, _join_commuting
    from solver.polyhedral import apply_word

    cube = PolyhedralPuzzle("megaminx", 3)
    distant = next(face for face in range(1, 12) if _commuting_faces()[0] & (1 << face))
    touching = next(face for face in range(1, 12) if not _commuting_faces()[0] & (1 << face))
    far_word = bytes((1, 5 * distant + 1, 4))
    near_word = bytes((1, 5 * touching + 1, 4))
    shortened = _join_commuting(b"", far_word)
    assert len(shortened) == 1
    assert _join_commuting(b"", near_word) == near_word
    assert apply_word(cube.geometry, _decode_turns(shortened)) == apply_word(cube.geometry, _decode_turns(far_word))


@pytest.mark.parametrize('seed', (7004, 7009, 7011))
def test_fixed_tail_shortens_the_previous_over_102_cases(seed, monkeypatch):
    from solver import megaminx_routes
    from solver.polyhedral import scramble_length

    cube = PolyhedralPuzzle('megaminx', 3)
    scramble(cube, scramble_length(cube), seed=seed)
    cube = cube.entered()
    before = solve_minx(cube, optimize=False)
    assert len(before) > 102
    # Clock movement cannot exhaust the fixed route pool.
    ticks = iter(range(0, 10**9, 1000))
    monkeypatch.setattr(megaminx_routes, 'monotonic', lambda: next(ticks))
    after = megaminx_routes.finish_tail(cube, before)
    assert len(after) <= 102
    assert _solved(cube, after)


def test_reflected_tail_keeps_a_shorter_physical_megaminx_solution():
    from solver.megaminx_routes import _antipodal_map, finish_reflected
    from solver.polyhedral import scramble_length

    cube = PolyhedralPuzzle('megaminx', 3)
    scramble(cube, scramble_length(cube), seed=6001)
    entered = cube.entered()
    assert _antipodal_map(entered.geometry) is not None
    before = solve_minx(entered, optimize=False)
    after = finish_reflected(entered, before)
    assert len(after) < len(before)
    assert _solved(entered, after)
