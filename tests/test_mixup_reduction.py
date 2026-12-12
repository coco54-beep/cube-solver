"""Physical reduction, not scramble-history reversal."""
import json
from pathlib import Path
import random

import pytest

from cube.articulated import MIXUP_MODELS
from cube.mixup import MixupCube,MixupSliceMove
from cube.polyhedral import Move
from solver.mixup import align_centres,project_cube,translate_token
from solver.mixup_reduction import geometry


@pytest.mark.parametrize('kind',MIXUP_MODELS)
def test_fast_engine_matches_real_legality_and_frames(kind):
    rng=random.Random(2201);cube=MixupCube(kind);model=geometry(kind)
    for sample in range(12):
        frames=tuple(cube.frames);features=model.describe(frames)[0];legal=[]
        for axis,layers in model.ranges:
            for amount in (1,2,4,6):
                move=MixupSliceMove(axis,layers[0],amount,layers) if len(layers)>1 else Move(axis,layers[0],amount)
                if (layers[0]==0 or layers[-1]==len(model.cuts[axis])) and amount%2:continue
                fast=model.apply(frames,features,move)
                try:real=cube.proposed(move)
                except ValueError:real=None
                assert (fast is None)==(real is None),(kind,sample,move)
                if real is not None:
                    assert fast[0]==real
                    legal.append(move)
        cube.apply_move(rng.choice(legal))


def test_adjacent_span_is_one_move_and_checkpoint_roundtrips():
    from app.session import encode,decode
    cube=MixupCube('mixup_334');move=MixupSliceMove(1,1,1,(1,2))
    cube.apply_move(move)
    restored=decode(encode(cube))
    assert restored.frames==cube.frames and restored.history==cube.history
    restored.apply_move(move.inverse(8))
    assert restored.is_solved()
    with pytest.raises(ValueError,match='rigid.blocked'):
        cube.proposed(MixupSliceMove(1,0,2,(0,2)))


def test_batched_344_shape_transitions_match_stepwise_legal_search():
    import numpy as np
    from solver.mixup_344_shape import cut, expand, invert, tables

    search = tables()
    cube = search.model.cube
    source = cube.clone().apply_moves(invert(search.exits[0]))
    frames = source.frames
    features = search.model.state_features(frames)
    assert features.bad == 1
    motifs = tuple(search.index)[::17]
    for coarse, limit in ((True, 96), (False, 480)):
        index = search.coarse_index if coarse else search.index
        ids, first, count = np.unique(np.concatenate([index[s] for s in motifs if s in index]),
                                      return_index=True, return_counts=True)
        rank = np.lexsort((first, -search.gains[ids], search.word_sizes[ids], -count,
                           search.motif_sizes[ids] - 2 * count))
        expected = ids[rank[:limit]].tolist()
        if not coarse:
            by_word = {}
            for i in expected:
                by_word.setdefault(search.rules[i], i)
            expected = list(by_word.values())[:180]
        assert search.shortlist(motifs, coarse) == expected

    last = cut(search.exits[0][0])
    direct = list(search.model.children(frames, features, last=last, complete=True))
    # Repair words are emitted first and can also contain a single turn.
    actual = [(tuple(child.tolist()), word[0]) for child, word, *_ in
              search.repair_candidates(frames, last, False) if len(word) == 1]
    assert direct and actual[-len(direct):] == direct

    def stepwise():
        for index, word in enumerate(search.words):
            work = frames, features
            for move in word:
                work = search.model.apply(*work, move)
                if work is None:
                    break
            if work is not None and work[1].bad == 1:
                yield index, work[0]

    costs = np.zeros_like(search.penalties)
    batches = expand(search, np.asarray([frames], dtype=np.uint8), np.asarray([-1]), costs, lambda: None)
    # Use the same scalar action ordering in the production generation.
    emitted = [(int(action), tuple(child.tolist())) for _, actions, states, *_ in batches
               for action, child in zip(actions, states)]
    assert emitted == list(stepwise())


