"""多语言（i18n）支持：简体中文 / English / 日本語。

设计：
    * 一个全局 Translator（EventDispatcher）持有当前语言，提供 tr(key, **kw)。
    * CATALOG 按语言存放界面文案；缺键时按 en -> zh -> key 回退。
    * 语言持久化到共享偏好文件（app.prefs），首次启动跟随系统语言。

用法：
    from app.i18n import tr
    label.text = tr("home.help")
    label.text = tr("home.version", version="1.2.7")
"""

import os

from kivy.event import EventDispatcher
from kivy.properties import StringProperty

LANG_ZH = "zh"
LANG_EN = "en"
LANG_JA = "ja"
LANGUAGES = (LANG_ZH, LANG_EN, LANG_JA)

# 语言的自称（语言按钮显示用，保持各自母语写法）
LANGUAGE_NAMES = {
    LANG_ZH: "简体中文",
    LANG_EN: "English",
    LANG_JA: "日本語",
}

_PREFS_KEY = "language"


# ===== 界面文案 =====
CATALOG = {
    LANG_ZH: {
        "app.name": "3D 魔方智能还原",
        "face.U": "上", "face.D": "下", "face.F": "前",
        "face.B": "后", "face.R": "右", "face.L": "左",

        "stage.centers": "还原中心块",
        "stage.edge_pairing": "配对棱块",
        "stage.orient": "修正中棱朝向",
        "stage.parity": "处理特殊情况",
        "stage.reduced_3x3": "按三阶还原",
        "stage.done": "完成",

        "home.subtitle": "2 阶 / 3 阶 / 4 阶 / 5 阶魔方 · 智能还原",
        "home.card.2.title": "2 阶魔方",
        "home.card.2.desc": "还原口袋魔方（Pocket Cube）",
        "home.card.3.title": "3 阶魔方",
        "home.card.3.desc": "还原经典鲁比克魔方",
        "home.card.4.title": "4 阶魔方",
        "home.card.4.desc": "还原复仇魔方（Rubik's Revenge）",
        "home.card.5.title": "5 阶魔方",
        "home.card.5.desc": "还原教授魔方（Professor's Cube）",
        "home.help": "使用说明",
        "formula.home": "公式库",
        "formula.title": "三阶 CFOP 情景公式",
        "formula.hint": "按 Cross、F2L、OLL、PLL 分类。点开案例后，对照图示判断情况，再逐步播放公式。",
        "home.version": "版本 {version}",
        "home.settings": "设置",

        "theme.auto": "自动",
        "theme.light": "浅色",
        "theme.dark": "深色",

        "settings.title": "设置",
        "settings.theme": "主题",
        "settings.language": "语言",
        "settings.input_mode": "输入方式",
        "settings.about": "关于",
        "settings.about_tagline": "真实算法求解 2×2 到 17×17，并覆盖转棱、镜面、斜转、SQ、花瓣与扩展异形魔方。",
        "settings.about_feature": "可搜索图片目录 · 2–17 阶标准魔方 · 扩展异形 · 3D 动画回放 · 中/英/日",

        "inputmode.advanced": "高级输入",
        "inputmode.simple": "简洁输入",

        "help.title": "使用说明",
        "help.close": "关闭",
        "help.select.title": "选择魔方",
        "help.select.body":
            "首页按顺序提供 2、3、4、5 阶魔方、N 阶魔方和异形魔方。\n"
            "N 阶入口可选 6–17 阶；异形目录按类型和阶数选择，每种魔方都有示意图。\n"
            "列出的异形魔方均已接入录入与求解；首页底部的搜索可按名称快速查找。",
        "help.input.title": "录入布局",
        "help.input.body":
            "在展开图上逐格点色即可录入每个面的颜色：先从六色选择器选好颜色，\n"
            "再逐个点格子。也可点「随机」载入一个随机打乱来试解；\n"
            "录入完成后点「校验」可检查布局是否合法。",
        "help.icons_input.title": "录入页图标",
        "help.icons_input.body":
            "返回箭头：回到主页；书本：打开教学演示目录；− / +：缩小或放大棋盘。\n"
            "普通魔方齿轮：打开配色设置，调整各色号的显示颜色；油漆桶：用当前选中的颜色填满这一面。\n"
            "左弯箭头 / 右弯箭头：撤销 / 重做上一次颜色修改；左右尖括号：切换当前显示的魔方面。\n"
            "立方体：进入手动拧动；交叉箭头：载入随机打乱状态；垃圾桶：清空已录入颜色。\n"
            "播放三角形：开始求解；圆圈勾号：校验当前布局；剪贴板：粘贴或输入打乱公式。\n"
            "W / Y / R / O / B / G 色块：选择后续填色使用的白 / 黄 / 红 / 橙 / 蓝 / 绿。齿轮：打开设置。",
        "help.icons_twist.title": "拧魔方页图标",
        "help.icons_twist.body":
            "返回箭头：返回录入页；勾号：完成手动拧动并返回录入页，当前转动会保存。\n"
            "左弯箭头 / 右弯箭头：撤销 / 重做一次转动；锁 / 开锁：切换拖动模式。锁定时拖动棋盘会拧动选中的层，解锁时拖动会旋转视角。\n"
            "单层 / 宽层图标：切换只拧外层或同时拧动多层；环形箭头：将 3D 视角恢复到默认方向。",
        "help.icons_playback.title": "还原回放页图标",
        "help.icons_playback.body":
            "双左箭头：跳到还原开始；左箭头：后退一步；右箭头：前进一步；双右箭头：跳到还原完成。\n"
            "播放三角形：自动播放步骤；暂停图标：暂停播放。环形箭头：恢复 3D 视角；返回箭头：回到录入页。\n"
            "播放速度和步骤停留时间通过旁边的滑杆调整；底部的「镜头跟随」控制回放时视角自动跟随的速度。",
        "help.solve.title": "一键求解",
        "help.solve.body":
            "录入完成后点「开始求解」，程序会在后台计算还原步骤，\n"
            "实时显示当前阶段与进度，随时可以取消。",
        "help.playback.title": "3D 回放",
        "help.playback.body":
            "求解结果会用 3D 视图逐步演示：拖动可旋转视角，滚轮 / 双指可缩放；\n"
            "支持上一步 / 下一步 / 自动播放 / 跳到结尾，还能调节播放速度。",
        "help.demo.title": "教学演示",
        "help.demo.body":
            "演示目录按阶数收录了标准方法：2 阶分层法、3 阶七步法、\n"
            "4 阶与 5 阶降阶法。5 阶部分只讲它与 4 阶的不同：\n"
            "中心是 3×3（带固定中心块），每条棱由中棱加两块翼棱组成。\n"
            "异形魔方的演示页还提供「学习路线」，按章节讲解四叶草金字塔、\n"
            "五魔球、菱形斜转、Jewel FTO、Rua、菱形/水晶金字塔等解法。",
        "help.formula.title": "进阶公式库",
        "help.formula.body":
            "首页底部的 Σ 进入公式库：离线收录 2–5 阶、SQ1、斜转、金字塔、\n"
            "三阶五魔方的进阶公式（43 个公式集、6060 个情况，含 4/5 阶 parity、\n"
            "最后两中心/两棱），可按阶段、前提和关键字搜索，并在 3D 模型上演示。",
        "help.practice.title": "公式练习",
        "help.practice.body":
            "在公式库或练习页选择公式集与阶数即可练习：随机对位、可选常用公式、\n"
            "记录学习状态并优先出薄弱情况，支持 OK/+2/DNF 与 ao5/ao12。",
        "help.camera.title": "拍照识别",
        "help.camera.body":
            "在首页底部点相机图标（部分异形录入页也有拍照入口）：\n"
            "把魔方一个整面正对取景框拍照或导入照片，识别后在小模型上修正并应用。\n"
            "Android 用系统照片选择器，无需相册权限；支持到五阶及部分异形。",
        "help.theme.title": "设置",
        "help.theme.body":
            "在首页进入「设置」，可切换 主题（自动 / 浅色 / 深色）与 语言（简中 / English / 日本語），\n"
            "还能选择 输入方式（高级 / 简洁）。自动主题会跟随系统的深浅色设置。",
        "help.notation.title": "颜色与记号",
        "help.notation.body":
            "魔方六色固定：上黄、下白、前蓝、后绿、左橙、右红。\n"
            "常用记号：R L U D F B 转最外层，加 ' 表示逆时针，加 2 表示转 180°；\n"
            "小写（如 r u）表示宽层（一次转多层），4/5 阶降阶法常用。",
        "help.algo.title": "求解原理（进阶）",
        "help.algo.body":
            "2 阶用双向相遇搜索（角块状态），3 阶用两阶段算法（Kociemba），都力求步数少；\n"
            "4 阶与 5 阶用降阶法：先还原中心块，再配对棱块，最后当作三阶还原。\n"
            "5 阶会比较多条配棱与收尾路线，并对完整解法做回放校验；\n"
            "若极端局面仍无法完成，会提示失败，而不会给出错误解法。\n"
            "异形魔方按几何使用专用求解器（转棱、SQ、镜面斜转、斜转终极、花瓣宏等），\n"
            "解法会完整回放验证后再展示。",

        "input.back": "←返回",
        "input.title": "录入 {n}x{n}",
        "input.demo": "演示",
        "input.face": "当前面：{face} ({code})",
        "input.face_progress": "{face}({code}) {face_done}/{face_total}",
        "input.progress": "录入进度 {done}/{total}",
        "input.pick": "取色",
        "input.fill": "整面填充",
        "input.undo": "撤销",
        "input.redo": "重做",
        "input.prev": "<",
        "input.next": ">",
        "input.twist": "拧魔方",
        "input.random": "随机打乱",
        "input.scramble": "粘贴打乱公式",
        "input.scramble.hint": "如 R U R' U' 或 R,U,R',U'",
        "input.scramble.ok": "应用",
        "input.scramble.loaded": "已按公式打乱（{k} 步）",
        "input.scramble.empty": "请输入打乱公式",
        "input.scramble.error": "无法识别的动作：{tok}",
        "input.clear": "清空",
        "input.check": "校验",
        "input.assign": "赋予初始值",
        "input.solve": "开始求解",
        "input.missing": "未填写：{list}",
        "input.valid": "状态合法 ✓",
        "input.filled": "已将 {face} 面填为 {col}",
        "input.already": "{face} 面已是 {col}",
        "input.undone": "已撤销",
        "input.redone": "已重做",
        "input.picked": "已取色 {col}，可继续填色",
        "input.random_loaded": "已载入随机布局（{k} 步打乱）",
        "input.cleared": "已清空",
        "input.resumed": "已恢复上次录入的布局",
        "input.clear.title": "确认清空",
        "input.clear.msg": "确定要清空全部已录入的颜色吗？",
        "input.cancel": "取消",
        "input.clear.ok": "确定清空",

        "solving.title": "正在求解…",
        "solving.preparing": "准备中",
        "solving.cancel": "取消",
        "solving.cancelling": "正在取消…",
        "solving.pairing": "棱块配对 {done}/12",
        "solving.depth": "中心求解深度 {depth}",

        "playback.total": "共 {k} 步",
        "playback.failed": "该打乱超出现有求解范围，未找到解法，请换一个打乱再试。",
        "playback.step": "第 {i}/{t} 步",
        "playback.current": "当前动作：{move}",
        "playback.ready": "准备播放",
        "playback.start": "回到初始",
        "playback.prev": "<",
        "playback.play": "▶",
        "playback.pause": "▌▌",
        "playback.next": ">",
        "playback.end": "跳结尾",
        "playback.reset_view": "还原视角",
        "playback.back": "返回录入",
        "playback.speed": "速度",
        "playback.hold": "停留",

        "confirm.title": "确认",
        "confirm.ok": "确定",
        "confirm.cancel": "取消",
        "playback.confirm.start": "回到初始状态？当前播放进度会重置。",
        "playback.confirm.end": "跳到结尾？",
        "playback.confirm.back": "返回录入页？",

        "demo.back_to_menu": "←目录",
        "demo.no_image": "无图",
        "demo.switch": "切换阶数",
        "demo.playing": "播放中…",
        "demo.progress": "动作 {i}/{total} · {move}",
        "help.icons_demo.title": "演示页图标",
        "help.icons_demo.body":
            "返回箭头：回到演示目录选择案例；循环箭头：切换魔方阶数；起点图标：将当前案例重置到开头。\n"
            "左箭头：以动画撤回上一个公式动作；右箭头：以动画执行下一个公式动作。界面会显示已完成的动作数。\n"
            "播放三角形：从当前进度继续自动播放，完成后再次点击可从头播放；播放中变成停止图标，点击后停在最后完成的动作。\n"
            "环形箭头：恢复 3D 视角。",
        "demo.case": "案例：{name}",
        "demo.step_n": "第 {n} 步",
        "demo.title_step": "第 {cn} 步 · {title}（{i}/{total}）",
        "demo.menu_step": "第 {cn} 步 · {title}",
        "demo.mode.menu.2": "二阶 · 教学目录",
        "demo.mode.menu.3": "三阶 · 教学目录",
        "demo.mode.menu.4": "四阶 · 教学目录",
        "demo.mode.menu.5": "五阶 · 教学目录",
        "demo.mode.title.2": "二阶 · 分层法",
        "demo.mode.title.3": "三阶 · 七步法",
        "demo.mode.title.4": "四阶 · 降阶法",
        "demo.mode.title.5": "五阶 · 降阶法",

        "twist.done": "完成",
        "twist.lock_on": "锁定视角：开",
        "twist.lock_off": "锁定视角：关",
        "twist.wide_on": "宽层：开",
        "twist.wide_off": "宽层：关",
        "twist.hint_lock_on": "已锁定视角：拖动魔方转动层；滚轮缩放已禁用",
        "twist.hint_lock_off": "视角自由：拖动旋转视角，滚轮缩放",
        "twist.hint_wide": "（宽层开：拧最外层时连同内层一起转）",
        "twist.congrats_title": "恭喜还原！",
        "twist.congrats_body": "你已成功还原魔方！",
        "twist.congrats_ok": "继续",
    },

    LANG_EN: {
        "app.name": "3D Cube Solver",
        "face.U": "Up", "face.D": "Down", "face.F": "Front",
        "face.B": "Back", "face.R": "Right", "face.L": "Left",

        "stage.centers": "Solving centers",
        "stage.edge_pairing": "Pairing edges",
        "stage.orient": "Fixing middle-edge orientation",
        "stage.parity": "Parity fix",
        "stage.reduced_3x3": "Solving as a 3×3",
        "stage.done": "Done",

        "home.subtitle": "2×2 / 3×3 / 4×4 / 5×5 Cubes · Smart Solver",
        "home.card.2.title": "2×2 Cube",
        "home.card.2.desc": "Solve the Pocket Cube",
        "home.card.3.title": "3×3 Cube",
        "home.card.3.desc": "Solve the Rubik's Cube",
        "home.card.4.title": "4×4 Cube",
        "home.card.4.desc": "Solve the Rubik's Revenge",
        "home.card.5.title": "5×5 Cube",
        "home.card.5.desc": "Solve the Professor's Cube",
        "home.help": "Help",
        "formula.home": "Algs",
        "formula.title": "3×3 CFOP formula cases",
        "formula.hint": "Cases are grouped into Cross, F2L, OLL, and PLL. Match the pictured state, then play the formula step by step.",
        "home.version": "Version {version}",
        "home.settings": "Settings",

        "theme.auto": "Auto",
        "theme.light": "Light",
        "theme.dark": "Dark",

        "settings.title": "Settings",
        "settings.theme": "Theme",
        "settings.language": "Language",
        "settings.input_mode": "Input mode",
        "settings.about": "About",
        "settings.about_tagline": "Real algorithmic solving from 2×2 to 17×17, plus edge-turning, mirror, Skewb, SQ, petal and expanded irregular puzzles.",
        "settings.about_feature": "Searchable image catalogue · standard cubes 2–17 · expanded irregular puzzles · animated 3D playback · Chinese / English / Japanese",

        "inputmode.advanced": "Advanced",
        "inputmode.simple": "Simple",

        "help.title": "Help",
        "help.close": "Close",
        "help.select.title": "Choose a puzzle",
        "help.select.body":
            "The home page lists 2–5 cubes, N×N (6–17), then the shape-mod catalog.\n"
            "Choose an order from 6 to 17 under N×N; the shape-mod catalog is chosen by type and order,\n"
            "each with a thumbnail. Every listed irregular puzzle supports input and solving;\n"
            "use the Search button at the bottom of Home to find a puzzle by name.",
        "help.input.title": "Enter the layout",
        "help.input.body":
            "Tap cells to set each facelet's color: first pick a color from the "
            "six-swatch selector,\nthen tap the cells. Or press Random to load a "
            "random scramble for testing;\npress Validate to check whether the layout is legal.",
        "help.icons_input.title": "Input screen icons",
        "help.icons_input.body":
            "Back arrow: return home; book: open the demo catalog; − / +: zoom the grid out or in.\n"
            "Cube gear: open colour settings to change the display palette. Paint bucket: fill the current face with the selected colour.\n"
            "Curved left / right arrows: undo / redo the last color edit; angle arrows: switch the displayed cube face.\n"
            "Cube: open manual turning; shuffle arrows: load a random scramble; trash: clear entered colors.\n"
            "Play triangle: solve; circled check: validate the layout; clipboard: paste or enter scramble notation.\n"
            "W / Y / R / O / B / G swatches: choose white / yellow / red / orange / blue / green for the next fill. Gear: open Settings.",
        "help.icons_twist.title": "Manual turning icons",
        "help.icons_twist.body":
            "Back arrow: return to input; check: finish manual turning and return, saving the current turns.\n"
            "Curved left / right arrows: undo / redo a turn; lock / unlock: change drag mode. Locked: drag to turn the selected layer. Unlocked: drag to rotate the view.\n"
            "Single / wide layer: switch between turning one outer layer or multiple layers; circular arrow: restore the default 3D view.",
        "help.icons_playback.title": "Solution playback icons",
        "help.icons_playback.body":
            "Double-left: jump to the beginning; left: step back; right: step forward; double-right: jump to the solved state.\n"
            "Play triangle: play steps automatically; pause: pause playback. Circular arrow: reset the 3D view; back arrow: return to input.\n"
            "Use the nearby sliders for playback speed and step hold time; the Camera Follow slider sets how fast the view follows during playback.",
        "help.solve.title": "One-tap solve",
        "help.solve.body":
            "After entering the layout, press Solve; the solver computes the "
            "solution in the background,\nshowing the current stage and progress "
            "in real time. You can cancel at any time.",
        "help.playback.title": "3D playback",
        "help.playback.body":
            "The solution is played back step by step in a 3D view: drag to rotate, "
            "scroll / pinch to zoom;\nuse Prev / Next / Auto-play / Jump to end, "
            "and adjust the playback speed and hold time.",
        "help.demo.title": "Tutorial demos",
        "help.demo.body":
            "The catalog collects standard methods by order: 2×2 layer-by-layer, 3×3 seven-step,\n"
            "and 4×4 / 5×5 reduction. The 5×5 section focuses on what differs from 4×4:\n"
            "centers are 3×3 (with a fixed center) and each edge has a middle edge plus 2 wings.\n"
            "Irregular-puzzle demo pages also offer a Learning Route covering Clover Pyraminx,\n"
            "Megaminx Ball, Skewb Rhombic, Jewel FTO, Rua, Pyraminx Diamond/Crystal and more.",
        "help.formula.title": "Advanced formula library",
        "help.formula.body":
            "Open it from the Σ button at the bottom of Home: an offline catalog for 2×2–5×5,\n"
            "SQ-1, Skewb, Pyraminx and 3-layer Megaminx (43 sets, 6,060 cases, including\n"
            "4×4 / 5×5 parity and last-two-centres/edges), searchable by stage, prerequisite\n"
            "and keyword, with 3-D demos.",
        "help.practice.title": "Formula practice",
        "help.practice.body":
            "Choose a set and order to practise: randomised holds/alignment, favourite\n"
            "algorithms, learning status and weak-case priority, with OK/+2/DNF and ao5/ao12.",
        "help.camera.title": "Photo scan",
        "help.camera.body":
            "Tap the camera icon at the bottom of Home (some irregular input pages also offer photo entry):\n"
            "aim one whole face into the guide box (or import a photo), fix any uncertain sticker, then apply.\n"
            "Android uses the system photo picker, so no gallery permission is needed;\n"
            "supported up to order five and some irregular puzzles.",
        "help.theme.title": "Settings",
        "help.theme.body":
            "Open Settings from the home screen to switch the theme (Auto / Light / Dark) and language\n"
            "(Simplified Chinese / English / Japanese), and to pick the input mode (Advanced / Simple).\n"
            "The Auto theme follows your system light or dark setting.",
        "help.notation.title": "Colors & notation",
        "help.notation.body":
            "The six colors are fixed: yellow up, white down, blue front, "
            "green back, orange left, red right.\n"
            "Notation: R L U D F B turn the outer layer; ' means counter-clockwise, "
            "2 means 180°;\nlowercase (e.g. r u) means a wide turn (multiple layers "
            "at once), common in 4×4 / 5×5 reduction.",
        "help.algo.title": "How it solves (advanced)",
        "help.algo.body":
            "2×2 uses a bidirectional corner-state search; 3×3 uses a two-phase algorithm (Kociemba),\n"
            "both aiming for short solutions;\n"
            "4×4 and 5×5 use reduction: solve centers, pair edges, then solve as a 3×3.\n"
            "5×5 compares several edge-pairing and finishing routes and replays the complete solution;\n"
            "if an extreme case still cannot finish, it reports failure instead of a wrong solution.\n"
            "Irregular puzzles use geometry-specific solvers (edge-turning, SQ, Mirror Skewb,\n"
            "Skewb Ultimate, shortened petal macros); answers are replayed completely before playback.",

        "input.back": "← Back",
        "input.title": "Enter {n}×{n}",
        "input.demo": "Demos",
        "input.face": "Face: {face} ({code})",
        "input.face_progress": "{face} ({code}) {face_done}/{face_total}",
        "input.progress": "Progress {done}/{total}",
        "input.pick": "Eyedropper",
        "input.fill": "Fill face",
        "input.undo": "Undo",
        "input.redo": "Redo",
        "input.prev": "<",
        "input.next": ">",
        "input.twist": "Twist",
        "input.random": "Random",
        "input.scramble": "Paste scramble",
        "input.scramble.hint": "e.g. R U R' U' or R,U,R',U'",
        "input.scramble.ok": "Apply",
        "input.scramble.loaded": "Scrambled from formula ({k} moves)",
        "input.scramble.empty": "Enter a scramble first",
        "input.scramble.error": "Unrecognized move: {tok}",
        "input.clear": "Clear",
        "input.check": "Validate",
        "input.assign": "Set initial",
        "input.solve": "Solve",
        "input.missing": "Missing: {list}",
        "input.valid": "Valid state ✓",
        "input.filled": "Filled face {face} with {col}",
        "input.already": "Face {face} is already {col}",
        "input.undone": "Undone",
        "input.redone": "Redone",
        "input.picked": "Picked {col}; keep filling",
        "input.random_loaded": "Loaded a random layout ({k}-move scramble)",
        "input.cleared": "Cleared",
        "input.resumed": "Previous input layout restored",
        "input.clear.title": "Confirm clear",
        "input.clear.msg": "Clear all entered colors?",
        "input.cancel": "Cancel",
        "input.clear.ok": "Clear",

        "solving.title": "Solving…",
        "solving.preparing": "Preparing",
        "solving.cancel": "Cancel",
        "solving.cancelling": "Cancelling…",
        "solving.pairing": "Pairing edges {done}/12",
        "solving.depth": "Center search depth {depth}",

        "playback.total": "{k} moves",
        "playback.failed": "No solution found for this scramble; try a different one.",
        "playback.step": "Move {i}/{t}",
        "playback.current": "Move: {move}",
        "playback.ready": "Ready",
        "playback.start": "Start",
        "playback.prev": "<",
        "playback.play": "▶",
        "playback.pause": "▌▌",
        "playback.next": ">",
        "playback.end": "End",
        "playback.reset_view": "Reset view",
        "playback.back": "Back to input",
        "playback.speed": "Speed",
        "playback.hold": "Hold",

        "confirm.title": "Confirm",
        "confirm.ok": "OK",
        "confirm.cancel": "Cancel",
        "playback.confirm.start": "Back to the start? Playback progress will reset.",
        "playback.confirm.end": "Jump to the end?",
        "playback.confirm.back": "Back to input?",

        "demo.back_to_menu": "← Catalog",
        "demo.no_image": "No image",
        "demo.switch": "Switch order",
        "demo.playing": "Playing…",
        "demo.progress": "Move {i}/{total} · {move}",
        "help.icons_demo.title": "Demo screen icons",
        "help.icons_demo.body":
            "Back arrow: choose a case in the demo catalog; cycle arrows: change cube size; start icon: restart the current case.\n"
            "Left arrow: animate undoing the previous formula move; right arrow: animate the next formula move. The counter shows completed moves.\n"
            "Play triangle: continue automatically from the current position, or replay from the beginning after completion. While playing, Stop returns to the last completed move.\n"
            "Circular arrow: reset the 3D view.",
        "demo.case": "Case: {name}",
        "demo.step_n": "Step {n}",
        "demo.title_step": "Step {n} · {title} ({i}/{total})",
        "demo.menu_step": "Step {n} · {title}",
        "demo.mode.menu.2": "2×2 · Tutorial Catalog",
        "demo.mode.menu.3": "3×3 · Tutorial Catalog",
        "demo.mode.menu.4": "4×4 · Tutorial Catalog",
        "demo.mode.menu.5": "5×5 · Tutorial Catalog",
        "demo.mode.title.2": "2×2 · Layer-by-Layer",
        "demo.mode.title.3": "3×3 · Seven-Step Method",
        "demo.mode.title.4": "4×4 · Reduction Method",
        "demo.mode.title.5": "5×5 · Reduction Method",

        "twist.done": "Done",
        "twist.lock_on": "Lock view: On",
        "twist.lock_off": "Lock view: Off",
        "twist.wide_on": "Wide: On",
        "twist.wide_off": "Wide: Off",
        "twist.hint_lock_on": "View locked: drag the cube to turn layers; zoom is locked",
        "twist.hint_lock_off": "View free: drag to rotate the view, scroll to zoom",
        "twist.hint_wide": "(Wide on: turning the outer layer also turns the inner layer)",
        "twist.congrats_title": "Congratulations!",
        "twist.congrats_body": "You solved the cube!",
        "twist.congrats_ok": "Continue",
    },

    LANG_JA: {
        "app.name": "3Dルービックキューブ ソルバー",
        "face.U": "上", "face.D": "下", "face.F": "前",
        "face.B": "後", "face.R": "右", "face.L": "左",

        "stage.centers": "センターを揃える",
        "stage.edge_pairing": "エッジをペアリング",
        "stage.orient": "中エッジの向きを修正",
        "stage.parity": "パリティ処理",
        "stage.reduced_3x3": "3×3 として解く",
        "stage.done": "完了",

        "home.subtitle": "2×2 / 3×3 / 4×4 / 5×5 キューブ · スマート攻略",
        "home.card.2.title": "2×2 キューブ",
        "home.card.2.desc": "ポケットキューブを解く",
        "home.card.3.title": "3×3 キューブ",
        "home.card.3.desc": "ルービックキューブを解く",
        "home.card.4.title": "4×4 キューブ",
        "home.card.4.desc": "ルービックリベンジを解く",
        "home.card.5.title": "5×5 キューブ",
        "home.card.5.desc": "プロフェッサーキューブを解く",
        "home.help": "使い方",
        "formula.home": "公式集",
        "formula.title": "3×3 CFOP 状況別公式",
        "formula.hint": "Cross、F2L、OLL、PLLに分類しています。図の状態を見分けて、公式を一手ずつ再生できます。",
        "home.version": "バージョン {version}",
        "home.settings": "設定",

        "theme.auto": "自動",
        "theme.light": "ライト",
        "theme.dark": "ダーク",

        "settings.title": "設定",
        "settings.theme": "テーマ",
        "settings.language": "言語",
        "settings.input_mode": "入力方式",
        "settings.about": "アプリについて",
        "settings.about_tagline": "2×2〜17×17 に加え、辺回転・ミラー・スキューブ・SQ・ペタル・拡張変形パズルを実アルゴリズムで求解。",
        "settings.about_feature": "検索できる画像カタログ · 2〜17段標準キューブ · 拡張変形パズル · 3Dアニメ再生 · 中/英/日",

        "inputmode.advanced": "詳細入力",
        "inputmode.simple": "シンプル入力",

        "help.title": "使い方",
        "help.close": "閉じる",
        "help.select.title": "魔方を選ぶ",
        "help.select.body":
            "ホームには2～5段、N×N（6～17）、変形キューブの順に表示されます。\n"
            "N×Nでは6～17段を選べます。異形カタログは種類と段数で選べ、各項目に図があります。\n"
            "掲載の異形魔方はいずれも入力と解法に対応しています。\n"
            "ホーム下部の検索ボタンから名前で探せます。",
        "help.input.title": "配置を入力",
        "help.input.body":
            "セルをタップして各面の色を入力します：先に6色セレクターで色を選び、\n"
            "セルを順にタップします。「ランダム」でスクランブルを読み込んで試せます。\n"
            "入力後は「検証」で配置が正しいか確認できます。",
        "help.icons_input.title": "入力画面のアイコン",
        "help.icons_input.body":
            "戻る矢印：ホームへ戻る；本：デモ一覧を開く；− / ＋：盤面を縮小 / 拡大します。\n"
            "通常キューブの歯車：配色設定を開き、表示色を調整します。バケツ：選択中の色で面を塗ります。\n"
            "左 / 右の曲がった矢印：色変更を元に戻す / やり直す；左右の山形：表示する面を切り替えます。\n"
            "キューブ：手動回転画面を開く；シャッフル：ランダム状態を読み込む；ゴミ箱：入力色を消去します。\n"
            "再生：解き始める；丸付きチェック：配置を検証；クリップボード：スクランブル記法を貼り付け / 入力します。\n"
            "W / Y / R / O / B / G：次に塗る白 / 黄 / 赤 / 橙 / 青 / 緑を選択；歯車：設定を開きます。",
        "help.icons_twist.title": "手動回転画面のアイコン",
        "help.icons_twist.body":
            "戻る矢印：入力画面へ戻る；チェック：回転を保存して入力画面へ戻ります。\n"
            "左 / 右の曲がった矢印：回転を元に戻す / やり直す；ロック / 解除：ドラッグ方法を切り替えます。ロック中は層を回し、解除中は視点を動かします。\n"
            "単層 / ワイド：外側1層または複数層を回転；円形矢印：3D視点を初期状態に戻します。",
        "help.icons_playback.title": "解答再生画面のアイコン",
        "help.icons_playback.body":
            "二重左矢印：最初へ；左矢印：1手戻る；右矢印：1手進む；二重右矢印：完成状態へ移動します。\n"
            "再生：自動再生；一時停止：再生を止めます。円形矢印：3D視点を戻す；戻る矢印：入力画面へ戻ります。\n"
            "近くのスライダーで再生速度と各手の表示時間を調整できます。下部の「カメラ追従」は再生中の視点追従速度を設定します。",
        "help.solve.title": "ワンタップで解く",
        "help.solve.body":
            "入力が終わったら「解く」を押すと、バックグラウンドで解法を計算します。\n"
            "現在の段階と進捗をリアルタイム表示し、いつでもキャンセルできます。",
        "help.playback.title": "3D 再生",
        "help.playback.body":
            "解法を 3D ビューで順番に再生します：ドラッグで回転、"
            "スクロール / ピンチでズーム。\n"
            "前へ / 次へ / 自動再生 / 最後へジャンプに対応し、"
            "再生速度と停止時間も調整できます。",
        "help.demo.title": "チュートリアル",
        "help.demo.body":
            "目次には階数ごとの標準的な手順を収録しています：2×2 レイヤー法、3×3 七手順法、\n"
            "4×4 / 5×5 縮約法。5×5 は 4×4 との違いに注目します——\n"
            "センターは 3×3（固定センターあり）で、各エッジは中エッジ + 2 ウィングの3つで構成されます。\n"
            "異形パズルのデモページには「学習ルート」もあり、四葉ピラミンクス、\n"
            "メガミンクスボール、スキューブ菱形、Jewel FTO、Rua、菱形／水晶ピラミンクスなどを章ごとに解説します。",
        "help.formula.title": "上級公式集",
        "help.formula.body":
            "ホーム下部の Σ から開きます。2～5段・SQ1・Skewb・Pyraminx・3段Megaminx の\n"
            "オフライン公式集（43セット・6,060ケース。4×4 / 5×5 のパリティ、\n"
            "最後の2センター／2エッジを含む）。段階・前提・キーワードで検索でき、3Dで演示します。",
        "help.practice.title": "公式の練習",
        "help.practice.body":
            "セットと段数を選んで練習：向き・位置合わせの変化、よく使う公式、学習状態、\n"
            "苦手優先、OK/+2/DNF と ao5/ao12 に対応します。",
        "help.camera.title": "写真読み取り",
        "help.camera.body":
            "ホーム下部のカメラアイコンをタップ（一部の異形入力画面にも写真入口があります）。\n"
            "1面全体をガイド枠に合わせて撮影（または写真を読み込み）、モデル上で不確かな色を直して適用します。\n"
            "Android はシステムの写真選択画面を使うためギャラリー権限は不要で、\n"
            "5段以下と一部の変形に対応します。",
        "help.theme.title": "設定",
        "help.theme.body":
            "ホーム画面から「設定」を開き、テーマ（自動 / ライト / ダーク）と言語（簡体字 / English / 日本語）、\n"
            "入力方式（詳細 / シンプル）を切り替えられます。自動テーマはシステムの明暗設定に従います。",
        "help.notation.title": "色と記号",
        "help.notation.body":
            "6色は固定です：上が黄、下が白、前が青、後ろが緑、左が橙、右が赤。\n"
            "記号：R L U D F B は外層を回し、' は反時計回り、2 は 180° を表します；\n"
            "小文字（r u など）はワイド（複数層を同時に回す）で、"
            "4×4 / 5×5 の縮約法でよく使います。",
        "help.algo.title": "解法のしくみ（上級）",
        "help.algo.body":
            "2×2 は角の状態を双方向探索し、3×3 は二段階アルゴリズム（Kociemba）で手数を抑えます；\n"
            "4×4 と 5×5 は縮約法：センターを揃え、エッジをペアリングし、最後に 3×3 として解きます。\n"
            "5×5 は複数のエッジペアリング／仕上げ経路を比較し、完全な解法を再生検証します；\n"
            "極端な局面で完了できない場合も、誤った解法ではなく失敗を通知します。\n"
            "異形パズルは形状ごとの専用ソルバー（辺回転、SQ、ミラースキューブ、\n"
            "スキューブアルティメット、短縮ペタルマクロなど）を使い、\n"
            "完全な再生検証後に手順を表示します。",

        "input.back": "← 戻る",
        "input.title": "入力 {n}×{n}",
        "input.demo": "デモ",
        "input.face": "面：{face} ({code})",
        "input.face_progress": "{face}({code}) {face_done}/{face_total}",
        "input.progress": "入力進捗 {done}/{total}",
        "input.pick": "スポイト",
        "input.fill": "面を塗る",
        "input.undo": "元に戻す",
        "input.redo": "やり直す",
        "input.prev": "<",
        "input.next": ">",
        "input.twist": "回す",
        "input.random": "ランダム",
        "input.scramble": "スクランブルを貼り付け",
        "input.scramble.hint": "例: R U R' U' または R,U,R',U'",
        "input.scramble.ok": "適用",
        "input.scramble.loaded": "スクランブルを適用しました（{k} 手）",
        "input.scramble.empty": "スクランブルを入力してください",
        "input.scramble.error": "認識できない手順: {tok}",
        "input.clear": "クリア",
        "input.check": "検証",
        "input.assign": "初期値を設定",
        "input.solve": "解く",
        "input.missing": "未入力: {list}",
        "input.valid": "状態は有効 ✓",
        "input.filled": "面 {face} を {col} で塗りました",
        "input.already": "面 {face} はすでに {col} です",
        "input.undone": "元に戻しました",
        "input.redone": "やり直しました",
        "input.picked": "{col} をスポイトしました。続けて入力できます",
        "input.random_loaded": "ランダム配置を読み込みました（{k} 手スクランブル）",
        "input.cleared": "クリアしました",
        "input.resumed": "前回の入力配置を復元しました",
        "input.clear.title": "クリアの確認",
        "input.clear.msg": "入力した色をすべてクリアしますか？",
        "input.cancel": "キャンセル",
        "input.clear.ok": "クリアする",

        "solving.title": "求解中…",
        "solving.preparing": "準備中",
        "solving.cancel": "キャンセル",
        "solving.cancelling": "キャンセル中…",
        "solving.pairing": "エッジをペアリング {done}/12",
        "solving.depth": "センター探索の深さ {depth}",

        "playback.total": "全 {k} 手",
        "playback.failed": "このスクランブルは現行の求解範囲外で解が見つかりませんでした。別のスクランブルでお試しください。",
        "playback.step": "{i}/{t} 手目",
        "playback.current": "現在の手順：{move}",
        "playback.ready": "再生待ち",
        "playback.start": "最初へ",
        "playback.prev": "<",
        "playback.play": "▶",
        "playback.pause": "▌▌",
        "playback.next": ">",
        "playback.end": "最後へ",
        "playback.reset_view": "視点を戻す",
        "playback.back": "入力へ戻る",
        "playback.speed": "速度",
        "playback.hold": "停止時間",

        "confirm.title": "確認",
        "confirm.ok": "OK",
        "confirm.cancel": "キャンセル",
        "playback.confirm.start": "最初に戻りますか？再生の進捗はリセットされます。",
        "playback.confirm.end": "最後へジャンプしますか？",
        "playback.confirm.back": "入力ページに戻りますか？",

        "demo.back_to_menu": "← 目次",
        "demo.no_image": "画像なし",
        "demo.switch": "階数を切り替え",
        "demo.playing": "再生中…",
        "demo.progress": "動作 {i}/{total} · {move}",
        "help.icons_demo.title": "デモ画面のアイコン",
        "help.icons_demo.body":
            "戻る矢印：デモ一覧で例を選択；循環矢印：キューブのサイズを切り替え；開始アイコン：現在の例を最初に戻します。\n"
            "左矢印：前の公式動作をアニメーションで戻す；右矢印：次の公式動作をアニメーションで実行。完了した動作数を表示します。\n"
            "再生：現在の位置から自動再生し、完了後は最初から再生。再生中の停止ボタンで最後に完了した動作に戻ります。\n"
            "円形矢印：3D視点を初期状態に戻します。",
        "demo.case": "ケース：{name}",
        "demo.step_n": "ステップ{n}",
        "demo.title_step": "ステップ{n} · {title}（{i}/{total}）",
        "demo.menu_step": "ステップ{n} · {title}",
        "demo.mode.menu.2": "2×2 · チュートリアル一覧",
        "demo.mode.menu.3": "3×3 · チュートリアル一覧",
        "demo.mode.menu.4": "4×4 · チュートリアル一覧",
        "demo.mode.menu.5": "5×5 · チュートリアル一覧",
        "demo.mode.title.2": "2×2 · レイヤー法",
        "demo.mode.title.3": "3×3 · 七手順法",
        "demo.mode.title.4": "4×4 · 縮約法",
        "demo.mode.title.5": "5×5 · 縮約法",

        "twist.done": "完了",
        "twist.lock_on": "視点固定：オン",
        "twist.lock_off": "視点固定：オフ",
        "twist.wide_on": "ワイド：オン",
        "twist.wide_off": "ワイド：オフ",
        "twist.hint_lock_on": "視点固定オン：キューブをドラッグして層を回します。ズームはロック",
        "twist.hint_lock_off": "視点固定オフ：ドラッグで視点回転、スクロールでズーム",
        "twist.hint_wide": "（ワイドオン：外層を回すと内層も一緒に回ります）",
        "twist.congrats_title": "おめでとうございます！",
        "twist.congrats_body": "キューブを完成させました！",
        "twist.congrats_ok": "続ける",
    },
}


