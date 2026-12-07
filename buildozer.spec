[app]

# ----------------------------------------------------------------------------
# 应用元信息
# ----------------------------------------------------------------------------
title = 3D魔方智能还原
package.name = cubesolver
package.domain = com.example
version = 1.2.43

# 工程源码目录（buildozer 会把它拷贝进打包环境）
source.dir = .
# 注意：扩展名过滤在 pattern 匹配之后无条件生效，include_patterns 只能取消排除、
# 不能新增扩展名。故 .pkl 必须列在 include_exts 里，否则会被丢弃。
source.include_exts = py,kv,png,jpg,json,txt,bin,md,ttf,pkl

# 额外包含的无后缀文件（twophase 预生成表；这些文件无扩展名，靠 pattern 通过）
source.include_patterns = assets/solver_tables/*,twophase/*,joint_dist.bin,p4_table.bin

# 打包时排除：构建脚本目录、研究/实验脚本、git
source.exclude_dirs = scripts,tools,docs,experiments,artifacts,_shots,video_output,.git,.buildozer,__pycache__,.pytest_cache,tests,reports,tmp,bin,build,.venv,venv,env,.idea
# kociemba-src/package_src/twophase 是 solver3 的必需代码。
# 不可用 kociemba-src/*.py 排除顶层文件：通配符也会匹配子目录，导致求解代码全部丢失。
# 以下六张表已被新的状态求解数据替代；本地保留供开发实验，正式包不携带。
# Windows 使用相同清单，运行 python scripts/bundle_assets.py 核对两端规则。
source.exclude_patterns = table_gen*.log,pytest.ini,*.log,count_by_dir.py,count_by_dir_result.txt,count_files.py,count_py_by_dir.py,count_py_result.txt,count_result.txt,count_stats.py,explore_project.py,kociemba-src/*.jpg,kociemba-src/*.md,kociemba-src/*.toml,kociemba-src/*.cfg,kociemba-src/.gitignore,solver/data/circle2_table.bin,solver/data/fused_table.bin,solver/data/ai_cube_patterns.bin,solver/data/burr_cube_patterns.bin,solver/data/cuboid_442_patterns.bin,solver/data/cuboid_442_endgame.bin,solver/data/twobar_table.bin,solver/data/bandaged_c_table.bin,assets/puzzles/pending/lanlan_clover_pyraminx.jpg,assets/puzzles/pending/vp_clover_dodecahedron.png,assets/puzzles/pending/lanlan_sunflower.jpg,assets/puzzles/pending/lanlan_andromeda.jpg,assets/puzzles/lanlan_master_clover.png,assets/puzzles/lanlan_pisces.png,cube/data/master_clover_shell.bin,solver/data/master_clover_colour_group.bin,solver/data/pisces_colour_group.bin,assets/puzzles/planar_rhombic_12.png,assets/puzzles/lanlan_crazy_comet.png,solver/data/crazy_comet_colour_group.bin,solver/data/starminx_i_expanded_group.bin

# ----------------------------------------------------------------------------
# 构建需求
# ----------------------------------------------------------------------------
requirements = python3,kivy==2.3.1,numpy

# 竖屏与左右横屏，跟随手机方向
orientation = portrait, landscape, landscape-reverse
fullscreen = 0

# 架构（arm64 为主；v7a 已放弃，绝大多数新机型都是 64 位）
android.archs = arm64-v8a
android.minapi = 26
android.api = 33
android.add_src = android_src
android.extra_manifest_xml = android_src/tts_queries.xml
android.ndk_api = 26
p4a.hook = scripts/slim_android_runtime.py

# 图标（如无则跳过）
# icon.filename = assets/icons/%source.name%.png

# 权限：离线求解无需网络/存储；CAMERA 供「拍照识别」使用
android.permissions = INTERNET, CAMERA

# 自动接受 Android SDK 许可证
android.accept_sdk_license = True

# python 打包选项
# android.entrypoint 是「Android Activity 类名」，不是 Python 入口脚本！默认
# 即 org.kivy.android.PythonActivity。曾误填 main.py，导致 manifest 启动 Activity
# 变成 main.py，安装后一启动就 ClassNotFoundException 闪退。
android.entrypoint = org.kivy.android.PythonActivity
android.allow_backup = True

# ----------------------------------------------------------------------------
# buildozer 输出
# ----------------------------------------------------------------------------
android.release_artifact = apk

[buildozer]
log_level = 2
warn_on_root = 0

# Android emulator test build; phone APK keeps arm64-v8a.
[app@emulator]
android.archs = x86_64