def test_344_layout_ranking_counts_real_panels_in_each_composite_slot():
    import numpy as np
    from solver.mixup_344_layout import _rank_flat
    from solver.mixup_344_shape import tables
    from solver.mixup_group import load_group
    from solver.mixup_reduction import composite_counts

    search = tables()
    group = load_group('mixup_plus_333')
    source = search.model.cube
    reference = composite_counts(source, group)
    cube = source.clone()
    rng = random.Random(344)
    for trial in range(12):
        if trial:
            features = search.model.state_features(cube.frames)
            children = list(search.model.children(cube.frames, features, complete=True, amounts=(2, 4, 6)))
            _, move = rng.choice(children)
            cube.apply_move(move)
        shapes = search.shapes[search.homes, cube.frames]
        try:
            observed = composite_counts(cube, group)
        except ValueError:
            continue
        imbalance, misplaced = _rank_flat(np.asarray([shapes]))
        assert imbalance.tolist() == [sum(a != b for a, b in zip(sorted(observed), sorted(reference)))]
        assert misplaced.tolist() == [sum(a != b for a, b in zip(observed, reference))]


def test_344_regrip_stage_survives_cancellation(monkeypatch):
    from solver import mixup_344_shape as shape
    from solver.mixup import solve_mixup
    from solver.search_resume import stage

    model = shape.tables().model
    repair = shape.tables().exits[0]
    cube = model.cube.clone().apply_moves(shape.invert(repair))
    assert cube.history and cube._history_snapshot == cube.frames
    monkeypatch.setattr(shape, 'restore_adaptive', lambda state, *args, **kwargs: ((), state, False))
    attempts = []

    def regrip(source, cancel):
        attempts.append(source.frames)
        if len(attempts) == 1:
            raise InterruptedError()
        return repair, source.clone().apply_moves(repair), True

    monkeypatch.setattr(shape, 'restore_regripped', regrip)
    with pytest.raises(InterruptedError):
        solve_mixup(cube)
    key = ('mixup-fast-reduction-v2', cube.puzzle_kind, cube.frames)
    assert stage(key)[0] == 'regrip344'
    result = solve_mixup(cube)
    assert result.success and cube.clone().apply_moves(result.moves).is_solved()
    assert attempts == [cube.frames, cube.frames]
    assert stage(key) is None


def test_shortcuts_preserve_full_mixup_pose():
    from solver.mixup_group import shorten_shape_word

    cube = MixupCube('mixup_plus_344')
    model = geometry(cube.puzzle_kind)
    outer = Move(0, 0, 2)
    other = Move(0, len(model.cuts[0]), 2)
    word = (outer, other, outer.inverse(8), other.inverse(8)) * 8 + (other,)
    before = cube.frames
    expected = cube.clone().apply_moves(word)
    shorter = shorten_shape_word(cube, word, seconds=5.)
    assert len(shorter) < len(word)
    assert cube.clone().apply_moves(shorter).frames == expected.frames
    assert cube.frames == before


def test_shortened_mixup_stages_reorient_subsequent_turns():
    from solver.mixup_shortcuts import shorten_stages

    cube = MixupCube('mixup_plus_344')
    regrip = MixupSliceMove(0, 0, 2, (0, 1, 2))
    turns = tuple(move for token in ('R', 'U', 'F') * 6 for move in translate_token(cube, token, 3))
    first = (regrip,) + turns
    second = tuple(move.inverse(8) for move in reversed(turns))
    assert cube.clone().apply_moves(first + second).is_solved()
    prefix, tail = shorten_stages(cube, (first, second), seconds=5.)
    assert prefix and tail and len(prefix + tail) < len(first + second)
    restored_shape = cube.clone().apply_moves(prefix)
    assert not project_cube(restored_shape).is_solved()
    assert restored_shape.apply_moves(tail).is_solved()


def test_parallel_mixup_turns_combine_when_the_wide_cut_is_legal():
    from solver.mixup_shortcuts import pack_parallel_turns

    cube = MixupCube('mixup_333')
    shape = (Move(0, 0, 2), Move(0, 1, 2))
    tail = (Move(0, 2, 4), Move(1, 0, 2))
    packed_shape, packed_tail = pack_parallel_turns(cube, (shape, tail))
    assert packed_shape == (MixupSliceMove(0, 0, 2, (0, 1)),)
    assert packed_tail == tail
    assert cube.clone().apply_moves(packed_shape).frames == cube.clone().apply_moves(shape).frames
    assert cube.clone().apply_moves(packed_shape + packed_tail).frames == cube.clone().apply_moves(shape + tail).frames


