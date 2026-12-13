"""核心逻辑层：纯 Python / numpy，**禁止 import 任何 Qt**。

目录规划
--------
enums.py    颜色、块类型等基础枚举
layout.py   坐标系与三类槽位（块槽位 / 面槽位 / 贴纸槽位）   ← 已完成
cubie.py    26 块 × 54 贴纸的状态模型与 18 种基本旋转        （下一步）
coords.py   Kociemba 六个坐标的编解码                        （待实现）
tables.py   移动表 / 剪枝表 / 对称压缩表                      （待实现）
solver.py   两阶段搜索与距离还原                              （待实现）
"""
