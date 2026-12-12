# CubeSolver 1.2.45

## 求解步数

- 五阶足球和五阶二十面体会比较换块公式的插入位置，利用相邻转动的抵消来缩短解法。与 1.2.44 相比，桌面端各 6 组打乱的平均步数分别从 2616 降至 2284、从 1661 降至 1368。
- 星五魔一号、大师布里利克和四阶二十面体的平均步数分别下降 21.2%、20.3% 和 18.4%。四、五阶五魔方也减少了换块前的准备动作。
- 普通版与 Plus 版 Mixup 3×3×4、3×4×4 会同时考虑外形和颜色。16 组八步打乱录入样本均在 6–8 步内还原。复杂形变可能需要更长的解法。

以上测试均从无打乱历史的状态求解，逐步回放验证。[查看测试数据与复测方法](https://github.com/coco54-beep/cube-solver/blob/v1.2.45/reports/optimization/2026-12-12/solver-steps.md)

## 安装

Android 提供 arm64-v8a 调试签名 APK，要求 Android 8.0 或以上。可覆盖安装使用同一签名的旧版。Windows x64 用户请完整解压 ZIP，保留 `_internal` 目录并运行 `CubeSolver.exe`。

## English

The solver now compares insertion points for three-piece exchanges. Across six desktop scrambles per model, average move counts dropped by 12.7% for the five-layer Rayminx and 17.7% for the five-layer Icosamate. Starminx I, Master Brilic, four-layer Icosamate and four- and five-layer Megaminx also gained shorter routes.

Mixup and Mixup Plus 3×3×4 and 3×4×4 solved all 16 eight-turn input samples in 6–8 moves. These results cover short scrambles. All benchmarks used states without scramble history and verified the complete replay.

The debug-signed ARM64 APK requires Android 8.0 or later. On Windows x64, extract the entire portable ZIP before running `CubeSolver.exe`.
