from random import Random

import pytest

from cube.polyhedral import Move, PolyhedralPuzzle
from scripts.audit_solvers import make_sample
from solver.fto_sgs import solve_candidate
from solver.megaminx_last_layer import _data, shorten_last_layer, solve_canonical
from solver.polyhedral import inverse_word
from solver.polyhedral_cycle_symmetry import _slot_rotations


@pytest.mark.parametrize('seed', (20261207, 20261208, 20261212))
def test_fto_table_solves_the_entered_state(seed):
    entered, _ = make_sample('fto', 3, seed, cover=True)
    initial = entered.colors[:]
    word = solve_candidate(entered)
    assert word is not None and len(word) <= 100
    assert all(move.layer == 0 for move in word)
    assert entered.colors == initial
    for move in word:
        entered.apply_move(move)
    assert entered.is_solved()
    for move in inverse_word(word, 3):
        entered.apply_move(move)
    assert entered.colors == initial


def test_megaminx_last_layer_table_matches_native_orientation_and_replay():
    rng = Random(74)
    _, macros = _data()
    cube = PolyhedralPuzzle('megaminx', 3)
    shortened = 0
    for _ in range(24):
        turns = tuple(Move(t // 5, 0, t % 5) for word in rng.sample(macros, 4) for t in word)
        canonical = cube.entered()
        rotated = cube.entered()
        axes, _, _ = rng.choice(_slot_rotations('megaminx', 3))
        rotated_turns = tuple(Move(axes[m.axis], 0, m.amount) for m in turns)
        for move in turns:
            canonical.apply_move(move)
        for move in rotated_turns:
            rotated.apply_move(move)
        canonical_finish = solve_canonical(bytes(canonical.colors))
        assert canonical_finish is not None
        for move in canonical_finish:
            canonical.apply_move(move)
        assert canonical.is_solved()
        baseline = inverse_word(rotated_turns, 5)
        finish = shorten_last_layer(rotated, baseline)
        assert len(finish) <= len(baseline)
        shortened += len(finish) < len(baseline)
        for move in finish:
            rotated.apply_move(move)
        assert rotated.is_solved()
    assert shortened
