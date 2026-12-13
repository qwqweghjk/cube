"""轨道相机：任意角度观察、无死角、可缩放。

角度约定
--------
yaw   = 绕 Z 轴方位角，0° 时相机在 +Y（正前方，即绿面正对的观察者位置）
pitch = 仰角，+90° 表示相机在正上方（+Z）

标准视角 = yaw 35°、pitch 35.264°，从 URF 那个角附近看过去，
可以看到 U / F / R 三个面，且 Z 轴在屏幕上是竖直的。

左手系
------
世界坐标按**左手系**解释（X 向右、Z 向上、Y 指向观察者），所以
`X × Y = -Z`。OpenGL 的投影矩阵是右手系的，因此在投影矩阵的左乘一个
X 轴翻转矩阵，把两者对上。

效果：标准视角下屏幕上是 **绿(F) 在左、红(R) 在右、白(U) 在上**，
与 `需求/魔方软件需求.md` 的"绿色面朝左前方、红色面朝右前方"一致。
（QPainter 叠加的文字是 2D 绘制的，不受这个翻转影响，不会镜像。）
"""

from __future__ import annotations

import math

from PySide6.QtGui import QMatrix4x4, QVector3D, QVector4D

#: 世界坐标是左手系
LEFT_HANDED = True

#: 标准视角的 yaw / pitch
STANDARD_YAW = 35.0
STANDARD_PITCH = math.degrees(math.atan(1.0 / math.sqrt(2.0)))  # 35.2644°
#: 标准视角的相机距离
STANDARD_DISTANCE = 9.0


class OrbitCamera:
    def __init__(self) -> None:
        self.min_distance = 3.0
        self.max_distance = 40.0
        self.fov = 40.0
        self.reset()

    # ------------------------------------------------------------------ 状态
    def reset(self) -> None:
        self.yaw = STANDARD_YAW
        self.pitch = STANDARD_PITCH
        self.distance = STANDARD_DISTANCE

    def eye(self) -> QVector3D:
        yaw = math.radians(self.yaw)
        pitch = math.radians(self.pitch)
        cp = math.cos(pitch)
        return QVector3D(
            self.distance * cp * math.sin(yaw),
            self.distance * cp * math.cos(yaw),
            self.distance * math.sin(pitch),
        )

    # ------------------------------------------------------------------ 交互
    def orbit(self, dx: float, dy: float, sensitivity: float = 0.4) -> None:
        self.yaw = (self.yaw - dx * sensitivity) % 360.0
        self.pitch = max(-89.0, min(89.0, self.pitch + dy * sensitivity))

    def zoom(self, steps: float) -> None:
        self.distance = max(
            self.min_distance,
            min(self.max_distance, self.distance * math.exp(-steps * 0.12)),
        )

    # ------------------------------------------------------------------ 矩阵
    def view_matrix(self) -> QMatrix4x4:
        m = QMatrix4x4()
        m.lookAt(self.eye(), QVector3D(0.0, 0.0, 0.0), QVector3D(0.0, 0.0, 1.0))
        return m

    def projection_matrix(self, aspect: float) -> QMatrix4x4:
        m = QMatrix4x4()
        m.perspective(self.fov, max(aspect, 1e-6), 0.1, 200.0)
        if LEFT_HANDED:
            # 左手系：X 轴翻转（只影响屏幕左右，不影响深度和文字）
            flip = QMatrix4x4()
            flip.setRow(0, QVector4D(-1.0, 0.0, 0.0, 0.0))
            m = flip * m
        return m

    def mvp(self, aspect: float) -> QMatrix4x4:
        return self.projection_matrix(aspect) * self.view_matrix()
