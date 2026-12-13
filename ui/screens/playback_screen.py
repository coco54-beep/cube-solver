"""回放页：3D 演示还原步骤，支持上一步/下一步/自动播放/暂停/速度。"""

from kivy.clock import Clock
from kivy.graphics import Color, RoundedRectangle
from kivy.properties import NumericProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.widget import Widget
from ui.widgets.buttons import UIButton, PrimaryButton, ArrowButton, PlayPauseButton
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen
from kivy.uix.slider import Slider

from app.i18n import tr
from cube.coordinates import coord_values
from cube.cube_n import CubeN
from renderer.mastermorphix_view import cube_view_for, cube_view_class_for
from renderer.turn import decompose_move
from renderer.camera_follow import follow_turn, layer_target, cancel_follow, reset_camera_view
from ui.widgets import metrics as m
from ui.widgets.layouts import ResponsiveBoxLayout, AdaptiveSceneLayout
from ui.widgets.camera_follow import follow_panel


class _ProgressTrack(Widget):
    value = NumericProperty(0)
    maximum = NumericProperty(1)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas:
            self._track_color = Color(1, 1, 1, 0.1)
            self._track = RoundedRectangle(pos=self.pos, size=self.size)
            self._fill_color = Color(0.3, 0.8, 0.9, 1)
            self._fill = RoundedRectangle(pos=self.pos, size=(0, self.height))
        self.bind(pos=self._redraw, size=self._redraw, value=self._redraw,
                  maximum=self._redraw)
        app = _app()
        if app is not None:
            self._theme = app.theme
            self._theme_callback = self._apply_theme
            self._theme.bind(on_palette=self._theme_callback)
            self.bind(parent=self._on_parent)
            self._apply_theme()

    def _apply_theme(self, *args):
        self._track_color.rgba = self._theme.card_border
        self._fill_color.rgba = self._theme.primary
        self._redraw()

    def _on_parent(self, instance, parent):
        if parent is None and hasattr(self, "_theme_callback"):
            self._theme.unbind(on_palette=self._theme_callback)

    def _redraw(self, *args):
        radius = max(1, self.height / 2)
        self._track.pos = self.pos
        self._track.size = self.size
        self._track.radius = [radius] * 4
        fraction = max(0.0, min(1.0, self.value / max(1.0, self.maximum)))
        self._fill.pos = self.pos
        self._fill.size = (self.width * fraction, self.height)
        self._fill.radius = [radius] * 4


class PlaybackScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._work = None       # 当前已回放到的立方体副本
        self._moves = []        # 动作列表（含宽层记号）
        self._seek_states = {}
        self._idx = -1          # 已执行的步数
        self._playing = False
        self._speed = 1.0
        self._busy = False
        self._queue = []        # 待播放的 MoveStep 队列
        self._move_done = None
        self._hold = 0.5        # 每转完一步后的停留时间（秒）
        self._hold_ev = None    # 停留计时器

    def build_ui(self):
        simple = bool(getattr(_app(), "simple_input", False))
        self._simple = simple
        self._puzzle_kind = getattr(_app().cube, "puzzle_kind", "cube")
        root = AdaptiveSceneLayout(gap_px=6, padding_px=[28, 8, 28, 8])
        panel = ResponsiveBoxLayout(orientation="vertical", gap_px=8, size_hint_y=None)
        self.view = cube_view_for(_app().cube, size_hint_y=0.52)
        self.view.lock_rotation = simple  # 简洁模式：视角固定

        info = ResponsiveBoxLayout(orientation="vertical", height_px=72, gap_px=4)
        self.lbl_stage = Label(text="", font_size="15sp", halign="center")
        self.lbl_move = Label(text="", font_size="18sp", halign="center")
        for label in (self.lbl_stage, self.lbl_move):
            label.bind(size=lambda widget, *_: setattr(widget, "text_size", widget.size))
        info.add_widget(self.lbl_stage)
        info.add_widget(self.lbl_move)
        panel.add_widget(info)
        self.progress_track = _ProgressTrack(size_hint_y=None, height=m.h(6))
        panel.add_widget(self.progress_track)
        panel.bind(height=lambda *_: setattr(self.progress_track, "height", m.h(6)))

        # 播放控制（两行：播放步进 + 视角/返回）
        control = ResponsiveBoxLayout(orientation="vertical", height_px=110,
                                      gap_px=6)
        play_row = ResponsiveBoxLayout(gap_px=8)
        self.btn_start = UIButton(text="", icon_name="first")
        self.btn_start.bind(on_release=lambda *a: self.to_start())
        self.btn_prev = ArrowButton(direction="left", font_size="17sp")
        self.btn_prev.bind(on_release=lambda *a: self.prev())
        self.btn_play = PlayPauseButton(font_size="17sp")
        self.btn_play.bind(on_release=lambda *a: self.toggle_play())
        self.btn_next = ArrowButton(direction="right", font_size="17sp")
        self.btn_next.bind(on_release=lambda *a: self.next())
        self.btn_end = UIButton(text="", icon_name="last")
        self.btn_end.bind(on_release=lambda *a: self.to_end())
        row_widgets = [self.btn_prev, self.btn_play, self.btn_next]
        if not simple:
            row_widgets = [self.btn_start] + row_widgets + [self.btn_end]
        for b in row_widgets:
            play_row.add_widget(b)
        control.add_widget(play_row)
        util_row = ResponsiveBoxLayout(gap_px=8)
        self.btn_view = UIButton(text="", icon_name="reset")
        self.btn_view.bind(on_release=lambda *a: self.reset_view())
        self.btn_back = UIButton(text="", icon_name="back")
        self.btn_back.bind(on_release=lambda *a: self.go_back())
        if simple:
            util_row.add_widget(self.btn_back)
        else:
            util_row.add_widget(self.btn_view)
            util_row.add_widget(self.btn_back)
        control.add_widget(util_row)
        panel.add_widget(control)

        speed_row = ResponsiveBoxLayout(height_px=44, gap_px=6)
        self.lbl_speed = Label(text=tr("playback.speed"), font_size="15sp", size_hint_x=0.24)
        speed_row.add_widget(self.lbl_speed)
        self.slider = Slider(min=0.25, max=2.0, value=1.0, step=0.25, size_hint_x=0.76)
        self.slider.bind(value=self._on_speed)
        speed_row.add_widget(self.slider)
        hold_row = ResponsiveBoxLayout(height_px=44, gap_px=6)
        self.lbl_hold = Label(text=tr("playback.hold"), font_size="15sp", size_hint_x=0.24)
        hold_row.add_widget(self.lbl_hold)
        self.hold_slider = Slider(min=0.0, max=6.0, value=self._hold, step=0.1,
                                  size_hint_x=0.76)
        self.hold_slider.bind(value=self._on_hold)
        hold_row.add_widget(self.hold_slider)
        panel.add_widget(speed_row)
        panel.add_widget(hold_row)
        panel, self.follow_control = follow_panel(panel,self.view)
        root.set_content(self.view, panel)

        self.add_widget(root)

    def retranslate(self):
        if not hasattr(self, "view"):
            return
        self.lbl_speed.text = tr("playback.speed")
        self.lbl_hold.text = tr("playback.hold")
        self.follow_control.retranslate()
        self._update_buttons()

    def on_enter(self):
        if not hasattr(self, "view"):
            self.build_ui()
        elif (getattr(self, "_simple", None) != bool(getattr(_app(), "simple_input", False))
              or self._puzzle_kind != getattr(_app().cube, "puzzle_kind", "cube")
              or type(self.view) is not cube_view_class_for(_app().cube)):
            self._stop_all()
            self.clear_widgets()
            self.build_ui()
        app = _app()
        result = app.solve_result
        self._stop_all()
        self._work = app.cube.clone()
        self.view.set_cube(self._work)
        if self._puzzle_kind == "mastermorphix":
            reset_camera_view(self.view)
        self._moves = list(result.moves) if result else []
        self._seek_states.clear()
        self._idx = -1
        self._queue = []
        self._busy = False
        self.lbl_move.text = tr("playback.total", k=len(self._moves))
        self.lbl_stage.text = tr("playback.failed") if result and not result.success else ""
        self._update_buttons()

    def _stop_all(self):
        self._playing = False
        self._busy = False
        self._queue = []
        self._move_done = None
        self._cancel_hold()
        cancel_follow(self.view)
        # 取消 CubeView 正在进行的动画（若在播放中点跳结尾/上一步）
        if hasattr(self.view, "_cancel_animation"):
            self.view._cancel_animation()
        self.view._anim = None
        self.view._draw_mesh()
        self._update_buttons()

    # ---- 播放 ----
    def toggle_play(self):
        if self._playing:
            self._playing = False
            self._cancel_hold()
        else:
            self._playing = True
            self._advance()
        self._update_buttons()

    def _on_speed(self, instance, value):
        self._speed = value

    def _on_hold(self, instance, value):
        self._hold = max(0.0, value)

    def next(self):
        self._playing = False
        self._cancel_hold()
        self._update_buttons()
        self._advance()

    def prev(self):
        self._playing = False
        self._cancel_hold()
        if self._busy:
            self._replay_to(self._idx-1)
            return
        if self._idx<0:
            return
        def done():
            self._idx-=1
        self._play_move(self._moves[self._idx],reverse=True,on_done=done)

    def to_end(self):
        self._confirm(tr("playback.confirm.end"), self._do_to_end)

    def _do_to_end(self):
        self._playing = False
        self._replay_to(len(self._moves) - 1)

    def to_start(self):
        """回到初始状态（跳结尾的对称操作）。"""
        self._confirm(tr("playback.confirm.start"), self._do_to_start)

    def _do_to_start(self):
        self._playing = False
        self._replay_to(-1)

    def _advance(self):
        if self._busy:
            return
        if self._idx + 1 >= len(self._moves):
            self._playing = False
            self._update_buttons()
            return
        self._idx += 1
        mv = self._moves[self._idx]
        self._play_move(mv)

    def _play_move(self, move_str, reverse=False, on_done=None):
        steps = decompose_move(move_str, _app().n)
        if reverse:
            steps=list(reversed(steps))
            for step in steps:
                step.angle=-step.angle
                step.count=(-step.count)%4
        self._queue = steps
        self._move_done=on_done
        self._busy = True
        self._step_queue()

    def _step_queue(self):
        if self._queue:
            step = self._queue.pop(0)
            self._animate_step(step)
        else:
            callback,self._move_done=self._move_done,None
            if callback is not None:
                callback()
            self._busy = False
            self._update_buttons()
            if self._playing:
                self._schedule_next()

    def _schedule_next(self):
        """一步转完后暂停 self._hold 秒，再走下一步。"""
        self._cancel_hold()
        delay = max(0.0, self._hold)
        if delay <= 0:
            self._advance()
        else:
            self._hold_ev = Clock.schedule_once(self._do_advance, delay)

    def _do_advance(self, *args):
        self._hold_ev = None
        if self._playing:
            self._advance()

    def _cancel_hold(self):
        if self._hold_ev is not None:
            self._hold_ev.cancel()
            self._hold_ev = None

    def _animate_step(self, step):
        # 用 CubeView.start_turn 驱动动画（内部用 Clock.schedule_interval 逐帧推进）。
        # wide 层转动传 layer_positions=step.layers，让动画覆盖所有层。
        # duration 按角度成比例（90° 为基准），让 90/180/270 度转速恒定，
        # 避免大角度动作在固定时长内转得过快。
        dur = 0.35 * abs(step.angle) / 90.0 / self._speed
        def begin():
            self.view.start_turn(
                step.axis,
                step.layers[0],
                step.angle,
                dur,
                on_done=lambda: self._after_turn(step),
                layer_positions=step.layers,
                include_fixed_centers=step.move_str[:1] in ('x','y','z') or step.move_str.startswith(('@G','@F')),
            )
        follow_turn(self.view,layer_target(step.axis,step.layers),begin)

    def _after_turn(self, step):
        # 动画结束：应用 step 表示的一次转动（可能 90/180/270 度）到逻辑状态。
        if step.move_str.startswith('@'):
            from cube.ghost import custom_move, phase_token, band_token
            kind, index, _ = custom_move(step.move_str)
            token = (phase_token(index, step.angle) if kind == 'phase' else
                     band_token(index[0],index[1],step.angle) if kind == 'band' else step.move_str)
            self._work.apply_move(token)
        else:
            mv = _single_turn_string(step)
            for _ in range(step.count):
                self._work.apply_move(mv)
        self.view.set_cube(self._work)
        self._step_queue()

    def _replay_to(self, idx):
        # 重建到第 idx 步
        self._stop_all()
        target = min(max(idx, -1), len(self._moves) - 1)
        # Keep at most four independent snapshots, even on very long solves.
        stride = max(64, (len(self._moves) + 3) // 4)
        start = max((k for k in self._seek_states if k <= target), default=-1)
        work = (self._seek_states[start] if start >= 0 else _app().cube).clone()
        for i in range(start + 1, target + 1):
            work.apply_moves([self._moves[i]])
            if (i + 1) % stride == 0 or (i == len(self._moves) - 1 and len(self._moves) >= 64):
                self._seek_states[i] = work.clone()
        self._work = work
        self._idx = target
        self.view.set_cube(self._work)
        self._update_buttons()

    def _update_buttons(self):
        self.lbl_move.text = tr("playback.step", i=max(0, self._idx + 1),
                                t=len(self._moves))
        move = self._moves[self._idx] if 0 <= self._idx < len(self._moves) else tr("playback.ready")
        if move.startswith('@'):
            from cube.ghost import custom_move
            kind, index, angle = custom_move(move)
            if kind == 'band' and (type(self._work) is CubeN or getattr(self._work, 'supports_inner_bands', False)):
                axis, coordinates = index
                values = coord_values(self._work.n)[::-1]
                layers = sorted(values.index(value) + 1 for value in coordinates)
                selection = ','.join(str(layer) for layer in layers)
                suffix = '2' if abs(angle) == 180 else "'" if angle > 0 else ''
                move = f"{'RUF'[axis]}[{selection}]{suffix}"
            else:
                move = (tr('ghost.layer_angle', layer=index+1, angle=f'{angle:g}') if kind == 'phase'
                        else tr('ghost.body') if kind == 'band' else tr('ghost.floppy_turn', face=index+1))
        result = getattr(_app(), "solve_result", None)
        failed = result is not None and not result.success
        self.lbl_stage.text = result.message if failed else tr("playback.current", move=move)
        self.progress_track.maximum = max(1, len(self._moves))
        self.progress_track.value = max(0, self._idx + 1)
        self.btn_start.disabled = self._idx < 0
        self.btn_prev.disabled = self._idx < 0
        self.btn_next.disabled = self._idx + 1 >= len(self._moves)
        self.btn_play.set_playing(self._playing)
        self.btn_play.disabled = failed or not self._moves

    def reset_view(self):
        """把 3D 视角还原到默认。"""
        if getattr(self.view,'_camera_follow_active',False):
            return
        reset_camera_view(self.view)

    def on_leave(self,*args):
        self._stop_all()
        self._seek_states.clear()

    def go_home(self):
        self._stop_all()
        self.manager.current = "HomeScreen"

    def go_back(self):
        """返回录入页：自动恢复上次布局（如布局未变，开始求解时会复用上次方案）。"""
        self._confirm(tr("playback.confirm.back"), self._do_go_back)

    def _do_go_back(self):
        self._stop_all()
        from cube.bandaged_cube import KINDS
        if getattr(_app(),'puzzle_kind',None) in KINDS and self.manager.has_screen('BandagedSixViewScreen'):
            self.manager.current='BandagedSixViewScreen'
            return
        self.manager.current = {'mastermorphix': 'MastermorphixScreen', 'mirror': 'MirrorScreen','blanker':'BlankerScreen',
                                'axis':'ShapeCubeScreen','pandora':'InputScreen','windmill':'ShapeCubeScreen',
                                'fisher':'ShapeCubeScreen',
                                'trajber':'ShapeCubeScreen','trajber_4':'ShapeCubeScreen',
                                'dodecahedron_2':'ShapeCubeScreen','dodecahedron_3':'ShapeCubeScreen',
                                'rhombic_3':'ShapeCubeScreen','rhombic_4':'ShapeCubeScreen',
                                'rhombic_mask_4':'ShapeCubeScreen',
                                'caneball_4':'ShapeCubeScreen',
                                'mirror_fisher':'MirrorFisherScreen',
                                'mirror_fisher_unequal':'MirrorUnequalFisherScreen',
                                'mirror_fisher_offset':'MirrorOffsetFisherScreen',
                                'mirror_windmill_offset':'MirrorOffsetWindmillScreen',
                                'mirror_windmill_unequal':'MirrorUnequalWindmillScreen',
                                'mirror_windmill':'MirrorWindmillScreen',
                                'mirror_axis':'MirrorAxisScreen',
                                'ghost':'GhostScreen',
                                'football':'ShapeCubeScreen'}.get(
            getattr(_app(), 'puzzle_kind', 'cube'), 'InputScreen')

    def _confirm(self, msg, on_ok):
        """二次确认期间暂停播放，取消后保持暂停。"""
        self._playing=False
        self._cancel_hold()
        self._update_buttons()
        from kivy.uix.popup import Popup
        content = BoxLayout(orientation="vertical", spacing=12, padding=16)
        label = Label(text=msg, halign="center", font_size="18sp", size_hint_y=1)
        btns = BoxLayout(orientation="horizontal", spacing=8,
                         size_hint_y=None, height=m.h(52))
        cancel = UIButton(text="", icon_name="cancel")
        cancel.bind(on_release=lambda *a: popup.dismiss())
        ok = PrimaryButton(text="", icon_name="done")
        ok.bind(on_release=lambda *a: (on_ok(), popup.dismiss()))
        btns.add_widget(cancel)
        btns.add_widget(ok)
        content.add_widget(label)
        content.add_widget(btns)
        from ui.widgets.dialogs import theme_popup
        popup = Popup(title=tr("confirm.title"), content=content,
                      size_hint=(0.86, 0.42))
        theme_popup(popup, _app().theme)
        popup.open()


def _app():
    from kivy.app import App
    return App.get_running_app()


def _single_turn_string(step):
    """返回表示 step 一次 90° 的动作字符串（base + 可选宽层小写）。"""
    token = step.move_str
    if token and token[0] in ('x','y','z'):
        return token[0]
    if token and token[0] in ("M", "E", "S"):
        return token[0]
    base = step.base
    n_layers = len(step.layers)
    if n_layers > 2:
        return f"{n_layers}{base}"
    if n_layers == 2:
        return base.lower()
    return base