def test_mixup_same_physical_state_same_solution_with_history():
    from solver.mixup import solve_mixup

    cube = MixupCube('mixup_333')
    cube.apply_move(Move(0, 1, 1))
    cube.apply_move(Move(0, 0, 2))
    entered = MixupCube(cube.puzzle_kind, cube.frames)
    assert cube.history and not entered.history
    direct = solve_mixup(entered)
    with_history = solve_mixup(cube)
    assert direct.success and with_history.moves == direct.moves
    assert cube.clone().apply_moves(direct.moves).is_solved()


def test_wide_and_whole_tokens_use_simultaneous_layers():
    cube=MixupCube('mixup_344')
    for token in ('r','u',"x'",'y2'):
        moves=translate_token(cube,token,3)
        assert len(moves)==1 and isinstance(moves[0],MixupSliceMove)
        cube.apply_move(moves[0]);cube.apply_move(moves[0].inverse(8))
        assert cube.is_solved()


def test_true_core_identity_can_fix_a_rectangular_centre_grid():
    cube=MixupCube('mixup_334')
    table=json.loads((Path(__file__).resolve().parents[1]/'assets/mixup_center_finish.json').read_text())
    mask,word=next((m,w) for m,w in table['words'].items() if int(m)&6)
    for token in word:cube.apply_moves(translate_token(cube,token,3))
    assert project_cube(cube).is_solved() and not cube.is_solved()
    assert align_centres(cube) and cube.is_solved()


@pytest.mark.parametrize('stage',('shape','layout'))
def test_reduction_cancels_without_mutating_source(stage):
    from solver.mixup_reduction import greedy_geometry,restore_layout
    cube=MixupCube('mixup_plus_334');cube.apply_move(Move(0,1,1));before=cube.frames
    function=greedy_geometry if stage=='shape' else restore_layout
    with pytest.raises(InterruptedError):function(cube,cancel=lambda:True)
    assert cube.frames==before


def test_reduction_limit_keeps_partial_moves_for_layout_repair(monkeypatch):
    from solver import mixup_reduction, mixup_shell_search
    from solver.mixup import solve_mixup

    source = MixupCube('mixup_plus_334')
    tilt = Move(0, 1, 1)
    retained = Move(1, 0, 2)
    source.apply_move(tilt)
    cube = MixupCube(source.puzzle_kind, source.frames)
    before = cube.frames
    source.apply_move(retained)
    with pytest.raises(ValueError):
        project_cube(source)

    def hit_limit(*args, **kwargs):
        raise mixup_reduction.ReductionLimit(source.frames, (retained,))

    def repair_layout(work, cancel):
        assert work.frames == source.frames
        path = (retained.inverse(8), tilt.inverse(8))
        repaired = work.clone()
        repaired.apply_moves(path)
        return path, repaired, 0

    monkeypatch.setattr(mixup_shell_search, 'restore_shell', lambda *args: None)
    monkeypatch.setattr(mixup_reduction, 'greedy_geometry', hit_limit)
    monkeypatch.setattr(mixup_reduction, 'restore_composite_layout', repair_layout)
    result = solve_mixup(cube)
    assert result.success and cube.frames == before
    cube.apply_moves(result.moves)
    assert cube.is_solved()


def test_cancelled_geometry_resumes_from_last_verified_pose(monkeypatch):
    from solver import mixup_reduction, mixup_shell_search
    from solver.mixup import solve_mixup
    from solver.search_resume import stage

    kind = 'mixup_plus_344'
    tilted = MixupCube(kind).apply_moves((Move(0, 1, 1),))
    source = MixupCube(kind, tilted.frames)
    setup = Move(1, 0, 2)
    saved = source.clone().apply_moves((setup,))
    key = ('mixup-fast-reduction-v2', kind, source.frames)
    calls = 0

    def reduce(cube, cancel, seconds, checkpoint):
        nonlocal calls
        calls += 1
        if calls == 1:
            assert cube.frames == source.frames
            checkpoint((setup,), saved.frames)
            raise InterruptedError()
        assert cube.frames == saved.frames
        word = (setup.inverse(8), Move(0, 1, 7))
        return word, cube.clone().apply_moves(word), 1

    monkeypatch.setattr(mixup_shell_search, 'restore_shell', lambda *args: None)
    monkeypatch.setattr(mixup_reduction, 'greedy_geometry', reduce)
    stage(key, remove=True)
    try:
        with pytest.raises(InterruptedError):
            solve_mixup(source)
        phase, elapsed, *prefix = stage(key)
        assert phase == 'geometry' and elapsed >= 0 and prefix == [setup]
        result = solve_mixup(source)
        assert result.success and source.clone().apply_moves(result.moves).is_solved()
        assert not source.history and stage(key) is None
        assert calls == 2
    finally:
        stage(key, remove=True)


