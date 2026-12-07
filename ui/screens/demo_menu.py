"""演示目录页：按阶数列出教学案例（缩略图 + 文字），点击跳转到对应演示。

缩略图用 CubeView 离线渲染案例初始态为 PNG 并缓存，便于快速根据魔方状态
选择对应步骤。
"""

import os
import hashlib

from kivy.uix.boxlayout import BoxLayout
from kivy.clock import Clock
from kivy.uix.popup import Popup
from ui.widgets.buttons import UIButton, PrimaryButton
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen
from kivy.uix.scrollview import ScrollView

from app.i18n import tr
from renderer.mastermorphix_mesh import STYLE_VERSION
from app.constants import COLOR_INFO
from ui.screens.demo_screen import (_changed_homes, _build_case_cube, _steps_for,
                                   _mode_title, _demo_view_for, _set_demo_cube)
from ui.widgets import metrics as m
from ui.widgets.demo_text import LessonLabel, case_text, demo_header, fit_text, step_text
from ui.widgets.layouts import ResponsiveBoxLayout
from ui.widgets.dialogs import theme_popup
from demo.solutions import make_scrambled_demo, verified_solution_lessons, state_signature
from services.solve_service import SolveService

DEMO_REVISION='catalogue-teaching-2026-10-24-v2'


def source_screen(mode):
    if mode == 'cfop':
        return 'HomeScreen'
    kind=mode[0] if isinstance(mode,tuple) else mode
    if isinstance(mode,tuple):
        from ui.screens.irregular_directory_screen import PUZZLE_VARIANTS
        for model, order, screen, _ in PUZZLE_VARIANTS.values():
            if (model, order) == mode:
                return screen
    from demo.coverage import entry_screen as coverage_entry
    if isinstance(mode,tuple):
        covered=coverage_entry(*mode)
        if covered:return covered
    from demo.expanded_support import entry_screen
    expanded=entry_screen(kind)
    if expanded:return expanded
    return {'fisher_skewb':'FisherSkewbScreen','mastermorphix':'MastermorphixScreen','mirror':'MirrorScreen',
            'axis':'ShapeCubeScreen','pandora':'InputScreen',
            'windmill':'ShapeCubeScreen','fisher':'ShapeCubeScreen',
            'square1':'Square1Screen','mirror_tower':'MirrorTowerScreen'}.get(
                kind,'PolyhedralScreen' if isinstance(mode,tuple) else 'InputScreen')


def _thumbs_dir():
    d = os.path.join(_app().user_data_dir, "thumbs")
    os.makedirs(d, exist_ok=True)
    return d


def render_thumb(case, n, size=140):
    """渲染案例初始态为 PNG，缓存后返回路径；失败返回 None。"""
    cube = _build_case_cube(n, case)
    from app.prefs import get
    identity=repr((DEMO_REVISION,n,case['moves'],state_signature(cube),
                   getattr(cube,'palette',None),COLOR_INFO,
                   get('poly_palette_'+n[0],None) if isinstance(n,tuple) else None,
                   STYLE_VERSION))
    key=hashlib.sha256(identity.encode('utf-8')).hexdigest()[:24]
    path=os.path.join(_thumbs_dir(),'demo_'+key+'.png')
    if os.path.exists(path):
        return path
    try:
        v = _demo_view_for(cube, size_hint=(None, None), size=(size, size))
        highlight=None if 'initial' in case or isinstance(n,tuple) or n=='mastermorphix' else _changed_homes(cube)
        _set_demo_cube(v, cube,highlight)
        v.reset_camera()
        if 'camera' in case:
            v.yaw, v.pitch, v.roll = case['camera']
            v.refresh()
        if hasattr(v, '_draw'):
            v._draw()
            if v._fbo is not None:
                v._fbo.draw()
        else:
            v._draw_mesh()
            if getattr(v, '_surface_fbo', None) is not None:
                v._surface_fbo.draw()
        v.export_to_png(path)
        return path
    except Exception:
        from kivy.logger import Logger
        Logger.exception('Demo: thumbnail rendering failed')
        return None


class DemoMenuScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.mode = 3
        self._solution_steps=None
        self._job=None
        self._service=SolveService()
        self._solve_popup=None
        self.build_ui()

    def build_ui(self):
        root = ResponsiveBoxLayout(orientation="vertical", gap_px=4,
                                   padding_px=[8, 6, 8, 8])

        top, self.btn_back, self.lbl_title = demo_header(_mode_title(self.mode), self.go_home)
        root.add_widget(top)

        self.scroll = ScrollView(do_scroll_x=False)
        self.list = ResponsiveBoxLayout(orientation='vertical', size_hint_y=None, gap_px=8,
                                        padding_px=[0, 4, 0, 4])
        self.list.bind(minimum_height=self.list.setter("height"))
        self.scroll.add_widget(self.list)
        root.add_widget(self.scroll)
        self.add_widget(root)

    def set_mode(self, n):
        if self.mode!=n:
            self._solution_steps=None
        self.mode = n
        self.lbl_title.text = _mode_title(n)
        self._rebuild()

    def retranslate(self):
        if not hasattr(self, "lbl_title"):
            return
        self.lbl_title.text = _mode_title(self.mode)
        self._rebuild()

    def _rebuild(self):
        self._menu_generation=object()
        self.list.clear_widgets()
        from candidate_puzzles import BY_KIND
        if self.mode != 'cfop':
            actions=ResponsiveBoxLayout(height_px=52,gap_px=8)
            theme = _app().theme
            for cls, key, callback, color in (
                    (PrimaryButton, 'demo.complete', self.start_complete_demo, theme.primary_text),
                    (UIButton, 'demo.my_input', self.solve_current_input, theme.button_text)):
                button = cls(text=tr(key), font_size='14sp', halign='center', valign='middle')
                button.color = color
                button.bind(width=lambda w, width: setattr(w, 'text_size', (max(0, width-m.h(8)), None)))
                button.bind(on_release=lambda *_, fn=callback: fn())
                actions.add_widget(button)
            self.list.add_widget(actions)
        if isinstance(self.mode, tuple) and self.mode[0] in BY_KIND:
            route_row = ResponsiveBoxLayout(height_px=44)
            route = UIButton(text=tr('demo.route'), font_size='14sp')
            route.bind(on_release=lambda *_: self.open_learning_route())
            route_row.add_widget(route)
            self.list.add_widget(route_row)
        if self._solution_steps:
            self._add_steps(self._solution_steps)
        steps = _steps_for(self.mode)
        self._add_steps(steps)

    def open_learning_route(self):
        from demo.expanded_curriculum import chapters
        if not isinstance(self.mode,tuple):return
        kind=self.mode[0];mode=self.mode;units=chapters(kind)
        self._route_token=token=object();self._route_chapter=0
        content=ResponsiveBoxLayout(orientation='vertical',gap_px=8)
        navigation=ResponsiveBoxLayout(height_px=44,gap_px=6)
        previous=UIButton(icon_name='prev');following=UIButton(icon_name='next')
        counter=Label(halign='center');navigation.add_widget(previous);navigation.add_widget(counter);navigation.add_widget(following)
        content.add_widget(navigation)
        scroll=ScrollView(do_scroll_x=False)
        body=BoxLayout(orientation='vertical',size_hint_y=None,spacing=m.h(10),padding=m.h(10))
        body.bind(minimum_height=body.setter('height'));scroll.add_widget(body);content.add_widget(scroll)
        footer=ResponsiveBoxLayout(height_px=44,gap_px=6);content.add_widget(footer)
        close=UIButton(text=tr('demo.close'),size_hint_y=None,height=m.h(44));content.add_widget(close)
        popup=Popup(title=tr('demo.route'),content=content,size_hint=(.94,.9))
        def current():
            return self._route_token is token and self.mode==mode and (self.manager is None or self.manager.current==self.name)
        def paragraph(value):
            label=Label(text=value,halign='left',valign='middle',font_size='15sp')
            fit_text(label, pad=m.h(8));body.add_widget(label)
            return label
        def launch(chapter,page_token):
            if not current() or self._route_page_token is not page_token:return
            popup.dismiss()
            if chapter==3:self.start_complete_demo();return
            steps=_steps_for(mode)
            si=(next((i for i,s in enumerate(steps) if any(c.get('original') for c in s['cases'])),len(steps)-1)
                if chapter==2 else 0)
            self.open_case(si,min(chapter,len(steps[si]['cases'])-1) if chapter<2 else 0)
        def show(index):
            if not current():return
            self._route_chapter=index;self._route_page_token=page_token=object()
            chapter=units[index];body.clear_widgets();footer.clear_widgets();scroll.scroll_y=1
            counter.text=f'{index+1} / {len(units)}';previous.disabled=index==0;following.disabled=index==len(units)-1
            paragraph(tr('demo.original_credit'));paragraph(chapter.title).bold=True
            paragraph('识别：'+chapter.recognize)
            for j,action in enumerate(chapter.actions,1):paragraph(f'{j}. {action}')
            paragraph('完成条件：'+chapter.done);paragraph('容易出错：'+chapter.pitfall)
            self.chapter_play_button=PrimaryButton(text=tr('demo.chapter_play'))
            self.chapter_play_button.bind(on_release=lambda *_:launch(index,page_token));footer.add_widget(self.chapter_play_button)
        previous.bind(on_release=lambda *_:show(self._route_chapter-1) if self._route_chapter>0 else None)
        following.bind(on_release=lambda *_:show(self._route_chapter+1) if self._route_chapter<len(units)-1 else None)
        self.chapter_previous=previous;self.chapter_next=following
        popup.bind(on_dismiss=lambda *_:setattr(self,'_route_token',None) if self._route_token is token else None)
        show(0);theme_popup(popup,_app().theme);close.bind(on_release=lambda *_:popup.dismiss())
        popup.open();return popup

    def _add_steps(self, steps):
        for si, step in enumerate(steps):
            heading = BoxLayout(orientation='vertical', size_hint_y=None, spacing=m.h(5),
                                padding=[m.h(8), m.h(4), m.h(8), 0])
            heading.bind(minimum_height=heading.setter('height'))
            title, description = step_text(step, si, len(steps))
            heading.add_widget(LessonLabel('step', title))
            heading.add_widget(LessonLabel('description', description))
            self.list.add_widget(heading)
            for ci, case in enumerate(step["cases"]):
                self.list.add_widget(self._row(si, ci, case, steps))

    def _row(self, si, ci, case,steps=None):
        inset, thumb = m.h(8), m.h(104)
        row = BoxLayout(size_hint_y=None, spacing=m.h(12), padding=[inset] * 4)
        row._demo_generation=self._menu_generation
        thumb_png = render_thumb(case, self.mode)
        thumb_options = dict(size_hint=(None, None), size=(thumb, thumb), pos_hint={'center_y': .5})
        if thumb_png:
            img = Image(source=thumb_png, **thumb_options)
        else:
            img = Label(text=tr('demo.no_image'), **thumb_options)
        row.add_widget(img)
        info = BoxLayout(orientation='vertical', size_hint_y=None, spacing=m.h(5),
                         pos_hint={'center_y': .5})
        info.bind(minimum_height=info.setter('height'))
        for role, text in zip(('case', 'formula', 'tip'), case_text(case)):
            info.add_widget(LessonLabel(role, text))

        def sync_height(*_):
            row.height = max(thumb, info.height) + 2 * inset

        info.bind(height=sync_height)
        sync_height()
        row.bind(on_touch_down=self._row_press)
        row.bind(on_touch_up=lambda inst, touch, s=si, c=ci: self._row_touch(
            inst, touch, s, c,steps))
        row.add_widget(info)
        return row

    def _row_press(self, row, touch):
        if not getattr(touch, 'is_mouse_scrolling', False) and row.collide_point(*touch.pos):
            touch.ud[('demo-row', id(self))] = (row, touch.pos)
        return False

    def _row_touch(self, row, touch, si, ci,steps=None):
        if getattr(row,'_demo_generation',None) is not getattr(self,'_menu_generation',None):return False
        if self.manager is not None and self.manager.current!=self.name:return False
        pressed = touch.ud.get(('demo-row', id(self)))
        if (pressed and pressed[0] is row and row.collide_point(*touch.pos)
                and sum((a-b)**2 for a,b in zip(pressed[1],touch.pos)) <= m.h(12)**2):
            touch.ud.pop(('demo-row', id(self)), None)
            self.open_case(si, ci,steps)
            return True
        return False

    def refresh_theme(self):
        """主题切换后按当前主题色重建列表。"""
        self.lbl_title.color = _app().theme.text
        if getattr(self, "list", None):
            self._rebuild()

    def open_case(self, si, ci,steps=None):
        demo = self.manager.get_screen("DemoScreen")
        demo.enter_case(self.mode, si, ci,steps)
        self.manager.current = "DemoScreen"

    def start_complete_demo(self):
        if self._job is not None:
            return
        from candidate_puzzles import BY_KIND
        expanded=isinstance(self.mode,tuple) and self.mode[0] in BY_KIND
        from demo.coverage import supports_mode,complete_lessons
        if supports_mode(self.mode):
            kind,n=('cube',self.mode) if isinstance(self.mode,int) else self.mode
            self._solution_steps=complete_lessons(kind,n)
            self._rebuild();self.open_case(0,0,self._solution_steps)
            return
        job=object()
        self._job=job
        message=Label(text=tr('media.loading_course' if expanded else 'demo.preparing_complete'),halign='center',valign='middle')
        message.bind(size=lambda w,*_:setattr(w,'text_size',w.size))
        content=ResponsiveBoxLayout(orientation='vertical',gap_px=8)
        content.add_widget(message)
        cancel=UIButton(text=tr('poly.cancel'),height=m.h(44),size_hint_y=None)
        content.add_widget(cancel)
        popup=Popup(title=tr('demo.complete'),content=content,size_hint=(.86,.34),auto_dismiss=False)
        theme_popup(popup,_app().theme)
        self._solve_popup=popup
        cancel.bind(on_release=lambda *_:self._cancel_complete())
        popup.open()
        if expanded:
            import threading
            mode=self.mode
            def load_course():
                try:
                    from demo.course import load
                    steps=load(*mode);error=None
                except Exception as exc:steps=None;error=str(exc)
                Clock.schedule_once(lambda _dt:self._finish_complete(job,steps,error),0)
            threading.Thread(target=load_course,daemon=True).start()
            return
        try:
            initial=make_scrambled_demo(self.mode)
        except Exception as exc:
            self._finish_complete(job,None,str(exc))
            return
        def progress(payload):
            def update(_dt):
                if self._job is job:
                    message.text=tr('demo.preparing_complete')
                    if 'done' in payload and payload['done']>=0:
                        message.text+='\n'+tr('poly.stage',done=payload['done'],total=payload['total'])
            Clock.schedule_once(update,0)
        def done(result):
            try:
                steps=verified_solution_lessons(initial,result)
                error=None
            except Exception as exc:
                steps=None
                error=str(exc)
            Clock.schedule_once(lambda _dt:self._finish_complete(job,steps,error),0)
        self._service.start(initial.clone(),done,progress)

    def _finish_complete(self,job,steps,error):
        if self._job is not job:
            return
        self._job=None
        if self._solve_popup:
            self._solve_popup.dismiss()
            self._solve_popup=None
        if error:
            label=Label(text=tr('demo.complete_failed',detail=error),halign='center',valign='middle')
            label.bind(size=lambda w,*_:setattr(w,'text_size',w.size))
            popup=Popup(title=tr('poly.error.solve_title'),content=label,size_hint=(.86,.4))
            theme_popup(popup,_app().theme)
            popup.open()
            return
        self._solution_steps=steps
        self._rebuild()
        self.open_case(0,0,steps)

    def _cancel_complete(self):
        self._job=None
        self._service.cancel()
        if self._solve_popup:
            self._solve_popup.dismiss()
            self._solve_popup=None

    def solve_current_input(self):
        source=self.manager.get_screen(source_screen(self.mode))
        self.manager.current=source.name
        if source.name=='Square1Screen' and source._playback:
            source._return_to_input()
        callback=getattr(source,'start_solve',None) or source.solve
        Clock.schedule_once(lambda _dt:callback(),0)

    def on_pre_leave(self,*args):
        if self._job is not None:
            self._cancel_complete()

    def go_home(self):
        self.manager.current=source_screen(self.mode)


def _app():
    from kivy.app import App
    return App.get_running_app()
