# CubeSolver 1.2.44

## 演示

- 目录和播放页共用一套标题、说明、案例、公式、提示和文字样式。长说明可以独立滚动，当前动作和进度显示在播放按钮上方。
- 修复切换型号时模型缩到视图区左下角的问题，以及彭罗斯演示、部分转轴提示、返回入口和十二轴十四面体旧课程的显示问题。
- 普通四阶保留 60 步完整示例，并提供中心归面、棱块配对、降阶还原三段讲解。

## 求解

- 普通与 Plus 版 Mixup 3×3×4、3×4×4 新增从录入状态进行的短复形搜索。4 款共 16 组桌面录入样本完成求解和回放，样本求解时间均小于 7 秒。 [复测报告](../reports/demo-audit/2026-12-07-order-5/report.md)
- 三阶转面八面体、三阶五魔方和普通六至十七阶加入新的公式或中心候选表。四阶中心表采用每字节两项的存储格式，构建包也精简了字体和部分 Android 运行库文件。 [数据说明](optional-solver-data.md)

Android 版提供 arm64-v8a 调试签名 APK，要求 Android 8.0 或以上。使用同一签名的旧 APK 可覆盖升级。Windows x64 版需完整解压后打开 `CubeSolver.exe`。

## English

- The demo catalogue and player share lesson copy and typography. Switching models preserves the viewport. Playback progress and the current action appear above the transport controls.
- Restored Penrose lessons and fixed move guides, return routes, and the saved 14-face Helicopter course. Standard 4×4 retains the 60-move full example alongside separate reduction lessons.
- Added short shell recovery from entered states for Mixup and Mixup Plus 3×3×4 and 3×4×4. All 16 desktop samples solved and replayed, with solving under seven seconds in this sample.
- Includes additional offline lookup routes for three-layer FTO, three-layer Megaminx, and standard 6×6–17×17, plus compact 4×4 tables and smaller bundled assets.

Android downloads are debug-signed ARM64 APKs for Android 8.0 or later. For Windows x64, extract the entire portable ZIP before launching `CubeSolver.exe`.
