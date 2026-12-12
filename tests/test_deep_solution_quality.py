"""Shorter fixed-slot solutions keep full colours and physical replay valid."""
import random

import pytest

from cube.polyhedral import Move, PolyhedralPuzzle, dot
from demo.expanded_support import scramble
from solver.polyhedral import apply_word, solve_polyhedral
from solver.solution_loops import _commute_reduce, _state_bridges, shorten_polyhedral_word


@pytest.mark.parametrize('kind,n',[
    ('starminx_i',3),('pentultimate',3),('master_pentultimate',3),
    ('dogic_i',3),('dogic_20',3),('siamese_a',3),
    ('pentagonal_prism',3),('professor_pentagonal',5),('masterball',4)])
def test_bridge_shortcuts_preserve_entire_visible_state_and_leave_input(kind,n):
    from solver.polyhedral_optimize import _atoms
    source=scramble(PolyhedralPuzzle(kind,n),92,30).entered()
    before=tuple(source.colors);rng=random.Random(305);atoms=_atoms(source)
    word=tuple(rng.choice(atoms) for _ in range(140))
    reduced=_state_bridges(source,word,budget=.1)
    assert len(reduced)<=len(word) and tuple(source.colors)==before
    original=source.clone();changed=source.clone()
    for move in word:original.apply_move(move)
    for move in reduced:changed.apply_move(move)
    assert original.colors==changed.colors


def test_bridge_deadline_and_cancellation():
    cube=PolyhedralPuzzle('pentagonal_prism',3)
    word=tuple(cube.moves())*20
    assert _state_bridges(cube,word,budget=0)==word
    with pytest.raises(InterruptedError):_state_bridges(cube,word,lambda:True)


def test_commuting_opposite_face_turns_cancel_through_each_other():
    cube = PolyhedralPuzzle('megaminx', 3)
    axes = cube.geometry.spec.axes
    opposite = next(i for i, axis in enumerate(axes) if dot(axes[0], axis) < -.999)
    a, b = Move(0, 0, 1), Move(opposite, 0, 1)
    word = (a, b, a.inverse(5), b.inverse(5)) * 2
    assert _commute_reduce(cube, word) == ()


def test_bridge_uses_cheapest_suffix_instead_of_farthest_reachable_state():
    cube = PolyhedralPuzzle('pyraminx', 3)
    word = (Move(3, 1, 2), Move(3, 1, 1), Move(2, 0, 2),
            Move(3, 1, 2), Move(0, 1, 1), Move(2, 0, 1))
    reduced = _state_bridges(cube, word, budget=2)
    assert len(reduced) == 2
    assert apply_word(cube.geometry, reduced) == apply_word(cube.geometry, word)


def test_two_turn_bridge_can_bypass_every_intermediate_state():
    cube = PolyhedralPuzzle('pentagonal_prism', 3)
    a, b, setup = Move(0, 0, 2), Move(1, 0, 2), Move(0, 1, 2)
    detour = (setup, a, b, setup.inverse(10))
    assert len(_state_bridges(cube, detour, budget=2)) > 2
    shorter = _state_bridges(cube, detour, budget=2, two_turns=True)
    assert len(shorter) == 2
    assert apply_word(cube.geometry, shorter) == apply_word(cube.geometry, detour)


def test_rotated_cycle_can_use_formula_without_setup_turns():
    from solver.master_brilic import prepared_cycles
    from solver.polyhedral import piece_orbits
    from solver.polyhedral_cycle_symmetry import rotated_cycles
    from solver.polyhedral_reduction import Transports

    cube = PolyhedralPuzzle('master_brilic', 3)
    index, orbit = next((i, orbit) for i, orbit in enumerate(piece_orbits(cube.puzzle_kind, 3))
                        if len(orbit) == 60)
    primitive, base = prepared_cycles(cube, {index: orbit})[index]
    target, rotated = next(pair for pair in rotated_cycles(cube, base, primitive)
                           if set(pair[0]) != set(base))
    original = Transports(cube, orbit, base, both_directions=True)
    multiple = Transports(cube, orbit, base, both_directions=True, primitive=primitive)
    old_word = original.conjugate(target, primitive, simplify_result=False)
    new_word = multiple.conjugate(target, primitive, simplify_result=False)
    assert len(new_word) == len(rotated) < len(old_word)
    geometry = cube.geometry
    permutation = apply_word(geometry, new_word)
    expected = set(target)
    assert {geometry.stickers[s].piece for s, t in enumerate(permutation) if s != t} == expected
    for source, destination in zip(target, target[1:] + target[:1]):
        assert {permutation[s] for s in geometry.pieces[source]} == set(geometry.pieces[destination])


