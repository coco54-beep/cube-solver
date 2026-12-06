"""高阶五魔方（4 阶及以上）降阶求解回归。

验证 ``solve_high_minx`` 的分阶段（保护已解轨道）路径在奇/偶阶都能正确还原。
"""

import pytest

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import scramble, solve_polyhedral


def _solved(cube, solution):
    work = cube.entered()
    for move in solution:
        work.apply_move(move)
    return work.is_solved()


@pytest.mark.parametrize("n,seed", [(4, 3), (5, 3)])
def test_high_minx_solves(n, seed):
    cube = PolyhedralPuzzle("megaminx", n)
    scramble(cube, 12, seed=seed)
    solution = solve_polyhedral(cube)
    assert _solved(cube, solution)


@pytest.mark.slow
@pytest.mark.parametrize("n,seed", [(7, 3), (9, 3)])
def test_odd_high_minx_solves(n, seed):
    cube = PolyhedralPuzzle("megaminx", n)
    scramble(cube, 12, seed=seed)
    solution = solve_polyhedral(cube)
    assert _solved(cube, solution)


@pytest.mark.slow
@pytest.mark.parametrize('n,limit', [
    (6, 1600), (8, 2900), (9, 3400), (10, 4700),
    (11, 4720), (12, 6100), (13, 6770),
])
def test_certified_cycle_formulas_shorten_deep_entered_minxes(n, limit):
    from cube.polyhedral_scramble import scramble as randomize, scramble_length
    from solver.polyhedral import inverse_word

    cube = PolyhedralPuzzle.solved('megaminx', n)
    randomize(cube, scramble_length(cube), 20261203)
    entered = cube.entered()
    colors = tuple(entered.colors)
    assert not entered.scramble_history

    solution = solve_polyhedral(entered)
    assert 0 < len(solution) < limit
    assert tuple(entered.colors) == colors
    replay = entered.entered()
    for move in solution:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(solution, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert tuple(replay.colors) == colors


@pytest.mark.parametrize('n', [4,5,13])
@pytest.mark.parametrize('missing', [True,False])
def test_high_minx_invalid_centres_rejected_before_core_solve(n,missing,monkeypatch):
    from solver import polyhedral_reduction
    cube=PolyhedralPuzzle('megaminx',n)
    sticker=next(slots[0] for slots in cube.geometry.pieces if len(slots)==1)
    cube.colors[sticker]=-1 if missing else (cube.colors[sticker]+1)%12

    def must_not_solve_core(*args,**kwargs):
        raise AssertionError('Invalid input reached the expensive core solver')

    monkeypatch.setattr(polyhedral_reduction,'solve_minx',must_not_solve_core)
    with pytest.raises(ValueError,match='enter every sticker' if missing else 'color counts'):
        solve_polyhedral(cube)


def test_extra_high_minx_cycles_preserve_the_core_and_solved_orbits():
    from solver.minx_plans import core_orbit_plan
    from solver.polyhedral import apply_word, piece_orbits
    from solver.polyhedral_cycle_symmetry import cycle_variants
    from solver.polyhedral_reduction import Transports

    cube = PolyhedralPuzzle('megaminx', 11)
    geometry = cube.geometry
    orbits = piece_orbits('megaminx', cube.n)
    targets = {i: orbit for i, orbit in enumerate(orbits) if len(orbit) == 60}
    macros, order, staged = core_orbit_plan(cube, targets)
    assert staged
    guarded = {s for i, orbit in enumerate(orbits) if i not in targets
               for p in orbit for s in geometry.pieces[p]}
    checked = set()
    for i in order:
        orbit = targets[i]
        count = len(geometry.pieces[orbit[0]])
        slots = {s for p in orbit for s in geometry.pieces[p]}
        if count not in checked:
            primitive, base = macros[i]
            original = Transports(cube, orbit, base, both_directions=True, primitive=primitive)
            variants = cycle_variants(cube, orbit, primitive, tuple(sorted(guarded)))
            expanded = Transports(cube, orbit, base, both_directions=True,
                                  primitive=primitive, cycle_roots=variants)
            target = max(expanded.roots.keys() - original.roots.keys())
            size = len(orbit)
            cycle = tuple(orbit[position] for position in
                          (target // (size * size), (target // size) % size, target % size))
            word = expanded.conjugate(cycle, primitive, simplify_result=False)
            assert len(word) == len(primitive)
            assert len(word) < len(original.conjugate(cycle, primitive, simplify_result=False))
            permutation = apply_word(geometry, word)
            assert all(permutation[s] == s for s in guarded)
            assert {geometry.stickers[s].piece for s in slots if permutation[s] != s} == set(cycle)
            for source, target_piece in zip(cycle, cycle[1:] + cycle[:1]):
                assert {permutation[s] for s in geometry.pieces[source]} == set(geometry.pieces[target_piece])
            checked.add(count)
        guarded.update(slots)
        if checked == {1, 2}:
            break
    assert checked == {1, 2}