def test_retry_after_geometry_budget_moves_to_layout(monkeypatch):
    from solver import mixup_reduction
    from solver.mixup import solve_mixup
    from solver.search_resume import stage

    kind = 'mixup_plus_344'
    tilt = Move(0, 1, 1)
    tilted = MixupCube(kind).apply_moves((tilt,))
    source = MixupCube(kind, tilted.frames)
    key = ('mixup-fast-reduction-v2', kind, source.frames)

    def unexpected_geometry(*args, **kwargs):
        pytest.fail('Geometry search already used its full allocation')

    def repair_layout(cube, cancel):
        path = (tilt.inverse(8),)
        return path, cube.clone().apply_moves(path), 1

    monkeypatch.setattr(mixup_reduction, 'greedy_geometry', unexpected_geometry)
    monkeypatch.setattr(mixup_reduction, 'restore_composite_layout', repair_layout)
    stage(key, ('geometry', 121.))
    try:
        result = solve_mixup(source)
        assert result.success and source.clone().apply_moves(result.moves).is_solved()
        assert stage(key) is None
    finally:
        stage(key, remove=True)


def test_centre_swap_is_not_a_spatially_rotated_3x3_handoff():
    from cube.colors import DEFAULT_COLORS
    from solver.mixup import FACES,valid_center_frame
    facelets={f:[[DEFAULT_COLORS[f]]*3 for _ in range(3)] for f in FACES}
    assert valid_center_frame(facelets)
    facelets['U'][1][1],facelets['D'][1][1]=facelets['D'][1][1],facelets['U'][1][1]
    assert not valid_center_frame(facelets)


@pytest.mark.parametrize('seed',('211021','211022'))
def test_history_free_334_observations_solve_even_when_centres_exchange(seed):
    from cube.articulated_observation import match_observations
    from cube.mixup_entry import MixupEntryDraft
    from solver.mixup import solve_mixup
    path=Path(__file__).resolve().parents[1]/'reports/input-audit/2026-10-21/mixup-manual-inputs'/('mixup_334-'+seed+'.json')
    cube=match_observations(MixupEntryDraft('mixup_334',json.loads(path.read_text())).observations()).cube
    assert not cube.history
    original=cube.frames;result=solve_mixup(cube)
    assert cube.frames==original
    cube.apply_moves(result.moves)
    assert result.success and cube.is_solved()


@pytest.mark.parametrize('kind,seed,directory',(
    ('mixup_plus_334','211022','2026-10-21/mixup-manual-inputs'),
    ('mixup_plus_344','211022','2026-10-21/mixup-manual-inputs'),
    ('mixup_plus_444','211021','2026-10-21/mixup-manual-inputs'),
    ('mixup_plus_444','221023','2026-10-22/fresh-manual-inputs'),
))
def test_plus_manual_regressions_need_no_scramble_path(kind,seed,directory):
    from cube.articulated_observation import match_observations
    from cube.mixup_entry import MixupEntryDraft
    from solver.mixup import solve_mixup
    path=Path(__file__).resolve().parents[1]/'reports/input-audit'/directory/(kind+'-'+seed+'.json')
    cube=match_observations(MixupEntryDraft(kind,json.loads(path.read_text())).observations()).cube
    assert not cube.history
    before=cube.frames;result=solve_mixup(cube)
    assert cube.frames==before
    cube.apply_moves(result.moves)
    assert result.success and cube.is_solved()


