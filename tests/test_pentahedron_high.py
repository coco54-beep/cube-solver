"""Short prism solutions preserve complete actions and entered-state goals."""
import pytest

from cube.polyhedral import Move,PolyhedralPuzzle
from cube.polyhedral_scramble import scramble as app_scramble, scramble_length
from services.solve_service import CancelToken, SolveService
from solver.polyhedral import apply_word, inverse_word, scramble
from solver.drum_prism import _colored_core,_record
from solver.pentahedron_high import _rules,shorten_pentahedron


@pytest.mark.parametrize('n',(4,5))
def test_every_short_rule_has_the_claimed_full_sticker_action(n):
    cube=PolyhedralPuzzle('pentahedron',n)
    rules,atoms=_rules(n)
    for permutation,word in rules.items():
        assert bytes(apply_word(cube.geometry,word))==permutation
        assert len(word)<=3
    for move in atoms.values():
        assert move.amount%cube.geometry.spec.step(move.axis)==0


@pytest.mark.parametrize('n',(4,5))
@pytest.mark.parametrize('seed',(0,7,13,29,54))
def test_shortening_replays_without_scramble_history_and_preserves_input(n,seed):
    cube=PolyhedralPuzzle('pentahedron',n)
    scramble(cube,60,seed)
    cube=cube.entered()
    before=tuple(cube.colors)
    original=_colored_core(cube,_record(cube),None,None)
    shorter=shorten_pentahedron(cube,original)
    assert len(shorter)<=len(original)
    assert tuple(cube.colors)==before
    replay=cube.entered()
    for move in shorter:replay.apply_move(move)
    assert replay.is_solved()


@pytest.mark.parametrize('n',(4,5))
def test_shortener_removes_a_redundant_inverse_excursion(n):
    cube=PolyhedralPuzzle('pentahedron',n)
    move=cube.moves()[0]
    word=[move,move.inverse(cube.geometry.spec.turn_order)]
    assert shorten_pentahedron(cube,word)==()


def test_shortener_propagates_cancellation():
    cube=PolyhedralPuzzle('pentahedron',4)
    with pytest.raises(InterruptedError):
        shorten_pentahedron(cube,[Move(0,0,3)],cancel=lambda:True)


def test_shortener_rejects_a_candidate_that_does_not_solve_the_entered_state():
    cube=PolyhedralPuzzle('pentahedron',4)
    move=cube.moves()[0]
    cube.apply_move(move)
    invalid=[Move(1,0,3),Move(1,0,3)]
    assert shorten_pentahedron(cube,invalid)==tuple(invalid)


@pytest.mark.parametrize('n', (4, 5))
def test_prism_transversals_fix_all_preceding_stickers(n):
    cube = PolyhedralPuzzle('pentahedron', n)
    record = _record(cube)
    points = record['points']
    index = {point: i for i, point in enumerate(points)}
    for pivot, row in enumerate(record['rows']):
        for slot, (permutation, moves) in row.items():
            action = apply_word(cube.geometry, tuple(Move(*move) for move in moves))
            assert [index[action[point]] for point in points] == permutation
            assert permutation[pivot] == int(slot)
            assert permutation[pivot + 1:] == list(range(pivot + 1, len(points)))
            assert len(moves) <= 60


@pytest.mark.parametrize(('n', 'turns', 'limit'), ((4, None, 180), (5, None, 235), (4, 4, 4), (5, 4, 4)))
def test_app_returns_short_verified_routes_from_colours(n, turns, limit):
    source = PolyhedralPuzzle('pentahedron', n)
    app_scramble(source, turns or scramble_length(source), 20261201)
    colors = tuple(source.colors)
    cube = PolyhedralPuzzle('pentahedron', n, colors=colors)
    assert not cube.scramble_history

    results = []
    SolveService()._run(cube.clone(), results.append, None, CancelToken())
    result, = results
    assert result.success, result.message
    assert 0 < len(result.moves) <= limit
    for move in result.moves:
        cube.apply_move(move)
    assert cube.is_solved()
    for move in inverse_word(result.moves, cube.geometry.spec.turn_order):
        cube.apply_move(move)
    assert tuple(cube.colors) == colors
