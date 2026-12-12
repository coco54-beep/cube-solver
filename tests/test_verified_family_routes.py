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


@pytest.mark.parametrize(('kind','n','seed','limit'), (
    ('axis',3,20261211,48), ('windmill',3,20261211,46), ('fisher',3,20261211,47),
    ('axis',4,20261206,175), ('windmill',4,20261206,160), ('fisher',4,20261206,160),
))
def test_diagonal_routes_restore_independently_entered_shapes(kind,n,seed,limit):
    from random import Random
    from cube.high_shape import equivalent_pieces
    from cube.mastermorphix import make_piece
    from cube.scramble import random_scramble
    from cube.shape_cube import AxisCube,FisherCube,WindmillCube,physical_signature

    factory = {'axis':AxisCube,'fisher':FisherCube,'windmill':WindmillCube}[kind]
    source = factory.solved(n=n)
    source.apply_moves(random_scramble(n,Random(seed)))
    pieces = {}
    homes = set()
    for pos,piece in source.cubies.items():
        home,frame = piece.home,piece.frame
        if n == 4:
            options = equivalent_pieces(source,home,frame,pos)
            home,frame = next((h,f) for h,f in options if h not in homes)
        pieces[pos] = make_piece(home,pos,frame,n)
        homes.add(home)
    entered = factory(pieces,n=n)
    initial = physical_signature(entered)
    assert initial == physical_signature(source)
    moves = _app_solution(entered)
    assert 0 < len(moves) < limit
    if n == 4:
        from cube.ghost import custom_move

        inner = [m for m in moves if m.startswith('@B')]
        assert inner
        for move in inner:
            _,(axis,layers),angle = custom_move(move)
            step, = decompose_move(move,4)
            assert (step.axis,step.layers,step.angle) == (axis,layers,angle)
    replay = entered.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves(inverse_move(move) for move in reversed(moves))
    assert physical_signature(replay) == physical_signature(entered) == initial


@pytest.mark.parametrize(('n', 'max_steps'), [(4, 100), (5, 125), (6, 210), (7, 310)])
def test_high_pyraminx_solves_entered_colours_without_long_reduction(n, max_steps):
    from scripts.audit_solvers import make_sample

    cube, _ = make_sample('pyraminx', n, 20261203, cover=True)
    moves = _app_solution(cube)
    assert len(moves) <= max_steps
    replay = cube.entered()
    order = cube.geometry.spec.turn_order
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, order):
        replay.apply_move(move)
    assert replay.colors == cube.colors


@pytest.mark.parametrize(('n', 'limit'), ((5, 115), (7, 285)))
def test_high_skewb_uses_short_cycle_finishes_from_entered_colours(n, limit):
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('skewb', n, 20261203, cover=True)
    moves = _app_solution(entered)
    assert len(moves) <= limit
    replay = entered.entered()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert replay.colors == entered.colors


@pytest.mark.parametrize('kind,n,limit', (
    ('dino', 4, 72), ('dino', 6, 140),
    ('dino_skewb', 4, 275), ('dayan_dino_skewb', 4, 110),
))
def test_dino_and_lattice_reductions_shorten_without_recorded_turns(kind, n, limit):
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample(kind, n, 20261203, cover=True)
    assert entered.scramble_history is None
    colours = list(entered.colors)
    moves = _app_solution(entered)
    assert len(moves) <= limit
    assert entered.colors == colours
    replay = entered.entered()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert replay.colors == colours


@pytest.mark.parametrize('n,limit', ((4, 82), (5, 108), (6, 201), (7, 258)))
def test_high_tower_short_cycles_preserve_the_entered_state(n, limit):
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('moyu', n, 20261203, cover=True)
    moves = _app_solution(entered)
    assert len(moves) <= limit
    replay = entered.entered()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert replay.colors == entered.colors


def test_mirror_tower_joint_search_restores_fixed_centres_in_a_short_word():
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('mirror_tower', 3, 20261208)
    moves = _app_solution(entered)
    assert len(moves) <= 13
    replay = entered.clone()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert replay.colors == entered.colors