def test_brilic_short_stages_preserve_the_already_restored_orbits():
    from solver.master_brilic import _stage_cycles, prepared_plan
    from solver.polyhedral import piece_orbits

    cube = PolyhedralPuzzle('master_brilic', 3)
    geometry = cube.geometry
    targets = {i: orbit for i, orbit in enumerate(piece_orbits('master_brilic', 3))
               if len(orbit) == 60}
    stages = prepared_plan(cube, targets)
    assert [(index, len(word)) for index, word, _, _ in stages] == [(1, 16), (0, 8), (3, 8)]
    future = {s for orbit in targets.values() for piece in orbit for s in geometry.pieces[piece]}
    fixed = set(range(len(geometry.stickers))) - future
    for index, word, base, variants in stages:
        roots = _stage_cycles(cube, targets[index], word, tuple(fixed), None)
        assert roots and len(roots[0][1]) == (12 if index == 1 else 8)
        for trip, formula in ((base, word), *variants, *roots[::127]):
            action = apply_word(geometry, formula)
            assert all(action[s] == s for s in fixed)
            moved = {p for p in targets[index] if any(action[s] != s for s in geometry.pieces[p])}
            assert moved == set(trip)
            for source, destination in zip(trip, trip[1:] + trip[:1]):
                assert {action[s] for s in geometry.pieces[source]} == set(geometry.pieces[destination])
                assert all(action[action[action[s]]] == s for s in geometry.pieces[source])
        fixed.update(s for piece in targets[index] for s in geometry.pieces[piece])


@pytest.mark.parametrize('kind,n', [
    ('icosahedron', 4), ('icosahedron', 5), ('football', 5),
    ('megaminx', 4), ('megaminx', 5), ('starminx_i', 3),
])
def test_short_cycles_move_only_the_advertised_triple(kind, n):
    from solver.polyhedral import piece_orbits
    from solver.polyhedral_cycle_symmetry import single_overlap_cycles
    from solver.starminx import _petal_cycles

    cube = PolyhedralPuzzle(kind, n)
    g = cube.geometry
    checked = 0
    for index, orbit in enumerate(piece_orbits(kind, n)):
        if len(orbit) != 60:
            continue
        petals = kind == 'starminx_i'
        roots = (_petal_cycles(cube, orbit, None) if petals else
                 single_overlap_cycles(cube, index, None))
        for trip, word in tuple(roots)[::251]:
            assert len(word) == (14 if petals else 8)
            assert len(set(trip)) == 3 and set(trip) <= set(orbit)
            action = apply_word(g, word)
            assert {g.stickers[s].piece for s, t in enumerate(action) if s != t} == set(trip)
            for source, target in zip(trip, trip[1:] + trip[:1]):
                assert {action[s] for s in g.pieces[source]} == set(g.pieces[target])
            assert all(action[action[t]] == s for s, t in enumerate(action))
            checked += 1
    assert checked


@pytest.mark.parametrize('index,free', [(7, (1, 2, 4, 5, 6)), (4, (5, 6))])
def test_fifth_order_icosahedron_short_centres_respect_completed_rings(index, free):
    from solver.icosahedron import _centre_exchanges
    from solver.polyhedral import piece_orbits

    cube = PolyhedralPuzzle('icosahedron', 5)
    g = cube.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    roots, protected = _centre_exchanges(cube, orbits, index, None)
    assert roots
    assert set(protected) == {s for i, orbit in enumerate(orbits) if i not in free and i != index
                              for p in orbit for s in g.pieces[p]}
    for triple, word in roots:
        assert len(word) == 4
        action = apply_word(g, word)
        assert all(action[s] == s for s in protected)
        assert {p for p in orbits[index] if action[g.pieces[p][0]] != g.pieces[p][0]} == set(triple)
        for a, b in zip(triple, triple[1:] + triple[:1]):
            assert action[g.pieces[a][0]] == g.pieces[b][0]


def test_visible_centre_exchange_needs_fewer_cycles_than_hidden_labels():
    from solver.centre_assignments import centre_assignments
    from solver.nxn_orbits import parity, three_cycles

    goal = (0, 0, 1, 1, 2, 2)
    labelled = (0, 2, 3, 4, 5, 1)
    entered = tuple(goal[target] for target in labelled)
    candidates = tuple(centre_assignments(goal, labelled))
    assert len(three_cycles(labelled)) == 2
    assert candidates and min(len(three_cycles(candidate)) for candidate in candidates) == 1
    for candidate in candidates:
        assert sorted(candidate) == list(range(len(goal)))
        assert not parity(candidate)
        assert tuple(goal[target] for target in candidate) == entered


@pytest.mark.parametrize('permutation', [
    (1, 2, 3, 4, 0, 6, 7, 5),  # Odd cycles can split into three shorter odd cycles.
    (1, 2, 3, 0, 5, 6, 7, 4),  # Two even cycles can be joined at an odd interval.
])
def test_cheaper_pivot_candidates_match_minimum_cycle_count(permutation):
    from solver.nxn_orbits import three_cycles
    from solver.polyhedral_reduction import _cycle_splits, _oriented_triples

    triples = _oriented_triples(len(permutation))
    count = len(three_cycles(permutation))
    for (a, b, c), eligible in zip(triples, _cycle_splits(permutation, triples)):
        child = list(permutation)
        child[a], child[b], child[c] = child[c], child[a], child[b]
        assert bool(eligible) == (len(three_cycles(child)) == count - 1)


