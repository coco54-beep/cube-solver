import random

import pytest

from cube.ghost import GhostCube, inverse_move
from cube.mirror import MirrorCube, shape_signature
from cube.polyhedral_scramble import scramble, scramble_length
from cube.scramble import random_scramble
from services.solve_service import CancelToken, SolveService


@pytest.mark.parametrize('n', (5, 7, 9))
def test_mirror_middle_slice_carries_movable_centres_and_keeps_fixed_centres(n):
    from cube.cube_n import CubeN

    shell, plain = MirrorCube.solved(n=n), CubeN.solved(n)
    before = shell.clone()
    shell.apply_move('M')
    plain.apply_move('M')
    assert {p:part.stickers for p,part in shell.cubies.items()} == {
        p:part.stickers for p,part in plain.cubies.items()
    }
    assert all(part.home == p for p,part in shell.cubies.items() if sum(v != 0 for v in p) == 1)
    assert any(part.home != p for p,part in shell.cubies.items() if len(part.stickers) == 1)
    shell.apply_move("M'")
    assert shell.cubies == before.cubies


def _app_moves(cube, limit):
    replies = []
    SolveService()._run(cube, replies.append, None, CancelToken())
    reply, = replies
    assert reply.success, reply.message
    assert 0 < reply.move_count <= limit
    return reply.moves


@pytest.mark.parametrize('factory,n,limit', ((MirrorCube,4,110), (MirrorCube,7,660), (GhostCube,4,190)))
def test_short_shell_reduction_replays_the_entered_geometry(factory, n, limit):
    source = factory.solved(n=n)
    if isinstance(source, GhostCube):
        source.apply_moves(source.alignment_moves())
    source.apply_moves(random_scramble(n, random.Random(20261204), source.puzzle_kind))
    if isinstance(source, GhostCube):
        source.apply_moves(source.alignment_moves(restore=True))
        entered = factory({p:c.clone() for p,c in source.cubies.items()}, n=n, phases=source.phases)
    else:
        entered = factory({p:c.clone() for p,c in source.cubies.items()}, n=n)
    recorded = entered.clone()
    moves = _app_moves(entered, limit)
    assert entered.cubies == recorded.cubies
    replay = entered.clone()
    replay.apply_moves(moves)
    assert replay.is_solved()
    replay.apply_moves([inverse_move(move) for move in reversed(moves)])
    if isinstance(entered, GhostCube):
        assert (replay.cubies, replay.phases) == (recorded.cubies, recorded.phases)
    else:
        assert shape_signature(replay) == shape_signature(recorded)


def test_short_mirror_pyraminx_finishes_visible_centre_directions():
    from cube.mirror_pyraminx import MirrorPyraminxCube

    source = MirrorPyraminxCube.solved(4)
    scramble(source, scramble_length(source), 20261204)
    entered = MirrorPyraminxCube.solved(4)
    entered.colors = list(source.colors)
    moves = _app_moves(entered, 105)
    replay = entered.clone()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in reversed(moves):
        replay.apply_move(move.inverse(3))
    assert entered.colors == replay.colors == source.colors


def test_ghost_pyramid_short_word_restores_centre_directions_and_closes_shell():
    from cube.ghost_pyramid import GhostPyramidCube

    source = GhostPyramidCube.solved()
    source.apply_move(source.alignment_move())
    scramble(source, scramble_length(source), 20261206)
    entered = GhostPyramidCube.solved()
    entered.colors = list(source.colors)
    moves = _app_moves(entered, 18)
    replay = entered.clone()
    for move in moves:
        replay.apply_move(move)
    assert replay.is_solved()
    for move in reversed(moves):
        replay.apply_move(move.inverse(3))
    assert entered.colors == replay.colors == source.colors
