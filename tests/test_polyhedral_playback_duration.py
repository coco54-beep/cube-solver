import pytest

pytest.importorskip('kivy')
from cube.ghost_pyramid import PyramidAlignment
from cube.polyhedral import Move, turn_degrees
from ui.screens.polyhedral_screen import _playback_duration


@pytest.mark.parametrize(('order', 'amount', 'degrees'), [
    (5, 4, -72), (5, 3, -144), (3, 2, -120), (6, 3, 180),
    (8, 7, -45), (8, 2, 90), (360, 44.4775, 44.4775),
])
def test_playback_uses_the_model_turn_units(order, amount, degrees):
    move = Move(0, 0, amount)
    assert turn_degrees(move, order) == pytest.approx(degrees)
    duration = _playback_duration(move, order, 1)
    assert duration == pytest.approx(.35 * abs(degrees) / 90)
    assert _playback_duration(move.inverse(order), order, 1) == pytest.approx(duration)
    assert _playback_duration(move, order, 2) == pytest.approx(duration / 2)


def test_playback_uses_explicit_alignment_angle():
    assert _playback_duration(PyramidAlignment(-60), 3, 1) == pytest.approx(.35 * 60 / 90)


def test_demo_turn_duration_scales_with_angle_and_speed():
    from demo.media import DEMO_TURN_BASE, DEMO_TURN_MIN, turn_duration
    assert turn_duration(180) == pytest.approx(DEMO_TURN_BASE * 2)
    assert turn_duration(90) == pytest.approx(DEMO_TURN_BASE)
    assert turn_duration(18) == pytest.approx(DEMO_TURN_MIN)
    assert turn_duration(90, 2) == pytest.approx(turn_duration(90) / 2)