@pytest.mark.parametrize('kind,n,limit', (
    ('megaminx', 2, 115), ('megaminx', 4, 765), ('pyraminx_crystal', 3, 480),
    ('starminx_i', 3, 1015), ('mf8_bauhinia_minx', 3, 1050), ('aj_curvy_dinominx_4', 4, 450),
    ('master_pentultimate', 3, 910),
))
def test_dodecahedral_routes_shorten_entered_colours_and_replay(kind, n, limit):
    entered = PolyhedralPuzzle.solved(kind, n)
    scramble(entered, scramble_length(entered), 20261203)
    entered = entered.entered()
    colours = list(entered.colors)
    moves = _app_solution(entered)
    assert len(moves) <= limit
    assert entered.colors == colours
    replay = entered.entered()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    assert replay.colors == colours


@pytest.mark.parametrize('kind', ('fisher_skewb', 'container', 'skewb_rhombic'))
def test_special_skewb_shells_solve_the_entered_orientation_in_a_short_word(kind):
    from cube.container import ContainerCube
    from cube.fisher_skewb import FisherSkewbCube

    factories = {'fisher_skewb': FisherSkewbCube.solved, 'container': ContainerCube.solved,
                 'skewb_rhombic': lambda: PolyhedralPuzzle.solved('skewb_rhombic', 3)}
    cube = factories[kind]()
    scramble(cube, 30, 20261203)
    entered = cube.entered()
    moves = _app_solution(entered)
    assert len(moves) <= 14
    replay = entered.clone()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, entered.geometry.spec.turn_order):
        replay.apply_move(move)
    if kind == 'skewb_rhombic':
        assert replay.colors == entered.colors
    else:
        assert replay.pieces == entered.pieces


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


def test_app_uses_joint_centre_and_short_wing_routes_on_eight_by_eight():
    from scripts.audit_solvers import make_sample

    cube, _ = make_sample('cube', 8, 20261203)
    moves = _app_solution(cube)
    assert len(moves) <= 930
    replay = cube.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()


@pytest.mark.parametrize('strategy', ('_centre_beam_paths', 'wing_followups5'))
def test_five_by_five_joint_search_shortens_complete_solution(monkeypatch, strategy):
    from scripts.audit_solvers import make_sample
    from solver import nxn_optimize
    from solver.result import SolveResult

    monkeypatch.setattr('services.solution_cache.lookup', lambda *_: None)
    monkeypatch.setattr('services.solution_cache.remember', lambda *_: None)
    monkeypatch.setattr('solver.solver5._CENTRE_GUIDED_MIN_LENGTH', float('inf'))
    monkeypatch.setattr('solver.solver5._rotated_orbit_route',
                        lambda *_: SolveResult(False, [], '', 0, 0))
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


def test_five_by_five_ranks_wings_with_both_centre_orbits():
    from scripts.audit_solvers import make_sample

    entered, _ = make_sample('cube', 5, 72620)
    moves = _app_solution(entered)
    assert len(moves) <= 169
    replay = entered.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves(inverse_move(move) for move in reversed(moves))
    assert replay.cubies == entered.cubies


@pytest.mark.parametrize('frame', ('x', 'z'))
def test_five_by_five_rotated_word_preserves_the_physical_move(frame):
    from cube.coordinates import coord_values
    from cube.cube5 import Cube5
    from solver.solver5 import _moves_in_input_frame

    source = Cube5.solved()
    source.apply_moves("3R U 3F' M E 3U' 3L S".split())
    layer = coord_values(source.n)[-2]
    word = "R' 2U 3F2 M E' S2".split() + [f'@B0,{layer}:-90', f'@B1,{-layer}:90', f'@B2,{layer}:180']
    expected = source.clone()
    expected.apply_moves([frame, *word, inverse_move(frame)])
    moves = list(_moves_in_input_frame(word, frame))
    replay = source.clone()
    replay.apply_moves(moves)
    assert replay.cubies == expected.cubies
    replay.apply_moves([inverse_move(move) for move in reversed(moves)])
    assert replay.cubies == source.cubies


