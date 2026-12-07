import random

import pytest

from cube.cube_n import CubeN
from cube.conversion import cubies_to_facelets, facelets_to_cubies
from solver import nxn_orbits as orbit
from solver.nxn_optimize import _routes, _algorithm, _cycle_key, center_atoms
from solver.solver_n import _compress, solve_nxn


@pytest.mark.parametrize('n', [6, 7])
@pytest.mark.parametrize('wings', [False, True])
def test_short_cycle_formulas_preserve_other_piece_orbits(n, wings):
    # Check real cubie effects, including setup/inverse direction and relabelled
    # axes. Matching three markers alone cannot detect disturbed other orbits.
    for positions in orbit.orbits(n, 2 if wings else 1):
        if len(positions) != 24:
            continue
        base, start = orbit.primitive(n, positions, wings, lambda: None)
        table = _routes(n, positions, base, start, lambda: None)
        assert len(table[1]) == 24*23*22//3
        targets = random.Random(20261012).sample(sorted(table[1]), 8)
        targets += [_cycle_key(start), _cycle_key((start[0], start[2], start[1]))]
        for target in targets:
            effect = orbit._effect(n, _algorithm(table, target))
            a, b, c = [positions[i] for i in target]
            same_kind = {p: q for p, (q, count) in effect.items()
                         if count == (2 if wings else 1)}
            assert same_kind == {a: b, b: c, c: a}
            assert all(count != 3 and (wings or count == 1)
                       for _, count in effect.values())


@pytest.mark.parametrize('n', (6, 17))
def test_shared_wing_table_moves_the_right_slices_on_high_orders(n):
    from solver.nxn_optimize import _wing_commutators

    solved = CubeN.solved(n)
    for positions in orbit.orbits(n, 2):
        if len(positions) != 24:
            continue
        fixed = [p for p, piece in solved.cubies.items() if len(piece.stickers) >= 2 and p not in positions]
        maps, words, _ = _wing_commutators(n, positions)
        for index in random.Random(n).sample(range(len(words)), 4):
            work = solved.clone()
            work.apply_moves(orbit.expand(words[index], n, inner_turns=True))
            assert [work.cubies[p].home for p in positions] == [positions[j] for j in maps[index]]
            assert all(work.cubies[p] == solved.cubies[p] for p in fixed)


def test_same_colour_spare_resolves_two_wrong_centres():
    cube = CubeN.solved(6)
    positions = orbit.orbits(6, 1)[0]
    a = positions[0]
    b = next(p for p in positions if cube.cubies[p].stickers != cube.cubies[a].stickers
             and next(iter(cube.cubies[p].stickers.values())) !=
             next(iter(cube.cubies[a].stickers.values())))
    ca = next(iter(cube.cubies[a].stickers.values()))
    cb = next(iter(cube.cubies[b].stickers.values()))
    cube.cubies[a].stickers = {normal: cb for normal in cube.cubies[a].stickers}
    cube.cubies[b].stickers = {normal: ca for normal in cube.cubies[b].stickers}
    atoms = center_atoms(cube, positions, lambda: None)
    cube.apply_moves(_compress(orbit.expand(atoms, cube.n), cube.n))
    assert cube.is_solved()


def test_cancelled_route_build_does_not_cache_a_partial_table():
    from solver.nxn_optimize import _ROUTES
    positions = orbit.orbits(6, 1)[0]
    base, start = orbit.primitive(6, positions, False, lambda: None)
    _ROUTES.clear()
    def cancel():
        raise RuntimeError('cancelled during setup search')
    with pytest.raises(RuntimeError, match='cancelled during setup search'):
        _routes(6, positions, base, start, cancel)
    assert not _ROUTES


def test_compression_merges_axes_after_nested_cancellation():
    assert _compress(['R', 'U', 'F', "F'", "U'", "R'"], 6) == []
    rng = random.Random(20261012)
    moves = [f'{rng.randrange(1, 7)}{rng.choice("RULDFB")}{rng.choice(["", "2", chr(39)])}'
             for _ in range(200)]
    cube = CubeN.solved(6)
    other = cube.clone()
    cube.apply_moves(moves)
    other.apply_moves(_compress(moves, 6))
    assert cubies_to_facelets(cube.cubies, 6) == cubies_to_facelets(other.cubies, 6)


