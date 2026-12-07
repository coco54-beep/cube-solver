"""Shared typography and copy for the demonstration catalogue and player."""

from kivy.app import App
from kivy.uix.label import Label
from kivy.uix.widget import Widget

from app.i18n import tr
from demo.cases import localized
from ui.widgets.buttons import UIButton
from ui.widgets.layouts import ResponsiveBoxLayout


_STYLES = {
    'step': (17, True, 'text'),
    'description': (14, False, 'text_muted'),
    'case': (15, True, 'text'),
    'formula': (15, False, 'text'),
    'tip': (14, False, 'text_muted'),
    'progress': (14, True, 'text'),
    'action': (13, False, 'text_muted'),
}


def demo_header(title, on_back):
    bar = ResponsiveBoxLayout(height_px=48, gap_px=6)
    back = UIButton(icon_name='back', size_hint_x=.22)
    back.bind(on_release=lambda *_: on_back())
    heading = Label(text=title, font_size='18sp', bold=True, halign='center', valign='middle')
    heading.bind(size=lambda label, size: setattr(label, 'text_size', size))
    bar.add_widget(back)
    bar.add_widget(heading)
    bar.add_widget(Widget(size_hint_x=.22))
    return bar, back, heading


def fit_text(label, pad=1):
    """Wrap at the available width and size the label to the resulting lines."""
    label.size_hint_y = None
    label.height = 0
    label.text_size = (label.width, None)
    label.bind(width=lambda widget, width: setattr(widget, 'text_size', (width, None)))
    label.bind(texture_size=lambda widget, size: setattr(widget, 'height', size[1] + pad if widget.text else 0))
    return label


class LessonLabel(Label):
    def __init__(self, role, text=''):
        size, bold, self._color_role = _STYLES[role]
        super().__init__(text=text, font_size=f'{size}sp', bold=bold, halign='left', valign='top')
        fit_text(self)
        self._theme = App.get_running_app().theme
        self._refresh_color()
        self._theme.bind(on_palette=self._refresh_color)

    def _refresh_color(self, *_):
        self.color = getattr(self._theme, self._color_role)


def step_text(step, index, total):
    return (
        tr('demo.title_step', n=index + 1, title=tr(localized(step['title'])), total=total),
        localized(step['desc']),
    )


def case_text(case):
    return tr(localized(case['name'])), localized(case['text']), localized(case['tip'])