from app.mastermorphix_i18n import MESSAGES as _MORPHIX_MESSAGES

for _language, _messages in _MORPHIX_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.nxn_i18n import MESSAGES as _NXN_MESSAGES
for _language, _messages in _NXN_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.polyhedral_i18n import MESSAGES as _POLY_MESSAGES
for _language, _messages in _POLY_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.articulated_i18n import MESSAGES as _RIGID_MESSAGES
for _language, _messages in _RIGID_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.observation_i18n import MESSAGES as _OBSERVATION_MESSAGES
for _language, _messages in _OBSERVATION_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.six_view_i18n import MESSAGES as _SIX_MESSAGES
for _language, _messages in _SIX_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.penrose_i18n import MESSAGES as _PENROSE_MESSAGES
for _language, _messages in _PENROSE_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.square_family_i18n import MESSAGES as _SQ_MESSAGES
for _language, _messages in _SQ_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.demo_i18n import MESSAGES as _DEMO_MESSAGES
for _language, _messages in _DEMO_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.camera_i18n import MESSAGES as _CAMERA_MESSAGES
for _language, _messages in _CAMERA_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.expanded_i18n import MESSAGES as _EXPANDED_MESSAGES
for _language, _messages in _EXPANDED_MESSAGES.items():
    CATALOG[_language].update(_messages)