@pytest.mark.parametrize('n', [14, 15])
def test_native_inner_turns_keep_physical_state_and_reverse_in_playback(n):
    from cube.coordinates import coord_values
    from cube.ghost import inverse_move
    from renderer.turn import decompose_move

    layers = coord_values(n)[1:-1]
    atoms = [(face, layer, count) for face in 'RULDFB'
             for layer in (layers[0], layers[1], layers[-1])
             for count in (1, 2, 3)]
    atoms += [('R', layers[0], 1), ('R', layers[1], 1)]
    for atom in atoms:
        cube = CubeN.solved(n)
        other = cube.clone()
        token, = orbit.expand([atom], n, inner_turns=True)
        step, = decompose_move(token, n)
        assert step.layers == (atom[1],)
        cube.apply_move(token)
        other.apply_moves(orbit.expand([atom], n))
        assert cube.cubies == other.cubies
        cube.apply_move(inverse_move(token))
        assert cube.cubies == CubeN.solved(n).cubies

    rng = random.Random(20261130)
    rng.shuffle(atoms)
    atoms += [('R', layers[0], 1), ('R', layers[1], 1)]
    native = orbit.expand(atoms, n, inner_turns=True)
    compact = _compress(native, n, inner_turns=True)
    cube = CubeN.solved(n)
    other = cube.clone()
    cube.apply_moves(orbit.expand(atoms, n))
    other.apply_moves(compact)
    assert cube.cubies == other.cubies
    assert len(compact) < len(native)


def test_entered_state_solves_without_home_labels_and_can_cancel():
    from scripts.audit_solvers import make_sample
    cube, _ = make_sample('cube', 7, 20261012, cover=True)
    cube = CubeN(facelets_to_cubies(cubies_to_facelets(cube.cubies, 7), 7), 7)
    result = solve_nxn(cube)
    assert result.success, result.message
    cube.apply_moves(result.moves)
    assert cube.is_solved()

    class Cancelled:
        def is_set(self):
            return True
    assert not solve_nxn(cube, cancel_event=Cancelled()).success


@pytest.mark.parametrize('n', [14, 17])
def test_shared_centre_commutator_replays_the_same_independent_cycles(n):
    from itertools import product
    from cube.coordinates import coord_values, get_d_maxc
    from solver.nxn_center_batches import _commutator

    a, b, c, d = coord_values(n)[1:5]
    maximum = get_d_maxc(n)[1]
    together = _commutator('R', (a, b), (c, d), 'U', maximum, 1, 3, False)
    separate = [atom for left, right in product((a, b), (c, d))
                for atom in _commutator('R', (left,), (right,), 'U', maximum, 1, 3, False)]
    compact = lambda atoms: _compress(orbit.expand(atoms, n, inner_turns=True), n, inner_turns=True)
    batched, individual = compact(together), compact(separate)
    assert len(batched) < len(individual)
    cube = CubeN.solved(n)
    shared, reference = cube.clone(), cube.clone()
    shared.apply_moves(batched)
    reference.apply_moves(individual)
    assert shared.cubies == reference.cubies
    assert all(shared.cubies[p] == piece for p, piece in cube.cubies.items()
               if len(piece.stickers) != 1)


@pytest.mark.parametrize('backwards', (False, True))
def test_batch_preparation_uses_visible_centres_and_preserves_the_entered_state(backwards):
    from scripts.audit_solvers import make_sample
    from solver.nxn_center_batches import prepare_centres

    cube, _ = make_sample('cube', 17, 20261130, cover=True)
    snapshot = cube.clone()
    solved = CubeN.solved(17)

    def wrong_centres(work):
        return sum(piece.stickers != work.cubies[p].stickers
                   for p, piece in solved.cubies.items() if len(piece.stickers) == 1)

    moves, work = prepare_centres(cube, lambda: None, expanded=backwards,
                                  adjacent_pairs=backwards, backwards=backwards)
    assert moves and wrong_centres(work) < wrong_centres(cube)
    assert cube.cubies == snapshot.cubies
    snapshot.apply_moves(moves)
    assert snapshot.cubies == work.cubies
    assert all(work.cubies[p] == piece for p, piece in cube.cubies.items()
               if len(piece.stickers) != 1)


@pytest.mark.parametrize(('n', 'backwards'), ((6, False), (9, True)))
def test_perpendicular_centre_preparation_preserves_wings_and_fixed_centres(n, backwards):
    from scripts.audit_solvers import make_sample
    from solver.nxn_center_batches import prepare_perpendicular_centres

    cube, _ = make_sample('cube', n, 20261203, cover=True)
    snapshot = cube.clone()
    goal = CubeN.solved(n)

    def wrong_centres(work):
        return sum(work.cubies[p].stickers != piece.stickers
                   for p, piece in goal.cubies.items() if len(piece.stickers) == 1)

    moves, prepared = prepare_perpendicular_centres(cube, lambda: None, backwards=backwards)
    assert moves and wrong_centres(prepared) < wrong_centres(cube)
    assert cube.cubies == snapshot.cubies
    snapshot.apply_moves(moves)
    assert snapshot.cubies == prepared.cubies
    assert all(prepared.cubies[p] == piece for p, piece in cube.cubies.items()
               if len(piece.stickers) != 1 or sum(value != 0 for value in p) == 1)


