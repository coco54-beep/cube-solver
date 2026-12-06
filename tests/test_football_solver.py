"""Tuttminx / football reduction solver: legality replay and step-count guard."""

import random

import pytest

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import solve_polyhedral


def _scramble(n, seed, turns):
    cube = PolyhedralPuzzle.solved('football', n)
    rng = random.Random(seed)
    moves = cube.moves()
    for _ in range(turns):
        move = rng.choice(moves)
        order = cube.geometry.spec.order(move.axis)
        amount = rng.randrange(1, order)
        cube.apply_move(move.__class__(move.axis, move.layer,
                                       amount*cube.geometry.spec.step(move.axis)))
    return cube


@pytest.mark.parametrize("order,seed,turns,limit", [
    (3, 0, 20, 1500),
    (3, 1, 20, 1500),
    (5, 0, 16, 2600),
])
def test_football_solution_replays_and_stays_compact(order, seed, turns, limit):
    cube = _scramble(order, seed, turns)
    solution = solve_polyhedral(cube)

    replay = cube.entered()
    for move in solution:
        replay.apply_move(move)
    assert replay.is_solved()
    # Guards the protected-orbit macro reduction from silently regressing.
    assert len(solution) < limit


@pytest.mark.parametrize('order', (3, 5))
def test_alternate_cycles_preserve_the_finished_orbits(order):
    from solver.football import _assets
    from solver.polyhedral import apply_word, piece_orbits
    from cube.polyhedral import Move

    cube = PolyhedralPuzzle('football', order)
    geometry = cube.geometry
    orbits = piece_orbits('football', order)
    original = _assets()[str(order)]
    schedule = original['alternate_schedule']
    assert set(schedule['order']) == set(original['order'])
    assert sum(len(row['word']) for row in schedule['cycles'].values()) < sum(
        len(row['word']) for row in original['cycles'].values())
    fixed = {s for i, orbit in enumerate(orbits) if i not in schedule['order']
             for p in orbit for s in geometry.pieces[p]}
    for index in schedule['order']:
        row = schedule['cycles'][str(index)]
        action = apply_word(geometry, tuple(Move(*m) for m in row['word']))
        base = row['base']
        assert all(action[s] == s for s in fixed)
        assert {p for p in orbits[index] if any(action[s] != s for s in geometry.pieces[p])} == set(base)
        for a, b in zip(base, base[1:] + base[:1]):
            assert {action[s] for s in geometry.pieces[a]} == set(geometry.pieces[b])
        assert all(action[action[action[s]]] == s for p in orbits[index] for s in geometry.pieces[p])
        fixed.update(s for p in orbits[index] for s in geometry.pieces[p])


def test_fifth_order_beam_can_finish_with_the_original_flip_basis(monkeypatch):
    from solver.football import _solve_football_with_beam
    import solver.football_flips as flips
    import solver.high_minx_reduction as reduction

    cube = _scramble(5, 15, 30).entered()
    initial = tuple(cube.colors)
    atom = cube.moves()[0]

    def single_turn(work, *args, **kwargs):
        work.apply_move(atom)
        return (atom,)

    monkeypatch.setattr(reduction, 'native_beam', single_turn)
    monkeypatch.setattr(flips, 'paired_flip_word', lambda *args, **kwargs: None)
    solution = _solve_football_with_beam(cube, cycle_roots={})
    replay = cube.entered()
    for move in solution:
        replay.apply_move(move)
    assert replay.is_solved() and tuple(cube.colors) == initial


@pytest.mark.parametrize('seed,turns', [(57, 10), (58, 12), (152, 13), (148, 16)])
def test_fifth_order_entered_colours_find_short_words(seed, turns):
    from cube.polyhedral_scramble import scramble
    from solver.polyhedral import inverse_word

    source = PolyhedralPuzzle('football', 5)
    scramble(source, turns, seed)
    entered = source.entered()
    initial = tuple(entered.colors)
    solution = solve_polyhedral(entered)
    assert 0 < len(solution) <= turns
    for move in solution:
        entered.apply_move(move)
    assert entered.is_solved()
    for move in inverse_word(solution, entered.geometry.spec.turn_order):
        entered.apply_move(move)
    assert tuple(entered.colors) == initial


def test_joint_preparation_preserves_core_and_completed_orbit_colours():
    from cube.polyhedral import Move
    from solver.football import _assets
    from solver.football_preparation import prepare
    from solver.polyhedral import piece_orbits

    entered = PolyhedralPuzzle('football', 5)
    schedule = _assets()['5']['alternate_schedule']
    completed = schedule['order'][:2]
    target = schedule['order'][2]
    orbits = piece_orbits('football', 5)
    goal = tuple(entered.colors)
    for raw in schedule['cycles'][str(target)]['word']:
        entered.apply_move(Move(*raw))
    positions = lambda orbit: [s for piece in orbits[orbit] for s in entered.geometry.pieces[piece]]
    guard = [slot for i in range(len(orbits)) if i not in schedule['order'] or i in completed
             for slot in positions(i)]
    targets = positions(target)
    errors = sum(entered.colors[i] != goal[i] for i in targets)
    solution = prepare(entered, sum(1 << i for i in completed), 1 << target)
    assert solution
    for move in solution:
        entered.apply_move(move)
    assert all(entered.colors[i] == goal[i] for i in guard)
    assert sum(entered.colors[i] != goal[i] for i in targets) < errors