from app.entry_i18n import MESSAGES as _ENTRY_MESSAGES
for _language, _messages in _ENTRY_MESSAGES.items():
    CATALOG[_language].update(_messages)

from app.directory_name_i18n import MESSAGES as _DIRECTORY_NAME_MESSAGES
for _language, _messages in _DIRECTORY_NAME_MESSAGES.items():
    CATALOG[_language].update(_messages)


_SESSION_MESSAGES = {
    'zh': {
        'session.recovery_title': '已安全返回首页',
        'session.recovered': '上次进度未能安全恢复，已停止加载。\n原缓存已备份，可继续使用。',
        'session.skipped': '上次进度未能安全恢复，已停止加载。\n原缓存已保留，可继续使用。',
        'session.continue': '继续',
    },
    'en': {
        'session.recovery_title': 'Returned safely to Home',
        'session.recovered': 'The previous session could not be restored safely.\nThe original checkpoint was backed up. You can continue using the app.',
        'session.skipped': 'The previous session could not be restored safely.\nThe original checkpoint was kept. You can continue using the app.',
        'session.continue': 'Continue',
    },
    'ja': {
        'session.recovery_title': 'ホームに戻りました',
        'session.recovered': '前回の状態を安全に復元できませんでした。\n元のデータはバックアップ済みです。そのまま使用できます。',
        'session.skipped': '前回の状態を安全に復元できませんでした。\n元のデータは保存されています。そのまま使用できます。',
        'session.continue': '続ける',
    },
}
for _language, _messages in _SESSION_MESSAGES.items():
    CATALOG[_language].update(_messages)


