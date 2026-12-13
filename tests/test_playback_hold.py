"""测试回放页每步之间的停留（hold）逻辑。"""

import types

import pytest

pytest.importorskip("kivy")

from kivy.clock import Clock

import ui.screens.playback_screen as ps
from ui.screens.playback_screen import PlaybackScreen

@pytest.fixture(autouse=True)
def playback_app(monkeypatch):
    from cube.cube4 import Cube4
    from app.theme import Theme
    app = types.SimpleNamespace(n=4, cube=Cube4.solved(), theme=Theme())
    monkeypatch.setattr(ps, '_app', lambda: app)


class _FakeView:
    def __init__(self):
        self._anim = None

    def set_cube(self, c):
        pass

    def _draw_mesh(self):
        pass

    def _cancel_animation(self):
        pass


class _FakeCube:
    def clone(self):
        return _FakeCube()

    def apply_move(self, mv):
        pass

    def apply_moves(self, mvs):
        pass


def test_long_seek_reuses_isolated_snapshots(monkeypatch):
    calls = []
    class Counter:
        count = 0
        def clone(self):
            copy = Counter()
            copy.count = self.count
            return copy
        def apply_moves(self, moves):
            calls.extend(moves)
            self.count += len(moves)
    monkeypatch.setattr(ps, '_app', lambda: types.SimpleNamespace(cube=Counter()))
    screen = PlaybackScreen()
    screen.view = _FakeView()
    screen._update_buttons = lambda: None
    screen._moves = ['R'] * 501
    screen._replay_to(500)
    assert screen._work.count == 501 and len(screen._seek_states) <= 4
    screen._work.count = 0
    screen._replay_to(500)
    assert screen._work.count == 501 and len(calls) == 501
    screen._replay_to(400)
    assert screen._work.count == 401 and len(calls) == 524
    screen.on_leave()
    assert not screen._seek_states


def test_hold_delays_next_step():
    sc = PlaybackScreen()
    sc.build_ui()
    sc.view = _FakeView()
    sc._work = _FakeCube()
    sc._moves = ["R", "U"]
    sc._idx = -1
    sc._playing = False
    sc._busy = False
    sc._queue = []
    sc._hold = 0.5
    sc._hold_ev = None

    calls = []
    real_advance = sc._advance

    def tracked_advance():
        calls.append(sc._idx)
        real_advance()

    sc._advance = tracked_advance

    def sync_animate(step):
        sc._after_turn(step)

    sc._animate_step = sync_animate

    # 点击播放：立即走第一步
    sc.toggle_play()
    assert sc._idx == 0
    assert len(calls) == 1
    # 一步完成后应安排停留计时器，而非立即走下一步
    assert sc._hold_ev is not None
    # 模拟停留计时器到期
    sc._do_advance()
    assert len(calls) == 2
    assert sc._idx == 1
    sc._do_advance()
    assert sc._playing is False


def test_hold_zero_advances_immediately():
    sc = PlaybackScreen()
    sc.build_ui()
    sc.view = _FakeView()
    sc._work = _FakeCube()
    sc._moves = ["R", "U"]
    sc._idx = -1
    sc._playing = True
    sc._busy = False
    sc._queue = []
    sc._hold = 0.0
    sc._hold_ev = None

    advanced = []
    sc._advance = lambda: advanced.append(True)

    sc._schedule_next()
    assert advanced == [True]
    assert sc._hold_ev is None


@pytest.mark.parametrize('kind', ('cube', 'mastermorphix', 'rhombic_4', 'rhombic_mask_4',
                                  'mirror', 'ghost', 'trajber', 'caneball_4'))
def test_high_order_inner_turn_plays_and_reverses_as_one_step(monkeypatch, kind):
    from cube.cube_n import CubeN
    from cube.ghost import GhostCube, band_token
    from cube.coordinates import coord_values
    from cube.mastermorphix import MastermorphixCube
    from cube.mirror import MirrorCube
    from cube.solid_shape_mods import FACTORIES

    app = ps._app()
    if kind == 'cube':
        app.n, app.cube = 14, CubeN.solved(14)
        coordinates = tuple(coord_values(app.n)[::-1][2:4])
        label = 'R[3,4]'
    else:
        factories = {**FACTORIES, 'mastermorphix': MastermorphixCube,
                     'mirror': MirrorCube, 'ghost': GhostCube}
        app.n = 5 if kind == 'mastermorphix' else 4
        app.cube = factories[kind].solved(n=app.n)
        if kind == 'ghost':
            app.cube.apply_moves(app.cube.alignment_moves())
        coordinates = (coord_values(app.n)[-2],)
        label = 'R[2]'
    screen = PlaybackScreen()
    screen.build_ui()
    screen.view = _FakeView()
    screen._work = app.cube.clone()
    token = band_token(0, coordinates, -90)
    screen._moves = [token]
    steps = []

    def finish_animation(step):
        steps.append((step.layers, step.angle))
        screen._after_turn(step)

    monkeypatch.setattr(screen, '_animate_step', finish_animation)
    screen._idx = -1
    screen._advance()
    assert steps == [(coordinates, -90)]
    assert label in screen.lbl_stage.text
    moved = screen._work.clone()

    screen._play_move(token, reverse=True)
    assert steps == [(coordinates, -90), (coordinates, 90)]
    assert screen._work.cubies == app.cube.cubies
    screen._replay_to(0)
    assert screen._work.cubies == moved.cubies