def test_deformed_mixup_344_observation_reaches_a_verified_solution():
    from time import monotonic

    from cube.articulated_observation import ObservationDraft, match_observations
    from solver.mixup import solve_mixup

    fixture = (Path(__file__).resolve().parents[1] / 'reports/optimization/2026-12-01'
               / 'mixup-344/mixup_plus_344-20261102-30.json')
    observation = json.loads(fixture.read_text(encoding='utf-8'))
    cube = match_observations(ObservationDraft(observation['kind'], observation['observations']),
                              seconds=20.).cube
    assert not cube.history
    original = cube.frames
    deadline = monotonic() + 90.
    result = solve_mixup(cube, cancel=lambda: monotonic() >= deadline)
    assert result.success and cube.frames == original
    assert cube.clone().apply_moves(result.moves).is_solved()
    assert len(result.moves) <= 780


@pytest.mark.parametrize('kind,fixture,limit', (
    ('mixup_334', 'reports/input-audit/2026-10-22/fresh-manual-inputs/mixup_334-221023.json', 370),
    ('mixup_344', 'reports/input-audit/2026-10-22/fresh-manual-inputs/mixup_344-221023.json', 400),
    ('mixup_444', 'reports/optimization/2026-10-26/deep-isolated/inputs/mixup_444-20261104-30.json', 12),
    ('mixup_plus_444', 'reports/optimization/2026-10-26/deep-isolated/inputs/mixup_plus_444-20261104-100.json', 740),
))
def test_short_pairing_solves_saved_visible_states(kind, fixture, limit):
    from cube.articulated_observation import ObservationDraft, match_observations
    from cube.mixup_entry import MixupEntryDraft
    from services.solve_service import CancelToken, SolveService

    stored = json.loads((Path(__file__).resolve().parents[1] / fixture).read_text(encoding='utf-8'))
    draft = (MixupEntryDraft(kind, stored).observations() if 'blocks' in stored
             else ObservationDraft(kind, stored))
    entered = match_observations(draft, seconds=20.).cube
    assert entered is not None and not entered.history
    original = entered.frames
    outcomes = []
    SolveService()._run(entered, outcomes.append, None, CancelToken())
    result, = outcomes
    assert result.success, result.message
    assert len(result.moves) <= limit
    assert result.moves == [move for stage in result.stages for move in stage.moves]
    replay = entered.clone().apply_moves(result.moves)
    assert replay.is_solved()
    replay.apply_moves(move.inverse(8) for move in reversed(result.moves))
    assert replay.frames == original == entered.frames


@pytest.mark.parametrize('kind', ('mixup_334', 'mixup_344', 'mixup_plus_334', 'mixup_plus_344'))
def test_deformed_eight_turn_observation_replays_without_history(kind, tmp_path, monkeypatch):
    from services.solve_service import CancelToken, SolveService
    from services.solution_cache import clear
    from solver import mixup_reduction
    from tools.audit_random_input_matrix import enter

    def unexpected_greedy_search(*args, **kwargs):
        pytest.fail('The short shell repair should handle this observation')

    cube, _, _ = enter(kind, 20261207, 8, tmp_path)
    assert not cube.history
    clear()
    monkeypatch.setattr(mixup_reduction, 'greedy_geometry', unexpected_greedy_search)
    answers = []
    SolveService()._run(cube.clone(), answers.append, None, CancelToken())
    result, = answers
    assert result.success, result.message
    assert cube.clone().apply_moves(result.moves).is_solved()


def test_short_rectangular_entry_avoids_long_pairing_detour(tmp_path, monkeypatch):
    from solver import mixup_shell_search
    from solver.mixup import solve_mixup
    from tools.audit_random_input_matrix import enter

    cube, _, _ = enter('mixup_334', 20261209, 8, tmp_path)
    original = cube.frames
    assert not cube.history
    # Exercise the bounded search independently of CI machine speed.
    monkeypatch.setattr(mixup_shell_search, 'monotonic', lambda: 0.)
    result = solve_mixup(cube)
    assert result.success and len(result.moves) <= 10
    assert result.moves == [move for stage in result.stages for move in stage.moves]
    replay = cube.clone().apply_moves(result.moves)
    assert replay.is_solved()
    replay.apply_moves(move.inverse(8) for move in reversed(result.moves))
    assert replay.frames == original == cube.frames