class Translator(EventDispatcher):
    """持有当前语言并提供 tr()。语言变更时派发 on_language。"""

    lang = StringProperty(LANG_ZH)

    __events__ = ("on_language",)

    def tr(self, key, **kwargs):
        table = CATALOG.get(self.lang, {})
        text = table.get(key)
        if text is None:
            text = CATALOG[LANG_EN].get(key)
        if text is None:
            text = CATALOG[LANG_ZH].get(key)
        if text is None:
            return key
        if kwargs:
            try:
                text = text.format(**kwargs)
            except Exception:
                pass
        return text

    def on_language(self, *args):
        pass


_translator = Translator()


# ===== 模块级便捷接口 =====
def translator() -> Translator:
    return _translator


def tr(key, **kwargs) -> str:
    return _translator.tr(key, **kwargs)


def current_language() -> str:
    return _translator.lang


def set_language(lang: str):
    if lang in LANGUAGES:
        _translator.lang = lang


def cycle_language(lang: str = None) -> str:
    """返回下一个语言代码（循环 zh -> en -> ja -> zh）。"""
    cur = lang or _translator.lang
    try:
        idx = LANGUAGES.index(cur)
    except ValueError:
        idx = 0
    return LANGUAGES[(idx + 1) % len(LANGUAGES)]