@pytest.mark.parametrize('n', (6, 9, 17))
def test_fast6_layouts_preserve_exact_cubie_permutations(n):
    from solver.nxn_gullicube import _layouts, _templates

    positions, layouts = _layouts(n)
    _, destinations, sources, words, _ = _templates()
    solved = CubeN.solved(n)
    sample = random.Random(73).sample(range(len(words)), 12)
    for mapped, turns in layouts:
        for i in sample:
            replay = solved.clone()
            replay.apply_moves(turns[move] for move in words[i])
            actual = {p: piece.home for p, piece in replay.cubies.items()
                      if piece != solved.cubies[p]}
            expected = {positions[mapped[dest]]: positions[mapped[src]]
                        for dest, src in zip(destinations[i], sources[i]) if dest != src}
            assert actual == expected


def test_fast6_high_order_endgame_uses_the_entered_colours():
    from solver.nxn_gullicube import _layouts, _templates, prepare_fast6_centres

    n = 17
    _, layouts = _layouts(n)
    _, _, _, words, _ = _templates()
    _, turns = layouts[-1]
    cube = CubeN.solved(n)
    cube.apply_moves(turns[move] for move in words[0])
    entered = CubeN(facelets_to_cubies(cubies_to_facelets(cube.cubies, n), n), n)
    assert not entered.is_solved()

    moves, prepared = prepare_fast6_centres(entered, lambda: None, endgame_only=True)
    assert moves and prepared.is_solved()
    entered.apply_moves(moves)
    assert entered.cubies == prepared.cubies


def test_centre_batch_with_middle_and_opposite_slices_preserves_fixed_pieces():
    from itertools import product
    from cube.coordinates import coord_values, get_d_maxc
    from solver.nxn_center_batches import _commutator

    n = 15
    a, b = coord_values(n)[1:3]
    outer = get_d_maxc(n)[1]
    joined = _commutator('R', (0, a), (-a, b), 'U', outer, 1, 3, False)
    separate = [move for left, right in product((0, a), (-a, b))
                for move in _commutator('R', (left,), (right,), 'U', outer, 1, 3, False)]
    source = CubeN.solved(n)
    work, expected = source.clone(), source.clone()
    tokens = orbit.expand(joined, n, inner_turns=True, physical_middle=True)
    assert any(token.startswith('M') for token in tokens)
    work.apply_moves(_compress(tokens, n, inner_turns=True))
    expected.apply_moves(orbit.expand(separate, n, inner_turns=True))
    assert work.cubies == expected.cubies
    assert all(work.cubies[p] == piece for p, piece in source.cubies.items()
               if len(piece.stickers) != 1 or sum(value != 0 for value in p) == 1)


@pytest.mark.parametrize(('n', 'backwards'), ((12, False), (13, True)))
def test_wide_centre_preparation_replays_three_or_more_layers(n, backwards):
    from cube.ghost import custom_move
    from scripts.audit_solvers import make_sample
    from solver.nxn_wide_centres import _prepare

    cube, _ = make_sample('cube', n, 20261203, cover=True)
    entered = cube.clone()
    solved = CubeN.solved(n)
    moves, prepared = _prepare(cube, lambda: None, width=4, backwards=backwards)

    assert any(move.startswith('@B') and len(custom_move(move)[1][1]) >= 3 for move in moves)
    assert cube.cubies == entered.cubies
    entered.apply_moves(moves)
    assert entered.cubies == prepared.cubies
    assert all(prepared.cubies[p] == piece for p, piece in cube.cubies.items()
               if len(piece.stickers) != 1 or sum(value != 0 for value in p) == 1)
    assert sum(prepared.cubies[p].stickers != piece.stickers for p, piece in solved.cubies.items()) < (
        sum(cube.cubies[p].stickers != piece.stickers for p, piece in solved.cubies.items())
    )


def test_reordering_independent_centre_words_preserves_the_scrambled_state():
    from solver.result import SolveStage
    from solver.solver_n import _reorder_centre_stages

    n = 12
    groups = orbit.orbits(n, 1)[:2]
    stages = [SolveStage('core', '', ["F'"])]
    for group, setup in zip(groups, ('U', 'F')):
        atoms, _ = orbit.primitive(n, group, False, lambda: None)
        moves = orbit.expand(atoms, n, inner_turns=True)
        stages.append(SolveStage('centres', '', [setup, *moves, setup + "'"]))
    original = _compress([move for stage in stages for move in stage.moves], n, inner_turns=True)
    shorter, ordered = _reorder_centre_stages(stages, len(groups), n, lambda: None)

    assert ordered[0] == stages[0]
    assert len(shorter) < len(original)
    cube = CubeN.solved(n)
    reordered = cube.clone()
    cube.apply_moves(original)
    reordered.apply_moves(shorter)
    assert reordered.cubies == cube.cubies
