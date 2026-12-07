# CubeSolver 1.2.43

- 普通四阶的额外搜索增加墙钟预算：典型桌面求解 4–5 秒，慢设备或困难状态不再拖到 20 秒以上。
- 普通四阶加快配棱搜索，并改进中心和配棱路线的选择。普通五阶和高阶也更新了中心与翼棱的整理方法。
- 缩短五角星、古钱币、硬币四面体及多种其他异形魔方的还原步骤。迷彩三阶扩大了难局的搜索范围。
- 更新五魔方、足球、二十面体、战鼓、混合魔方、七巧板等系列的求解算法和离线数据。
- 本轮求解优化用独立录入的状态验证，并检查完整解法的回放。

Android 提供 arm64-v8a 调试签名 APK，适用于 Android 8.0 及以上。原安装包使用相同签名时可直接覆盖更新。Windows x64 便携版需完整解压，再打开 `CubeSolver.exe`。

## English

- Standard 4×4 also caps its extra search by wall-clock time: typical desktop solves finish in 4–5 s, and slow seeds no longer run past 20 s.
- Faster edge pairing for standard 4×4, with improved selection of centre and edge routes. Standard 5×5 and larger cubes also have updated centre and wing algorithms.
- Shorter solutions for Pentacle, Ancient Coin, Coin Tetrahedron, and several other shape mods. Camouflage 3×3 explores additional reduction routes for difficult inputs.
- Updated algorithms and offline data for Megaminx, Football, icosahedral, Drum, Mixup, Tangram, and other puzzle families.
- Solver improvements were tested on independently entered states with full solution replay.