def language_name(lang: str) -> str:
    return LANGUAGE_NAMES.get(lang, lang)


# ===== 系统语言检测与持久化 =====
def system_language() -> str:
    """尽力检测系统语言；无法判断时回退 English。"""
    locales = []
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var)
        if val:
            locales.append(val)
    try:
        import locale as _locale
        loc = None
        try:
            loc = _locale.getlocale()[0]
        except Exception:
            loc = None
        if not loc:
            loc = _locale.getdefaultlocale()[0]
        if loc:
            locales.append(loc)
    except Exception:
        pass

    for raw in locales:
        low = str(raw).lower()
        if low.startswith("zh"):
            return LANG_ZH
        if low.startswith("ja"):
            return LANG_JA
        if low.startswith("en"):
            return LANG_EN
    return LANG_EN


def load_saved_language():
    """读取上次保存的语言；不存在时返回 None。"""
    try:
        from app.prefs import get
        lang = get(_PREFS_KEY)
        return lang if lang in LANGUAGES else None
    except Exception:
        return None


def save_language(lang: str):
    try:
        from app.prefs import set as _set
        _set(_PREFS_KEY, lang)
    except Exception:
        pass


def init() -> str:
    """初始化语言：已保存优先，否则默认简体中文。返回最终语言。"""
    lang = load_saved_language() or LANG_ZH
    _translator.lang = lang
    return lang