def test_five_by_five_rechecks_both_frames_if_initial_solution_stays_long(monkeypatch):
    from cube.cube5 import Cube5
    from solver import solver5, solver_n
    from solver.result import SolveResult

    source = Cube5.solved()
    source.apply_moves("L F R B D R".split())
    short = "R' D' B' R' F' L'".split()
    long = ["R", "U", "R'", "U'"] * 42 + short
    assert solver_n._compress(long, 5, inner_turns=True) == long
    calls = []

    def rotated(cube, frame, event):
        calls.append(frame)
        moves = long if frame == 'x' else short
        return SolveResult(True, moves, '', 0, len(moves))

    monkeypatch.setattr('solver.normal_shallow.solve_shallow', lambda *_: None)
    monkeypatch.setattr(solver5, '_solve_5x5', lambda *a, **kw: SolveResult(False, [], '', 0, 0))
    monkeypatch.setattr(solver_n, 'solve_nxn', lambda *a, **kw: SolveResult(True, long, '', 0, len(long)))
    monkeypatch.setattr(solver5, '_rotated_orbit_route', rotated)
    assert _app_solution(source) == short
    assert calls == ['x', 'z']


@pytest.mark.parametrize(('kind', 'order', 'seed', 'limit'), [
    ('master_brilic', 3, 20261201, 1170),
    ('icosahedron', 2, 72138, 350),
    ('icosahedron', 2, 20261204, 167),
    ('master_pentultimate', 3, 81203, 1000),
    ('football', 5, 73019, 2800),
    ('football', 5, 20261205, 2600),
    ('football', 5, 121201, 2450),
    ('football', 3, 20261206, 650),
    ('kairis_star_finder', 3, 20261205, 885),
    ('icosahedron', 3, 72138, 1050),
    ('icosahedron', 3, 20261206, 740),
    ('icosahedron', 4, 72138, 1265),
    ('icosahedron', 4, 20261206, 1110),
    ('icosahedron', 5, 2602, 2290),
    ('icosahedron', 5, 20261205, 1700),
    ('icosahedron', 5, 121201, 1500),
    ('dogic_i', 3, 20261204, 255),
    ('dogic_20', 3, 20261204, 192),
    ('megaminx', 4, 72138, 780),
    ('megaminx', 5, 72138, 930),
    ('war_drum', 2, 20261204, 75),
    ('war_drum', 3, 20261205, 100),
    ('war_drum', 4, 20261201, 420),
    ('war_drum', 5, 20261201, 480),
    ('war_drum', 4, 20261204, 300),
    ('war_drum', 5, 20261207, 340),
    ('pentahedron', 4, 20261207, 131),
    ('pentahedron', 5, 20261204, 195),
    ('fto', 5, 20261201, 450),
    ('professor_pentagonal', 5, 72138, 450),
    ('pentagonal_domino', 2, 20261204, 45),
    ('pentagonal_prism', 3, 20261206, 65),
    ('pentagonal_4', 4, 20261209, 105),
    ('professor_pentagonal', 5, 20261210, 385),
    ('rubik_cheese', 2, 20261208, 35),
    ('cheese_3', 3, 20261204, 48),
    ('masterball', 4, 20261208, 85),
    ('bean_6', 6, 20261207, 140),
    ('bean_10', 10, 20261210, 220),
    ('megaminx_ball', 3, 20261204, 285),
    ('petal_tetrahedron', 3, 20261204, 11),
    ('petal_tetrahedron_nocentre', 3, 20261204, 9),
    ('petal_icosahedron', 3, 20261205, 220),
    ('petal_icosahedron_nocentre', 3, 20261205, 150),
    ('blossom', 3, 20261204, 312),
    ('void_cube', 3, 20261207, 20),
    ('void_minx', 3, 20261204, 120),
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


def test_suncube_paired_exchanges_shorten_independently_entered_jumble():
    from cube.copter_aligned import inverse_word as inverse_physical_word
    from cube.suncube_aligned import scrambled

    source = scrambled(1, 100, jumble=True)
    entered = type(source).from_observation(source.observation_data())
    initial = source.signature()
    assert not getattr(entered, 'history', ())
    assert entered.signature() == initial
    assert any(not entered.frame_aligned(home, frame) for home, frame in enumerate(entered.frames))
    moves = _app_solution(entered)
    assert 0 < len(moves) < 900
    replay = entered.clone().apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves(inverse_physical_word(moves))
    assert replay.signature() == initial


@pytest.mark.parametrize(('module', 'seed', 'option', 'limit'), (
    ('lanlan_comet_aligned', 20261204, 'jumble', 780),
    ('twins_pcubes_aligned', 20261205, 'jumble', 735),
    ('flower_copter_aligned', 20261204, 'shape', 440),
))
def test_long_edge_routes_shorten_independently_entered_states(module, seed, option, limit):
    from importlib import import_module
    from cube.copter_aligned import inverse_word as inverse_physical_word

    source = import_module('cube.' + module).scrambled(seed, 30, **{option: False})
    entered = type(source).from_observation(source.observation_data())
    initial = source.signature()
    assert entered.signature() == initial
    assert not getattr(entered, 'history', ())
    moves = _app_solution(entered)
    assert 0 < len(moves) < limit
    replay = entered.clone().apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves(inverse_physical_word(moves))
    assert replay.signature() == entered.signature() == initial


@pytest.mark.parametrize('recorded', (False, True))
def test_clover_short_route_after_independently_entered_jumble(recorded, monkeypatch):
    from cube.copter_aligned import inverse_word as inverse_physical_word
    from cube.edge_jumbling import scrambled

    source = scrambled('clover', 1, 100)
    entered = source if recorded else type(source).from_observation(source.observation_data())
    initial = source.signature()
    assert bool(getattr(entered, 'history', ())) == recorded
    from solver import edge_jumbling

    def unexpected_recovery(*_args):
        pytest.fail('The observed Clover route should also solve the live state')

    monkeypatch.setattr(edge_jumbling, 'solve_recorded_turns', unexpected_recovery)
    assert entered.signature() == initial
    moves = _app_solution(entered)
    assert 0 < len(moves) <= 33
    replay = entered.clone().apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves(inverse_physical_word(moves))
    assert replay.signature() == initial


@pytest.mark.parametrize(('kind', 'seed', 'limit'), (
    ('cuboid_223', 20261206, 16),
    ('cuboid_332', 20261204, 32),
    ('cuboid_334', 20261207, 62),
    ('cuboid_224', 20261204, 18),
    ('cuboid_234', 20261204, 26),
    ('cuboid_335', 20261206, 39),
    ('cuboid_442', 20261205, 118),
    ('cuboid_446', 20261204, 200),
    ('i_cube', 20261205, 35),
    ('l_cube', 20261206, 40),
    ('t_cube', 20261205, 105),
    ('tri_cube', 20261205, 125),
    ('x_cube', 20261205, 205),
    ('temple_cube', 20261205, 160),
    ('cross_cube', 20261205, 310),
))
def test_cuboid_short_routes_restore_entered_colours_and_shape(kind, seed, limit):
    from cube.cuboid import CuboidCube, FIXED_SHAPE_KINDS
    from cube.cuboid_observation import SixViewDraft

    source = CuboidCube.solved(kind)
    scramble(source, scramble_length(source), seed)
    if kind in FIXED_SHAPE_KINDS:
        entered = CuboidCube(kind, colors=list(source.colors))
    else:
        view = SixViewDraft.from_cube(source)
        match = SixViewDraft(kind, view.state()).match(seconds=15)
        assert match.status == 'ok'
        entered = match.cube
    assert entered.history is None
    initial = tuple(entered.colors), entered.frames
    moves = _app_solution(entered)
    assert 0 < len(moves) < limit
    assert (tuple(entered.colors), entered.frames) == initial
    replay = entered.clone()
    for move in moves:
        assert replay.can_apply(move)
        replay.apply_move(move)
    assert replay.is_solved()
    for move in inverse_word(moves, 4):
        assert replay.can_apply(move)
        replay.apply_move(move)
    assert (tuple(replay.colors), replay.frames) == initial


def test_letter_route_uses_the_state_solver_after_builtin_scramble(monkeypatch):
    from cube.cuboid import CuboidCube
    from solver import cuboid_extended

    cube = CuboidCube.solved('t_cube')
    scramble(cube, scramble_length(cube), 20261205)
    assert cube.history
    calls = []
    solve = cuboid_extended.solve_extended_cuboid

    def checked(source, cancel, progress):
        calls.append(source.puzzle_kind)
        return solve(source, cancel, progress)

    monkeypatch.setattr(cuboid_extended, 'solve_extended_cuboid', checked)
    moves = _app_solution(cube)
    assert calls == ['t_cube']
    for move in moves:
        assert cube.can_apply(move)
        cube.apply_move(move)
    assert cube.is_solved()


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