@pytest.mark.parametrize('kind,seed,limit', [('master_pentultimate', 9012, 1500),
                                           ('starminx_i', 20261201, 1060)])
def test_long_puzzles_use_shorter_complete_words(kind, seed, limit):
    from cube.polyhedral_scramble import scramble as randomize, scramble_length

    cube = PolyhedralPuzzle(kind, 3)
    randomize(cube, scramble_length(cube), seed)
    entered = cube.entered()
    assert not entered.scramble_history
    word = solve_polyhedral(entered)
    assert len(word) < limit
    for move in word:
        entered.apply_move(move)
    assert entered.is_solved()


@pytest.mark.parametrize('kind,n',[
    ('master_pentultimate',3),('master_brilic',3),('dogic_20',3),
    ('siamese_b',3),('professor_pentagonal',5)])
def test_new_family_production_route_shortens_actual_state_solution(monkeypatch,kind,n):
    import solver.solution_loops as module
    cube=scramble(PolyhedralPuzzle(kind,n),20261103,100).entered()
    before=tuple(cube.colors);counts=[]
    def measured(model,word,cancel=None):
        original=tuple(word);reduced=shorten_polyhedral_word(model,original,cancel)
        counts.append((len(original),len(reduced)))
        return reduced
    monkeypatch.setattr(module,'shorten_polyhedral_word',measured)
    result=solve_polyhedral(cube)
    assert counts and all(after<=before for before,after in counts)
    assert tuple(cube.colors)==before and not cube.scramble_history
    replay=cube.clone()
    for move in result:replay.apply_move(move)
    assert replay.is_solved()


def test_invalid_shortened_result_falls_back_to_original(monkeypatch):
    import solver.solution_loops as module
    cube=scramble(PolyhedralPuzzle('dogic_20',3),96,30).entered()
    word=tuple(cube.moves())*20
    monkeypatch.setattr(module,'shorten_visible_loops',lambda *args:())
    assert shorten_polyhedral_word(cube,word)==word


def test_colour_planner_reduces_actual_brilic_stage_and_verifies_full_solution(monkeypatch):
    import solver.polyhedral_reduction as module
    from solver.master_brilic import solve_master_brilic
    original=module.color_orbit_word;counts=[]
    def measured(cube,transports,orbit,primitive,fallback,*args,**kwargs):
        result=original(cube,transports,orbit,primitive,fallback,*args,**kwargs)
        counts.append((len(fallback),len(result)))
        return result
    monkeypatch.setattr(module,'color_orbit_word',measured)
    cube=scramble(PolyhedralPuzzle('master_brilic',3),20261104,100).entered()
    before=tuple(cube.colors);word=solve_master_brilic(cube)
    assert counts and all(after<=before for before,after in counts)
    assert any(after<before for before,after in counts)
    assert tuple(cube.colors)==before
    for move in word:cube.apply_move(move)
    assert cube.is_solved()


def test_colour_planner_deadline_cancel_and_rejects_false_macro(monkeypatch):
    from solver.master_brilic import prepared_cycles
    from solver.polyhedral import piece_orbits,inverse_word
    from solver.polyhedral_reduction import Transports,color_orbit_word
    cube=PolyhedralPuzzle('master_brilic',3)
    orbits=piece_orbits('master_brilic',3)
    index,orbit=next((i,o) for i,o in enumerate(orbits) if len(o)==60 and len(cube.geometry.pieces[o[0]])==1)
    primitive,base=prepared_cycles(cube,{index:orbit})[index]
    for move in primitive:cube.apply_move(move)
    fallback=inverse_word(primitive,5);transports=Transports(cube,orbit,base,both_directions=True)
    assert color_orbit_word(cube,transports,orbit,primitive,fallback,budget=0)==fallback
    transports.cancel=lambda:True
    with pytest.raises(InterruptedError):color_orbit_word(cube,transports,orbit,primitive,fallback)
    transports.cancel=None
    monkeypatch.setattr(transports,'conjugate',lambda *args:())
    assert color_orbit_word(cube,transports,orbit,primitive,fallback,budget=1)==fallback


@pytest.mark.parametrize('kind',('mixup_333','mixup_334','mixup_344','mixup_444',
                                'mixup_plus_333','mixup_plus_334','mixup_plus_344','mixup_plus_444'))
def test_neutral_setups_with_same_shell_keep_identical_cuts_and_successor_shells(kind):
    from solver.mixup_reduction import geometry
    model=geometry(kind);root=tuple(model.cube.frames);features,key,_=model.describe(root)
    alias=next(child for child,move in model.children(root,features,complete=True)
               if child!=root and model.describe(child)[1]==key)
    def edges(frames):
        fs=model.state_features(frames)
        return {move:model.describe(child)[1] for child,move in model.children(frames,fs,complete=True)}
    assert edges(root)==edges(alias)
