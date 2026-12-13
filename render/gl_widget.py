"""三个可开关的"图层" + 实体魔方。

绘制顺序
--------
1. 不透明：54 张贴纸（写深度）
2. 半透明：26 个块，由远到近排序后绘制（不写深度）
3. 线框：坐标系 / 三类槽位
4. QPainter 叠加文字（不受左手系翻转影响）

为什么块要排序：块是半透明塑料，必须从远到近混合；26 个凸盒按中心距离排序
对这种场景足够。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QOpenGLContext,
    QOpenGLFunctions,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QVector2D,
    QVector3D,
    QVector4D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLFramebufferObject,
    QOpenGLFramebufferObjectFormat,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from core.bindings import (
    action_for_key,
    action_spec,
    is_modifier_only,
    sequence_moves,
)
from core.enums import COLOR_HEX, BlockKind, Color
from core.corner_twist import (
    CLEAR_DISTANCE,
    CORNER_BASE,
    TWIST_ANGLE,
    apply_twist,
    corner_axis,
)
from core.edge_flip import (
    EDGE_BASE,
    FLIP_ANGLE,
    apply_flip,
    edge_axis,
)
from core.history import CubeSnapshot, CubeTimeline, HistoryNode
from core.layout import (
    AXES,
    BLOCK_SIZE,
    BLOCK_SLOTS,
    CORNER_SLOTS,
    EDGE_SLOTS,
    FACE_ORDER,
    STICKER_SIZE,
    STICKER_SLOTS,
    solved_sticker_colors,
    stickers_of_block,
)
from core.moves import (
    Move,
    block_destinations,
    blocks_in_layer,
    permute,
    random_moves,
    sticker_destinations,
    stickers_in_layer,
)
from core.symmetry import (
    Symmetry,
    block_destinations as symmetry_block_destinations,
    sticker_destinations as symmetry_sticker_destinations,
    transform_matrix_at,
)

from .camera import (
    STANDARD_DISTANCE,
    STANDARD_PITCH,
    STANDARD_YAW,
    OrbitCamera,
)
from .glconst import (
    BYTES_PER_SOLID_VERTEX,
    BYTES_PER_VERTEX,
    FLOATS_PER_SOLID_VERTEX,
    GL_BLEND,
    GL_COLOR_BUFFER_BIT,
    GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST,
    GL_FLOAT,
    GL_FRAMEBUFFER,
    GL_LINES,
    GL_LINE_SMOOTH,
    GL_MULTISAMPLE,
    GL_ONE_MINUS_SRC_ALPHA,
    GL_RGBA8,
    GL_SAMPLE_ALPHA_TO_COVERAGE,
    GL_SRC_ALPHA,
    GL_TEXTURE0,
    GL_TEXTURE_2D,
    GL_TRIANGLES,
)
from .mesh import VERTICES_PER_BOX, block_centers, build_blocks, build_stickers
from .text_layout import block_size, wrap_lines
from .primitives import (
    LAYER_BUILDERS,
    axis_label_anchor,
    build_block_slots,
    face_label_anchor,
)
from .shaders import (
    BACKGROUND_FRAGMENT_SRC,
    BACKGROUND_VERTEX_SRC,
    FRAGMENT_SRC,
    POST_FRAGMENT_SRC,
    POST_VERTEX_SRC,
    SHADOW_FRAGMENT_SRC,
    SHADOW_VERTEX_SRC,
    SOLID_FRAGMENT_SRC,
    SOLID_VERTEX_SRC,
    VERTEX_SRC,
)

BACKGROUND = (0.055, 0.062, 0.075, 1.0)

#: 材质预设：(高光强度, 高光指数, 轮廓光强度, 颗粒强度)
MATERIAL_STYLES: dict[str, tuple[float, float, float, float]] = {
    "classic": (0.16, 64.0, 0.26, 1.0),
    "matte": (0.045, 18.0, 0.12, 1.8),
    "frosted": (0.03, 10.0, 0.22, 3.4),
    "metal": (0.42, 128.0, 0.40, 0.25),
}

#: 每转 90° 的动画时长（秒）
TURN_SECONDS = 0.22
#: 整体旋转 / 镜像动画时长（秒）
SYMMETRY_ROTATION_SECONDS = 0.55
SYMMETRY_MIRROR_SECONDS = 0.7

#: 是否在整体旋转 / 镜像演示时画出旋转轴（默认隐藏）
SHOW_SYMMETRY_AXIS = False
#: 动画帧间隔（毫秒），约 60fps
FRAME_MS = 16

#: 选中的块 / 贴纸向外平移的距离
BLOCK_OUT = 0.26
STICKER_OUT = 0.12

#: 块原地翻转 / 旋转：动画时长；外移距离用 CLEAR_DISTANCE
BLOCK_TWIST_SECONDS = 1.0
#: 动画的三个阶段：外移、旋转、回位
_TWIST_OUT_END = 0.25
_TWIST_ROTATE_END = 0.75

#: 置换 3D 预览里 4 条移动曲线的颜色
PREVIEW_CURVE_COLORS = ("#FFD166", "#4CC9F0", "#F72585", "#90BE6D")

#: 块槽位标识 -> 在 BLOCK_SLOTS 里的下标
_BLOCK_INDEX = {slot.key: i for i, slot in enumerate(BLOCK_SLOTS)}

def event_key_text(event) -> str:
    """键事件 -> 与设置界面一致的可移植文本（U / Shift+U / Space …）。"""
    try:
        return QKeySequence(event.keyCombination()).toString(
            QKeySequence.SequenceFormat.PortableText
        )
    except (AttributeError, TypeError):
        return ""


@dataclass
class _Turn:
    """一次正在播放的旋转动画。"""

    move: Move
    start: float  # time.monotonic() 起点
    duration: float  # 秒


@dataclass
class _BlockTwist:
    """一次正在播放的块原地翻转 / 旋转。"""

    kind: BlockKind
    slot: int
    angle: float  # 目标角度，带正负号（角块 ±120°，棱块 180°）
    axis: tuple[float, float, float]
    start: float
    duration: float


@dataclass
class _SymmetryAnim:
    """一次正在播放的整体旋转 / 镜像动画。"""

    symmetry: Symmetry
    start: float
    duration: float


@dataclass
class _CameraAnim:
    """一次平滑的视角 / 缩放动画。"""

    start_yaw: float
    start_pitch: float
    start_distance: float
    target_yaw: float
    target_pitch: float
    target_distance: float
    start: float
    duration: float


@dataclass(frozen=True)
class SpaceText:
    """空间画面上的一条文本；坐标按画面宽高的百分比，None 表示自动排版。"""

    text: str
    x: float | None
    y: float | None
    size: int
    color: str


@dataclass
class TextBlock:
    """排版后的文本块：实际像素位置、换行结果和行高。"""

    item: SpaceText
    x: float
    y: float
    lines: list[str]
    line_height: float
    width: float
    overflow: bool = False

    @property
    def height(self) -> float:
        return self.line_height * max(1, len(self.lines))


@dataclass
class ViewState:
    """脚本单步回退用的完整视图状态快照。"""

    sticker_colors: tuple
    block_at_slot: tuple[int, ...]
    sticker_ids: tuple[int, ...]
    timeline: CubeTimeline
    camera_yaw: float
    camera_pitch: float
    camera_distance: float
    hidden_cubies: frozenset[int]
    hidden_stickers: frozenset[int]
    selected_cubies: frozenset[int]
    selected_sticker_ids: frozenset[int]
    last_selected_cubie: int | None
    last_selected_sticker: int | None
    visible_layers: dict[str, bool]
    show_cube: bool
    block_opacity: float
    speed: float
    record_enabled: bool = True
    texts: tuple[SpaceText, ...] = ()


def _box_rows(indices: list[int]) -> np.ndarray:
    """块/贴纸下标 -> 顶点行号（每个盒子 36 个顶点）。"""
    return np.concatenate(
        [np.arange(i * VERTICES_PER_BOX, (i + 1) * VERTICES_PER_BOX) for i in indices]
    )


def _rotate_rows(data: np.ndarray, rows: np.ndarray, axis: int, angle: float) -> None:
    """把顶点数组里指定行的位置和法向绕 axis 旋转 angle（原地修改）。

    顶点布局是 position(3) + normal(3) + color(4)，所以位置和法向各转一次。
    """
    view = data.reshape(-1, FLOATS_PER_SOLID_VERTEX)
    p, q = (axis + 1) % 3, (axis + 2) % 3
    c, s = math.cos(angle), math.sin(angle)
    for base in (0, 3):
        u = view[rows, base + p].copy()
        v = view[rows, base + q].copy()
        view[rows, base + p] = u * c - v * s
        view[rows, base + q] = u * s + v * c


def _rotate_vectors_axis(values: np.ndarray, axis: np.ndarray, angle: float) -> np.ndarray:
    """把一组向量绕任意单位轴旋转（Rodrigues 公式）。"""
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    dot = values @ axis
    cross = np.cross(axis, values)
    return (
        values * cos_a
        + cross * sin_a
        + np.outer(dot, axis) * (1.0 - cos_a)
    )


def _ray_box(origin, direction, center, half):
    """射线与轴对齐盒求交。

    返回 (距离, 进入面所在的轴, 进入面法向的正负)；没打到返回 None。
    斜着打过来时进入面不一定是方向分量最大的那条轴，所以必须记下是哪一面。
    """
    t_min, t_max = 0.0, float("inf")
    enter_axis, enter_sign = 0, 1
    for axis in range(3):
        lo = center[axis] - half
        hi = center[axis] + half
        if abs(direction[axis]) < 1e-9:
            if origin[axis] < lo or origin[axis] > hi:
                return None
            continue
        t_lo = (lo - origin[axis]) / direction[axis]
        t_hi = (hi - origin[axis]) / direction[axis]
        if t_lo <= t_hi:
            t_near, sign = t_lo, -1
        else:
            t_near, sign = t_hi, 1
        if t_near > t_min:
            t_min, enter_axis, enter_sign = t_near, axis, sign
        t_max = min(t_max, max(t_lo, t_hi))
        if t_min > t_max:
            return None
    return t_min, enter_axis, enter_sign

DEFAULT_VISIBILITY = {
    "axes": False,
    "block_slots": False,
    "sticker_slots": False,
    "face_slots": False,
}

LAYER_LABELS = {
    "axes": "坐标系",
    "block_slots": "块槽位（26）",
    "sticker_slots": "贴纸槽位（54）",
    "face_slots": "面槽位（6）",
}


class CubeGLWidget(QOpenGLWidget):
    layerVisibilityChanged = Signal(str, bool)
    #: 鼠标按到视图上（用于把所在空间设为当前空间）
    interacted = Signal()
    #: 魔方颜色状态变化（旋转落定、复原、直接应用）
    cubeChanged = Signal()
    #: 选中的块 / 贴纸变化
    selectionChanged = Signal()
    #: 一次单层旋转（动画播完并落定）结束
    turnFinished = Signal()
    #: 一次整体旋转 / 镜像动画结束
    symmetryFinished = Signal()
    #: 单个棱块翻转 / 角块旋转动画结束
    blockTwistFinished = Signal()
    #: 一次视角 / 缩放动画结束
    cameraFinished = Signal()
    #: 旋转记录变化（新增一步 / 清空）
    historyChanged = Signal()
    #: 魔方被复原
    resetPerformed = Signal()
    #: 开始随机打乱
    scrambleStarted = Signal()
    #: 逐块显示 / 隐藏状态变化（键盘 5/6/7 或脚本指令也会触发）
    cubieVisibilityChanged = Signal()
    #: 魔方实体显示状态变化
    showCubeChanged = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.camera = OrbitCamera()
        self.visible_layers = dict(DEFAULT_VISIBILITY)
        #: 画布缩放时叠加文字要跟着放大缩小
        self._ui_scale = 1.0
        #: 背景色（随主题变化）
        self._background = BACKGROUND
        #: 动画速度倍率（1.0 = 默认速度，越大越快）
        self._speed = 1.0

        # 实体魔方
        self.show_cube = True
        #: 脚本播放期间锁住键盘动作，避免用户操作和脚本抢旋转
        self.input_locked = False
        #: 是否允许鼠标点选块 / 右键取消选择（3D 预览里关闭）
        self.selection_enabled = True
        #: 选中块向外移动的距离（3D 预览会调大）
        self.selection_offset = BLOCK_OUT
        #: 角块旋转 / 棱块翻转后是否继续记录时间线；手动清空记录后恢复
        self.record_enabled = True
        #: 置换 3D 预览的移动曲线（三维采样点）与提示文字
        self._preview_curves: list[list[tuple[float, float, float]]] = []
        self._preview_message = ""
        #: 空间画面上叠加的文本（脚本 text 指令）
        self._texts: list[SpaceText] = []
        #: 只显示这些块槽位线框；None 表示全部 26 个
        self._block_slot_indices: set[int] | None = None
        #: 多空间批量动作回调：由画布注入，keyboard 动作先交给它处理
        self.action_fanout = None
        #: 块主体的不透明度。1.0 = 完全不透明（实体感），<1 = 透视
        self.block_opacity = 1.0
        #: 有选中块时，未选中块（含贴纸）的不透明度
        self.unselected_opacity = 0.55
        #: 材质预设
        self.material_style = "classic"
        #: 被隐藏的可见块编号（代号身份，不是槽位；连同它们的贴纸）
        self.hidden_cubies: set[int] = set()
        #: 被隐藏的贴纸编号（贴纸身份，不是槽位）
        self.hidden_stickers: set[int] = set()

        self._gl: QOpenGLFunctions | None = None
        self._line_program: QOpenGLShaderProgram | None = None
        #: 正在演示的整体旋转 / 镜像旋转轴（单位向量）
        self._symmetry_axis: tuple[float, float, float] | None = None
        self._solid_program: QOpenGLShaderProgram | None = None
        self._background_program: QOpenGLShaderProgram | None = None
        self._background_vao: QOpenGLVertexArrayObject | None = None
        self._shadow_program: QOpenGLShaderProgram | None = None
        self._shadow_vao: QOpenGLVertexArrayObject | None = None
        self._post_program: QOpenGLShaderProgram | None = None
        self._post_vao: QOpenGLVertexArrayObject | None = None
        self._scene_fbo: QOpenGLFramebufferObject | None = None
        self._fbo_pixels = (0, 0)
        self._post_failed = False
        self._line_layers: dict[str, tuple[QOpenGLVertexArrayObject, QOpenGLBuffer, int]] = {}
        self._sticker_vao: tuple[QOpenGLVertexArrayObject, QOpenGLBuffer, int] | None = None
        self._block_vao: tuple[QOpenGLVertexArrayObject, QOpenGLBuffer, int] | None = None
        self._block_centers = block_centers()

        # 魔方状态：54 个槽位上的颜色（None = 未填色）；两个"静态"顶点数组是底稿
        self._sticker_colors: list[Color | None] = solved_sticker_colors()
        self._sticker_base: np.ndarray | None = None
        self._block_base: np.ndarray | None = None

        # 身份：选择跟的是"块/贴纸本身"，不是槽位。
        # _block_at_slot[槽位] = 块编号，_sticker_ids[槽位] = 贴纸编号，
        # 旋转后按置换表一起搬走。
        self._block_at_slot: list[int] = list(range(len(BLOCK_SLOTS)))
        self._sticker_ids: list[int] = list(range(len(STICKER_SLOTS)))

        #: 旋转历史时间线：节点 = 一次基本旋转，支持传送和分支
        self._timeline = CubeTimeline(self._snapshot())

        # 旋转动画：一次播完接着播队列里的下一步
        self._turn: _Turn | None = None
        self._turn_angle = 0.0
        self._queue: list[tuple[Move, float | None]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

        # 块原地翻转 / 旋转动画
        self._block_twist: _BlockTwist | None = None
        self._twist_angle = 0.0
        self._twist_distance = 0.0
        self._twist_progress = 0.0
        self._twist_timer = QTimer(self)
        self._twist_timer.setInterval(FRAME_MS)
        self._twist_timer.timeout.connect(self._tick_twist)

        # 选择状态：块编号、贴纸编号（不是槽位）；选中后向外平移
        self.selected_cubies: set[int] = set()
        self.selected_sticker_ids: set[int] = set()
        #: 最近选择的块 / 贴纸（逻辑状态面板用）
        self.last_selected_cubie: int | None = None
        self.last_selected_sticker: int | None = None
        self._select_progress = 0.0
        self._block_vertex_offset = np.zeros((len(BLOCK_SLOTS) * VERTICES_PER_BOX, 3))
        self._sticker_vertex_offset = np.zeros((len(STICKER_SLOTS) * VERTICES_PER_BOX, 3))
        self._select_timer = QTimer(self)
        self._select_timer.setInterval(FRAME_MS)
        self._select_timer.timeout.connect(self._tick_selection)

        # 整体对称操作动画（24 纯空间旋转 / 24 镜像）
        self._symmetry: _SymmetryAnim | None = None
        self._sym_progress = 0.0
        self._sym_timer = QTimer(self)
        self._sym_timer.setInterval(FRAME_MS)
        self._sym_timer.timeout.connect(self._tick_symmetry)

        # 视角 / 缩放动画
        self._camera_anim: _CameraAnim | None = None
        self._camera_timer = QTimer(self)
        self._camera_timer.setInterval(FRAME_MS)
        self._camera_timer.timeout.connect(self._tick_camera)

        self._mvp = None
        self._dragging = False
        self._last_mouse = None
        self._press_pos = None

        # uniform 位置缓存（-1 表示还没查）
        self._u_light = -1
        self._u_camera = -1
        self._u_opacity = -1
        self._u_spec_strength = -1
        self._u_shininess = -1
        self._u_rim_strength = -1
        self._u_grain_strength = -1
        self._u_sticker_half = -1
        self._u_sticker_radius = -1

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # 卡片在画布缩到 50% 时要有足够小的下限
        self.setMinimumSize(120, 100)
        #: 空间刚创建时的完整视图状态，reset_space() 用它整体恢复
        self._initial_state: ViewState | None = None

    # ================================================================== 初始化
    def initializeGL(self) -> None:
        ctx = self.context()
        try:
            self._gl = ctx.functions()
        except Exception:
            self._gl = None
        if self._gl is None:
            self._gl = QOpenGLFunctions(ctx)

        fmt = ctx.format()
        print(
            f"[GL] {fmt.majorVersion()}.{fmt.minorVersion()} "
            f"profile={fmt.profile()} depth={fmt.depthBufferSize()}"
        )

        gl = self._gl
        gl.glClearColor(*self._background)
        gl.glEnable(GL_DEPTH_TEST)
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        gl.glEnable(GL_LINE_SMOOTH)
        gl.glEnable(GL_MULTISAMPLE)

        self._line_program = self._make_program(VERTEX_SRC, FRAGMENT_SRC)
        self._solid_program = self._make_program(SOLID_VERTEX_SRC, SOLID_FRAGMENT_SRC)
        self._background_program = self._make_program(
            BACKGROUND_VERTEX_SRC, BACKGROUND_FRAGMENT_SRC
        )
        self._background_vao = QOpenGLVertexArrayObject(self)
        if not self._background_vao.create():
            self._background_vao = None
        self._shadow_program = self._make_program(
            SHADOW_VERTEX_SRC, SHADOW_FRAGMENT_SRC
        )
        self._shadow_vao = QOpenGLVertexArrayObject(self)
        if not self._shadow_vao.create():
            self._shadow_vao = None
        self._post_program = self._make_program(
            POST_VERTEX_SRC, POST_FRAGMENT_SRC
        )
        self._post_vao = QOpenGLVertexArrayObject(self)
        if not self._post_vao.create():
            self._post_vao = None

        for name, builder in LAYER_BUILDERS.items():
            if name == "block_slots" and self._block_slot_indices is not None:
                data = build_block_slots(self._block_slot_indices).array()
            else:
                data = builder().array()
            self._upload_vertices(name, data)

        if self._solid_program is not None:
            self._block_base = build_blocks(alpha=1.0)
            self._sticker_base = build_stickers(self._sticker_colors)
            self._upload_solid("blocks", self._block_base)
            self._upload_solid("stickers", self._sticker_base)
            # 控件隐藏时设置的静态预览（中途角度 / 选中偏移）在这里补一次
            self._refresh_geometry()

    def _make_program(self, vs: str, fs: str) -> QOpenGLShaderProgram | None:
        program = QOpenGLShaderProgram(self)
        ok = program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs)
        ok = ok and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs)
        ok = ok and program.link()
        if not ok:
            print("[GL] 着色器编译/链接失败：\n" + program.log())
            return None
        return program

    def _create_buffer(self, data: np.ndarray) -> tuple[QOpenGLVertexArrayObject, QOpenGLBuffer, int] | None:
        if data.size == 0:
            return None
        vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        vbo.create()
        vbo.bind()
        raw = data.tobytes()
        try:
            vbo.allocate(raw, data.nbytes)
        except TypeError:
            vbo.allocate(data.nbytes)
            vbo.write(0, raw, data.nbytes)

        vao = QOpenGLVertexArrayObject(self)
        vao.create()
        vao.bind()
        vbo.release()
        return vao, vbo, data.size

    def _upload_vertices(self, name: str, data: np.ndarray) -> None:
        old = self._line_layers.pop(name, None)
        if old is not None:
            try:
                old[0].destroy()
                old[1].destroy()
            except RuntimeError:
                pass
        created = self._create_buffer(data)
        if created is None or self._line_program is None:
            return
        vao, vbo, _size = created
        vao.bind()
        vbo.bind()
        self._line_program.bind()
        self._line_program.enableAttributeArray(0)
        self._line_program.setAttributeBuffer(0, GL_FLOAT, 0, 3, BYTES_PER_VERTEX)
        self._line_program.enableAttributeArray(1)
        self._line_program.setAttributeBuffer(1, GL_FLOAT, 3 * 4, 4, BYTES_PER_VERTEX)
        self._line_program.release()
        vbo.release()
        vao.release()
        self._line_layers[name] = (vao, vbo, data.size // 7)

    def _upload_solid(self, name: str, data: np.ndarray) -> None:
        created = self._create_buffer(data)
        if created is None or self._solid_program is None:
            return
        vao, vbo, _size = created
        vao.bind()
        vbo.bind()
        self._solid_program.bind()
        self._solid_program.enableAttributeArray(0)
        self._solid_program.setAttributeBuffer(0, GL_FLOAT, 0, 3, BYTES_PER_SOLID_VERTEX)
        self._solid_program.enableAttributeArray(1)
        self._solid_program.setAttributeBuffer(1, GL_FLOAT, 3 * 4, 3, BYTES_PER_SOLID_VERTEX)
        self._solid_program.enableAttributeArray(2)
        self._solid_program.setAttributeBuffer(2, GL_FLOAT, 6 * 4, 4, BYTES_PER_SOLID_VERTEX)
        self._solid_program.enableAttributeArray(3)
        self._solid_program.setAttributeBuffer(3, GL_FLOAT, 10 * 4, 2, BYTES_PER_SOLID_VERTEX)
        self._solid_program.release()
        vbo.release()
        vao.release()
        if name == "blocks":
            self._block_vao = (vao, vbo, data.size // FLOATS_PER_SOLID_VERTEX)
        else:
            self._sticker_vao = (vao, vbo, data.size // FLOATS_PER_SOLID_VERTEX)

    def _write_solid(self, name: str, data: np.ndarray | None) -> None:
        """把新顶点写进已有的 VBO（不重建 VAO，动画每帧调用）。"""
        target = self._block_vao if name == "blocks" else self._sticker_vao
        if target is None or data is None:
            return
        _vao, vbo, _count = target
        raw = data.tobytes()
        vbo.bind()
        try:
            vbo.write(0, raw, data.nbytes)
        except TypeError:
            vbo.allocate(raw, data.nbytes)
        vbo.release()

    # ================================================================== 旋转
    def turn(self, move: Move, duration: float | None = None) -> None:
        """排入一次旋转；动画会依次播放。整体操作动画期间忽略。"""
        if self._symmetry is not None or self._block_twist is not None:
            return
        self._queue.append((move, duration))
        if self._turn is None:
            self._start_next_turn()

    def scramble(self, count: int = 20) -> None:
        """随机打乱：清掉积压的队列，换成 20 步快速旋转。"""
        self.scrambleStarted.emit()
        self._queue.clear()
        for move in random_moves(count):
            self.turn(move, 0.09)

    def scramble_instant(self, count: int = 20) -> list[Move]:
        """随机打乱并立即落定，不播放旋转动画。"""
        self.scrambleStarted.emit()
        self.stop_animations()
        moves = random_moves(count)
        for move in moves:
            self.apply_instant(move)
        return moves

    def reset_cube(self) -> None:
        """立即复原到还原态（不播放动画）。"""
        self._queue.clear()
        self._turn = None
        self._turn_angle = 0.0
        self._timer.stop()
        self._block_twist = None
        self._twist_angle = 0.0
        self._twist_distance = 0.0
        self._twist_progress = 0.0
        self._twist_timer.stop()
        self._symmetry = None
        self._symmetry_axis = None
        self._sym_progress = 0.0
        self._sym_timer.stop()
        self.selected_cubies.clear()
        self.selected_sticker_ids.clear()
        self.last_selected_cubie = None
        self.last_selected_sticker = None
        self._select_progress = 0.0
        self._block_at_slot = list(range(len(BLOCK_SLOTS)))
        self._sticker_ids = list(range(len(STICKER_SLOTS)))
        self._rebuild_offsets()
        self._sticker_colors = solved_sticker_colors()
        self._timeline.reset(self._snapshot())
        self._sticker_base = build_stickers(self._sticker_colors)
        self._block_base = build_blocks(alpha=1.0)
        self._refresh_geometry()
        self.selectionChanged.emit()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.resetPerformed.emit()
        self.update()

    def capture_initial_state(self) -> None:
        """记录空间刚创建时的完整状态，供 reset_space() 使用。"""
        self._initial_state = self.capture_state()

    def reset_space(self) -> None:
        """回到空间刚创建时的状态：魔方、图层、实体、视角、缩放一起恢复。"""
        if self._initial_state is None:
            # 兼容没有显式记录初始状态的旧视图
            self.reset_cube()
            self.reset_view()
            return
        # 叠加文本属于画面注释，reset 不删除，只有 text clear 才清除。
        texts = list(self._texts)
        self.restore_state(self._initial_state)
        self._texts = texts
        self.update()
        self.resetPerformed.emit()

    def apply_instant(self, move: Move) -> None:
        """不播动画，直接落定一次旋转（截图/调试用）。"""
        self._commit_move(move)
        self._sticker_base = build_stickers(self._sticker_colors)
        self._refresh_geometry()
        self.selectionChanged.emit()
        self.cubeChanged.emit()
        self.update()

    def _commit_move(self, move: Move) -> None:
        """颜色、贴纸身份、块身份一起按置换搬走，并记入旋转记录。"""
        dest = sticker_destinations(move)
        self._sticker_colors = permute(self._sticker_colors, dest)
        self._sticker_ids = permute(self._sticker_ids, dest)
        self._block_at_slot = permute(self._block_at_slot, block_destinations(move))
        self._rebuild_offsets()
        if self.record_enabled:
            self._timeline.add_move(move, self._snapshot())
            self.historyChanged.emit()

    def sticker_colors(self) -> list[Color | None]:
        """当前 54 个槽位上的颜色（副本），展开图用。"""
        return list(self._sticker_colors)

    def set_sticker_colors(self, colors) -> None:
        """整盘替换颜色（把展开图的配色加载到魔方）。"""
        if len(colors) != len(STICKER_SLOTS):
            raise ValueError("需要 54 个贴纸颜色")
        self.stop_animations()
        self._sticker_colors = list(colors)
        self._sticker_base = build_stickers(self._sticker_colors)
        # 直接改配色不是旋转出来的状态：块 / 贴纸身份和选择一起复位
        self._block_at_slot = list(range(len(BLOCK_SLOTS)))
        self._sticker_ids = list(range(len(STICKER_SLOTS)))
        self.selected_cubies.clear()
        self.selected_sticker_ids.clear()
        self.last_selected_cubie = None
        self.last_selected_sticker = None
        self._select_progress = 0.0
        self._timeline.reset(self._snapshot())
        self._rebuild_offsets()
        self._refresh_geometry()
        self.selectionChanged.emit()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()

    def refresh_colors(self) -> None:
        """配色方案切换后重建贴纸与调试图层（不改变魔方状态）。"""
        self._sticker_base = build_stickers(self._sticker_colors)
        if self._gl is None or self._solid_program is None:
            self.update()
            return
        try:
            self.makeCurrent()
        except RuntimeError:
            self.update()
            return
        try:
            if self._line_program is not None:
                for name, builder in LAYER_BUILDERS.items():
                    old = self._line_layers.pop(name, None)
                    if old is not None:
                        old[0].destroy()
                        old[1].destroy()
                    self._upload_vertices(name, builder().array())
            old = self._sticker_vao
            if old is not None:
                old[0].destroy()
                old[1].destroy()
                self._sticker_vao = None
            self._upload_solid("stickers", self._sticker_base)
            self._refresh_geometry()
        finally:
            self.doneCurrent()
        self.update()

    def _start_next_turn(self) -> None:
        if not self._queue:
            return
        move, duration = self._queue.pop(0)
        if duration is None:
            duration = TURN_SECONDS * (2.0 if move.turns == 2 else 1.0)
        duration = duration / self._speed
        self._turn = _Turn(move, time.monotonic(), duration)
        self._timer.start()

    def _tick(self) -> None:
        turn = self._turn
        if turn is None:
            self._timer.stop()
            return
        progress = (time.monotonic() - turn.start) / max(turn.duration, 1e-3)
        if progress >= 1.0:
            self._finish_turn(turn)
            return
        eased = progress * progress * (3.0 - 2.0 * progress)  # 平滑起步、平滑停下
        self._turn_angle = turn.move.angle * eased
        self._refresh_geometry()
        self.update()

    def _finish_turn(self, turn: _Turn) -> None:
        """动画结束：颜色和块/贴纸身份落到新槽位，接着播下一步。"""
        self._commit_move(turn.move)
        self._sticker_base = build_stickers(self._sticker_colors)
        self._turn = None
        self._turn_angle = 0.0
        self._refresh_geometry()
        self.selectionChanged.emit()
        self.cubeChanged.emit()
        if self._queue:
            self._start_next_turn()
        else:
            self._timer.stop()
        self.update()
        self.turnFinished.emit()

    # ================================================================== 块翻转 / 旋转
    def twist_corner(self, slot: int, turns: int = 1) -> bool:
        """播放一次角块原地 120° 旋转；成功开始返回 True。"""
        if not 0 <= slot < len(CORNER_SLOTS):
            return False
        if turns not in (1, -1):
            return False
        return self._start_twist(
            BlockKind.CORNER, slot, TWIST_ANGLE * turns
        )

    def flip_edge(self, slot: int) -> bool:
        """播放一次棱块原地 180° 翻转；成功开始返回 True。"""
        if not 0 <= slot < len(EDGE_SLOTS):
            return False
        return self._start_twist(BlockKind.EDGE, slot, FLIP_ANGLE)

    def flip_block(self, block_index: int, turns: int = 1) -> bool:
        """按块身份翻转：先找到它当前所在的槽位，再播放动画。

        棱块固定 180° 翻转；角块按 ``turns`` 旋转 120°，
        1 为顺时针、-1 为逆时针。
        """
        if not 0 <= block_index < len(BLOCK_SLOTS):
            return False
        home = BLOCK_SLOTS[block_index]
        if home.kind is BlockKind.CENTER:
            return False
        slot_index = next(
            (
                index
                for index, block in enumerate(self._block_at_slot)
                if block == block_index
            ),
            None,
        )
        if slot_index is None:
            return False
        if home.kind is BlockKind.EDGE:
            return self.flip_edge(slot_index - EDGE_BASE)
        return self.twist_corner(slot_index - CORNER_BASE, turns)

    def _start_twist(self, kind: BlockKind, slot: int, angle: float) -> bool:
        if self.busy:
            return False
        axis = (
            corner_axis(slot)
            if kind is BlockKind.CORNER
            else edge_axis(slot)
        )
        self._block_twist = _BlockTwist(
            kind=kind,
            slot=slot,
            angle=angle,
            axis=axis,
            start=time.monotonic(),
            duration=BLOCK_TWIST_SECONDS / self._speed,
        )
        self._twist_angle = 0.0
        self._twist_distance = 0.0
        self._twist_progress = 0.0
        self._twist_timer.start()
        return True

    def _tick_twist(self) -> None:
        twist = self._block_twist
        if twist is None:
            self._twist_timer.stop()
            return
        progress = (time.monotonic() - twist.start) / max(
            twist.duration, 1e-3
        )
        if progress >= 1.0:
            self._finish_block_twist(twist)
            return
        if progress < _TWIST_OUT_END:
            # 第一阶段：先向外移动，直到块和槽位完全不重叠。
            local = progress / _TWIST_OUT_END
            eased = local * local * (3.0 - 2.0 * local)
            distance = CLEAR_DISTANCE * eased
            angle = 0.0
        elif progress < _TWIST_ROTATE_END:
            # 第二阶段：停在槽位外侧旋转到目标角度。
            local = (progress - _TWIST_OUT_END) / (
                _TWIST_ROTATE_END - _TWIST_OUT_END
            )
            eased = local * local * (3.0 - 2.0 * local)
            distance = CLEAR_DISTANCE
            angle = twist.angle * eased
        else:
            # 第三阶段：旋转完成后回到槽位。
            local = (progress - _TWIST_ROTATE_END) / (
                1.0 - _TWIST_ROTATE_END
            )
            eased = local * local * (3.0 - 2.0 * local)
            distance = CLEAR_DISTANCE * (1.0 - eased)
            angle = twist.angle
        self._twist_progress = progress
        self._twist_angle = angle
        self._twist_distance = distance
        self._refresh_geometry()
        self.update()

    def _finish_block_twist(self, twist: _BlockTwist) -> None:
        """动画结束：把贴纸翻转 / 三循环提交到固定槽位。"""
        self._twist_timer.stop()
        self._block_twist = None
        self._twist_angle = 0.0
        self._twist_distance = 0.0
        self._twist_progress = 0.0
        if twist.kind is BlockKind.CORNER:
            turns = 1 if twist.angle >= 0 else -1
            colors, sticker_ids = apply_twist(
                self._sticker_colors,
                self._sticker_ids,
                twist.slot,
                turns,
            )
        else:
            colors, sticker_ids = apply_flip(
                self._sticker_colors,
                self._sticker_ids,
                twist.slot,
            )
        self._sticker_colors = colors
        self._sticker_ids = sticker_ids
        self._sticker_base = build_stickers(self._sticker_colors)
        self._refresh_geometry()
        self.cubeChanged.emit()
        self.blockTwistFinished.emit()
        self.update()

    # ================================================================== 选择
    def clear_selection(self, snap: bool = False) -> None:
        """取消所有选择（右键 / 按钮）；snap=True 时直接回位。"""
        if not self.selected_cubies and not self.selected_sticker_ids:
            return
        self.selected_cubies.clear()
        self.selected_sticker_ids.clear()
        self.last_selected_cubie = None
        self.last_selected_sticker = None
        self._on_selection_changed()
        if snap:
            self._snap_selection()

    def add_sticker(self, slot: int) -> None:
        """选中槽位 slot 上的那张贴纸（按贴纸身份记录）。"""
        if not 0 <= slot < len(STICKER_SLOTS):
            return
        sticker_id = self._sticker_ids[slot]
        if sticker_id in self.selected_sticker_ids:
            return
        self.selected_sticker_ids.add(sticker_id)
        self.last_selected_sticker = sticker_id
        self._on_selection_changed()

    def remove_sticker(self, slot: int) -> None:
        if not 0 <= slot < len(STICKER_SLOTS):
            return
        sticker_id = self._sticker_ids[slot]
        if sticker_id in self.selected_sticker_ids:
            self.selected_sticker_ids.discard(sticker_id)
            if self.last_selected_sticker == sticker_id:
                self.last_selected_sticker = None
            self._on_selection_changed()

    def selected_sticker_slots(self) -> list[int]:
        """选中的贴纸现在占着哪些槽位（展开图画选择框用）。"""
        return [
            slot
            for slot, sticker_id in enumerate(self._sticker_ids)
            if sticker_id in self.selected_sticker_ids
        ]

    def _on_selection_changed(self) -> None:
        self._rebuild_offsets()
        self._select_timer.start()
        self.selectionChanged.emit()

    def _snap_selection(self) -> None:
        """直接停在选择的最终偏移，不做渐变动画。"""
        self._select_timer.stop()
        self._select_progress = (
            1.0
            if (self.selected_cubies or self.selected_sticker_ids)
            else 0.0
        )
        self._refresh_geometry()
        # 脚本 select 没有渐变动画；这里必须主动重绘，
        # 否则画面会停在旧样子，直到下一次旋转或交互才更新。
        self.update()

    def _rebuild_offsets(self) -> None:
        """每个块槽位 / 每张贴纸槽位的平移向量（选中的块/贴纸才平移）。"""
        block_offsets = np.zeros((len(BLOCK_SLOTS), 3))
        for slot_index, slot in enumerate(BLOCK_SLOTS):
            if self._block_at_slot[slot_index] not in self.selected_cubies:
                continue
            direction = np.array(slot.coord, dtype=float)
            length = np.linalg.norm(direction)
            if length > 0:
                block_offsets[slot_index] = (
                    direction / length * self.selection_offset
                )
        sticker_offsets = np.zeros((len(STICKER_SLOTS), 3))
        for j, slot in enumerate(STICKER_SLOTS):
            sticker_offsets[j] = block_offsets[_BLOCK_INDEX[slot.owner]]
            if self._sticker_ids[j] in self.selected_sticker_ids:
                sticker_offsets[j] += np.array(slot.normal, dtype=float) * STICKER_OUT
        self._block_vertex_offset = np.repeat(block_offsets, VERTICES_PER_BOX, axis=0)
        self._sticker_vertex_offset = np.repeat(sticker_offsets, VERTICES_PER_BOX, axis=0)

    def _tick_selection(self) -> None:
        target = 1.0 if (self.selected_cubies or self.selected_sticker_ids) else 0.0
        self._select_progress += (target - self._select_progress) * 0.35
        if abs(target - self._select_progress) < 0.01:
            self._select_progress = target
            self._select_timer.stop()
        self._refresh_geometry()
        self.update()

    # ================================================================== 对称操作
    def apply_symmetry(self, symmetry: Symmetry) -> bool:
        """播放一次整体旋转 / 镜像操作；真正开始播放时返回 True。"""
        if symmetry.kind == "rotation" and symmetry.angle == 0:
            return False
        if (
            self._symmetry is not None
            or self._turn is not None
            or self._block_twist is not None
            or self._queue
        ):
            return False
        duration = (
            SYMMETRY_ROTATION_SECONDS
            if symmetry.kind == "rotation"
            else SYMMETRY_MIRROR_SECONDS
        )
        duration = duration / self._speed
        self._symmetry = _SymmetryAnim(symmetry, time.monotonic(), duration)
        # 纯平面镜像和原点反演没有旋转轴；其余操作把轴画出来。
        if SHOW_SYMMETRY_AXIS and symmetry.axis is not None and (
            symmetry.kind == "rotation"
            or symmetry.group in ("轴转 + 镜像", "对角线转 + 镜像")
        ):
            self._symmetry_axis = tuple(float(x) for x in symmetry.axis)
        else:
            self._symmetry_axis = None
        self._sym_timer.start()
        return True

    def apply_symmetry_instant(self, symmetry: Symmetry) -> None:
        """立即按对称操作搬运颜色、贴纸和块身份，不播放动画。"""
        self.stop_animations()
        dest = symmetry_sticker_destinations(symmetry)
        self._sticker_colors = permute(self._sticker_colors, dest)
        self._sticker_ids = permute(self._sticker_ids, dest)
        self._block_at_slot = permute(
            self._block_at_slot, symmetry_block_destinations(symmetry)
        )
        self._rebuild_offsets()
        self._sticker_base = build_stickers(self._sticker_colors)
        self._timeline.reset(self._snapshot())
        self._refresh_geometry()
        self._on_selection_changed()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()

    def _tick_symmetry(self) -> None:
        anim = self._symmetry
        if anim is None:
            self._sym_timer.stop()
            return
        progress = (time.monotonic() - anim.start) / max(anim.duration, 1e-3)
        if progress >= 1.0:
            self._finish_symmetry(anim)
            return
        self._sym_progress = progress * progress * (3.0 - 2.0 * progress)
        self._refresh_geometry()
        self.update()

    def _finish_symmetry(self, anim: _SymmetryAnim) -> None:
        """把颜色、贴纸身份、块身份按对称矩阵整体搬运。"""
        symmetry = anim.symmetry
        dest = symmetry_sticker_destinations(symmetry)
        self._sticker_colors = permute(self._sticker_colors, dest)
        self._sticker_ids = permute(self._sticker_ids, dest)
        self._block_at_slot = permute(
            self._block_at_slot, symmetry_block_destinations(symmetry)
        )
        self._rebuild_offsets()
        self._sticker_base = build_stickers(self._sticker_colors)
        self._symmetry = None
        self._symmetry_axis = None
        self._sym_progress = 0.0
        self._sym_timer.stop()
        self._timeline.reset(self._snapshot())
        self._refresh_geometry()
        self.selectionChanged.emit()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()
        self.symmetryFinished.emit()

    # ================================================================== 视角动画
    def animate_camera(
        self,
        yaw: float | None = None,
        pitch: float | None = None,
        distance: float | None = None,
        seconds: float = 0.0,
    ) -> bool:
        """平滑移动视角 / 缩放；``None`` 表示该分量保持不变。

        返回 True 表示正在播放动画，False 表示已经瞬间到位。
        """
        self._cancel_camera_animation(emit=False)
        camera = self.camera
        target_yaw = camera.yaw if yaw is None else float(yaw) % 360.0
        target_pitch = camera.pitch if pitch is None else float(pitch)
        target_pitch = max(-89.0, min(89.0, target_pitch))
        target_distance = camera.distance if distance is None else float(distance)
        target_distance = max(
            camera.min_distance, min(camera.max_distance, target_distance)
        )

        if seconds <= 0:
            camera.yaw = target_yaw
            camera.pitch = target_pitch
            camera.distance = target_distance
            self.update()
            return False

        # 顺时针 / 逆时针走近路
        delta = ((target_yaw - camera.yaw + 180.0) % 360.0) - 180.0
        self._camera_anim = _CameraAnim(
            camera.yaw,
            camera.pitch,
            camera.distance,
            camera.yaw + delta,
            target_pitch,
            target_distance,
            time.monotonic(),
            max(0.01, float(seconds) / self._speed),
        )
        self._camera_timer.start()
        return True

    def animate_orbit(
        self, dyaw: float, dpitch: float, seconds: float = 0.0
    ) -> bool:
        """相对当前视角旋转，返回是否有动画。"""
        return self.animate_camera(
            self.camera.yaw + float(dyaw),
            self.camera.pitch + float(dpitch),
            None,
            seconds,
        )

    def animate_zoom(self, factor: float, seconds: float = 0.0) -> bool:
        """按倍率缩放：2 = 放大两倍，0.5 = 缩小一半。"""
        factor = max(1e-6, float(factor))
        return self.animate_camera(
            None, None, self.camera.distance / factor, seconds
        )

    def animate_reset_view(self, seconds: float = 0.0) -> bool:
        """平滑回到标准视角。"""
        return self.animate_camera(
            STANDARD_YAW, STANDARD_PITCH, STANDARD_DISTANCE, seconds
        )

    def _tick_camera(self) -> None:
        anim = self._camera_anim
        if anim is None:
            self._camera_timer.stop()
            return
        progress = (time.monotonic() - anim.start) / max(anim.duration, 1e-3)
        if progress >= 1.0:
            self.camera.yaw = anim.target_yaw % 360.0
            self.camera.pitch = anim.target_pitch
            self.camera.distance = anim.target_distance
            self._camera_anim = None
            self._camera_timer.stop()
            self.update()
            self.cameraFinished.emit()
            return
        eased = progress * progress * (3.0 - 2.0 * progress)
        self.camera.yaw = (
            anim.start_yaw + (anim.target_yaw - anim.start_yaw) * eased
        ) % 360.0
        self.camera.pitch = anim.start_pitch + (
            anim.target_pitch - anim.start_pitch
        ) * eased
        self.camera.distance = anim.start_distance + (
            anim.target_distance - anim.start_distance
        ) * eased
        self.update()

    def _cancel_camera_animation(self, emit: bool = True) -> None:
        """停止视角动画；``emit`` 为 True 时通知等待中的脚本继续。"""
        if self._camera_anim is None:
            return
        self._camera_anim = None
        self._camera_timer.stop()
        if emit:
            self.cameraFinished.emit()

    # ================================================================== 几何合成
    def _refresh_geometry(self) -> None:
        """底稿 + 选择平移 + 旋转动画 -> 上传顶点。"""
        if self._sticker_base is None or self._block_base is None:
            return
        sticker_data = self._sticker_base.copy()
        block_data = self._block_base.copy()

        progress = self._select_progress
        if progress > 0.001:
            sticker_data.reshape(-1, FLOATS_PER_SOLID_VERTEX)[:, 0:3] += self._sticker_vertex_offset * progress
            block_data.reshape(-1, FLOATS_PER_SOLID_VERTEX)[:, 0:3] += self._block_vertex_offset * progress

        if self._turn is not None and abs(self._turn_angle) > 1e-6:
            move = self._turn.move
            _rotate_rows(
                sticker_data, _box_rows(stickers_in_layer(move)), move.axis, self._turn_angle
            )
            _rotate_rows(
                block_data, _box_rows(blocks_in_layer(move)), move.axis, self._turn_angle
            )

        self._apply_block_twist_geometry(block_data, sticker_data)

        if self._symmetry is not None and self._sym_progress > 1e-6:
            matrix = np.array(
                transform_matrix_at(self._symmetry.symmetry, self._sym_progress),
                dtype=np.float32,
            )
            for data in (sticker_data, block_data):
                view = data.reshape(-1, FLOATS_PER_SOLID_VERTEX)
                view[:, 0:3] = view[:, 0:3] @ matrix.T
                view[:, 3:6] = view[:, 3:6] @ matrix.T

        # 录屏抓帧会 makeCurrent / doneCurrent；如果这里没有当前上下文，
        # VBO 写入会被丢掉，画面就停在旧状态。写入前确保上下文正确。
        made_current = False
        if self._gl is not None:
            try:
                if QOpenGLContext.currentContext() is not self.context():
                    self.makeCurrent()
                    made_current = True
            except RuntimeError:
                pass
        try:
            self._write_solid("stickers", sticker_data)
            self._write_solid("blocks", block_data)
        finally:
            if made_current:
                self.doneCurrent()

    def _apply_block_twist_geometry(self, block_data, sticker_data) -> None:
        """把正在翻转 / 旋转的块和它的贴纸移出并绕块轴旋转。"""
        twist = self._block_twist
        if twist is None:
            return
        if abs(self._twist_angle) < 1e-6 and abs(self._twist_distance) < 1e-6:
            return
        axis = np.asarray(twist.axis, dtype=np.float32)
        offset = axis * float(self._twist_distance)
        angle = float(self._twist_angle)
        base = (
            CORNER_BASE
            if twist.kind is BlockKind.CORNER
            else EDGE_BASE
        )
        block_index = base + twist.slot
        sticker_slots = list(stickers_of_block(twist.kind, twist.slot))
        for data, indices in (
            (block_data, [block_index]),
            (sticker_data, sticker_slots),
        ):
            rows = _box_rows(indices)
            view = data.reshape(-1, FLOATS_PER_SOLID_VERTEX)
            positions = view[rows, 0:3].copy() + offset
            normals = view[rows, 3:6].copy()
            view[rows, 0:3] = _rotate_vectors_axis(
                positions, axis, angle
            )
            view[rows, 3:6] = _rotate_vectors_axis(
                normals, axis, angle
            )

    # ================================================================== 拾取
    def _screen_ray(self, x: float, y: float):
        """屏幕坐标 -> (起点, 单位方向)。"""
        if self._mvp is None:
            return None
        result = self._mvp.inverted()
        inverse, ok = result if isinstance(result, tuple) else (result, True)
        if not ok:
            return None
        w = max(1, self.width())
        h = max(1, self.height())
        ndc_x = 2.0 * x / w - 1.0
        ndc_y = 1.0 - 2.0 * y / h
        near = inverse.map(QVector4D(ndc_x, ndc_y, -1.0, 1.0))
        far = inverse.map(QVector4D(ndc_x, ndc_y, 1.0, 1.0))
        if abs(near.w()) < 1e-9 or abs(far.w()) < 1e-9:
            return None
        origin = np.array([near.x(), near.y(), near.z()]) / near.w()
        target = np.array([far.x(), far.y(), far.z()]) / far.w()
        direction = target - origin
        length = np.linalg.norm(direction)
        if length < 1e-9:
            return None
        return origin, direction / length

    def _pick(self, x: float, y: float):
        """射线拾取：返回 (块下标, 贴纸下标或 None, 命中点)；没打中返回 None。"""
        ray = self._screen_ray(x, y)
        if ray is None:
            return None
        origin, direction = ray
        half = BLOCK_SIZE / 2.0
        progress = self._select_progress

        best_index, best_t = None, float("inf")
        best_axis, best_sign = 0, 1
        for i, slot in enumerate(BLOCK_SLOTS):
            if self._block_at_slot[i] in self.hidden_cubies:
                continue
            center = np.array(slot.coord, dtype=float)
            center = center + self._block_vertex_offset[i * VERTICES_PER_BOX] * progress
            hit = _ray_box(origin, direction, center, half)
            if hit is not None and hit[0] < best_t:
                best_index, best_t = i, hit[0]
                best_axis, best_sign = hit[1], hit[2]
        if best_index is None:
            return None

        point = origin + direction * best_t
        # 射线进入块的那一面就是点到的那一面
        axis = best_axis
        normal = [0, 0, 0]
        normal[axis] = float(best_sign)

        sticker_id = None
        for j, slot in enumerate(STICKER_SLOTS):
            if _BLOCK_INDEX[slot.owner] != best_index or tuple(slot.normal) != tuple(normal):
                continue
            center = np.array(slot.coord, dtype=float)
            center = center + self._sticker_vertex_offset[j * VERTICES_PER_BOX] * progress
            p, q = (axis + 1) % 3, (axis + 2) % 3
            edge = STICKER_SIZE / 2.0
            if abs(point[p] - center[p]) <= edge and abs(point[q] - center[q]) <= edge:
                sticker_id = self._sticker_ids[j]
                if sticker_id in self.hidden_stickers:
                    sticker_id = None
            break

        return self._block_at_slot[best_index], sticker_id, point

    def _handle_click(self, position) -> None:
        """左键单击：先选块，块已选中后再点它的贴纸就选贴纸。"""
        if not self.selection_enabled:
            return
        if (
            self._turn is not None
            or self._block_twist is not None
            or self._queue
        ):
            return
        hit = self._pick(position.x(), position.y())
        if hit is None:
            return
        cubie_id, sticker_id, _point = hit
        if cubie_id in self.selected_cubies:
            if sticker_id is None or sticker_id in self.selected_sticker_ids:
                return
            self.selected_sticker_ids.add(sticker_id)
            self.last_selected_sticker = sticker_id
        else:
            self.selected_cubies.add(cubie_id)
            self.last_selected_cubie = cubie_id
        self._on_selection_changed()

    # ================================================================== 绘制
    def _render_scene(self) -> bool:
        """把场景画进场景 FBO（或默认 FBO）；返回是否用了场景 FBO。"""
        if self._gl is None:
            return False
        gl = self._gl
        # QPainter 在上一帧末尾改过 GL 状态（包括关掉深度测试），
        # 所以每帧都要重新设置，否则深度测试会失效、块完全不遮挡。
        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthMask(1)
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        w = max(1, self.width())
        h = max(1, self.height())
        dpr = self.devicePixelRatioF()
        use_post = self._ensure_scene_fbo(w, h, dpr)
        if use_post:
            self._scene_fbo.bind()
            gl.glViewport(
                0, 0, self._scene_fbo.width(), self._scene_fbo.height()
            )
        else:
            gl.glViewport(0, 0, int(w * dpr), int(h * dpr))

        gl.glClearColor(*self._background)
        gl.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)

        self._paint_background(gl, w, h)
        self._mvp = self.camera.mvp(w / h)
        self._paint_shadow(gl)

        if self.show_cube:
            self._paint_cube()
        self._paint_lines()
        return use_post

    def paintGL(self) -> None:
        use_post = self._render_scene()
        if self._gl is None:
            return
        gl = self._gl
        w = max(1, self.width())
        h = max(1, self.height())
        dpr = self.devicePixelRatioF()
        if use_post and self._scene_fbo is not None:
            gl.glBindFramebuffer(
                GL_FRAMEBUFFER, self.defaultFramebufferObject()
            )
            gl.glViewport(0, 0, int(w * dpr), int(h * dpr))
            self._paint_post(gl, self._scene_fbo)
        self._draw_overlay()

    def grab_hires_framebuffer(self) -> QImage | None:
        """录屏用：立即重绘并返回 2x 场景缓冲。

        场景 FBO 不含 QPainter 叠加文字；打开坐标轴 / 面槽位等调试文字时
        返回 None，让调用方退回普通 ``grabFramebuffer``。
        """
        if self._gl is None:
            return None
        if (
            self.visible_layers.get("axes")
            or self.visible_layers.get("face_slots")
            or self._preview_curves
            or self._preview_message
        ):
            return None
        try:
            self.makeCurrent()
        except RuntimeError:
            return None
        try:
            if not self._render_scene():
                return None
            fbo = self._scene_fbo
            if fbo is None:
                return None
            self._gl.glFinish()
            image = fbo.toImage()
        except Exception:
            return None
        finally:
            self.doneCurrent()
        if image.isNull():
            return None
        if self._texts or self._symmetry_axis is not None:
            # 文本和旋转轴是 QPainter 叠加层，场景缓冲里没有；
            # 按同样的 2x 比例画上去，避免录屏退回低分辨率、画面变小。
            painter = QPainter(image)
            painter.setRenderHint(
                QPainter.RenderHint.TextAntialiasing, True
            )
            scale = image.width() / max(1, self.width())
            self._draw_symmetry_axis(painter, scale)
            self._paint_space_texts(painter, scale)
            painter.end()
        return image

    def _ensure_scene_fbo(self, width: int, height: int, dpr: float) -> bool:
        """2x 分辨率的场景缓冲；不可用时退回直接渲染。"""
        if (
            self._post_program is None
            or self._post_vao is None
            or self._post_failed
        ):
            return False
        longest = max(1.0, width * dpr, height * dpr)
        scale = min(2.0, 4096.0 / longest)
        pixels = (
            max(1, int(width * dpr * scale)),
            max(1, int(height * dpr * scale)),
        )
        if self._scene_fbo is not None and self._fbo_pixels == pixels:
            return True
        self._scene_fbo = None
        try:
            fmt = QOpenGLFramebufferObjectFormat()
            fmt.setAttachment(QOpenGLFramebufferObject.Attachment.Depth)
            fmt.setInternalTextureFormat(GL_RGBA8)
            fbo = QOpenGLFramebufferObject(pixels[0], pixels[1], fmt)
        except Exception:
            self._post_failed = True
            return False
        if not fbo.isValid():
            self._post_failed = True
            return False
        self._scene_fbo = fbo
        self._fbo_pixels = pixels
        return True

    def _paint_post(self, gl, fbo) -> None:
        program = self._post_program
        vao = self._post_vao
        if program is None or vao is None:
            return
        gl.glDisable(GL_DEPTH_TEST)
        gl.glDepthMask(0)
        gl.glDisable(GL_BLEND)
        program.bind()
        gl.glActiveTexture(GL_TEXTURE0)
        gl.glBindTexture(GL_TEXTURE_2D, fbo.texture())
        program.setUniformValue1i(
            program.uniformLocation("u_scene"), 0
        )
        program.setUniformValue(
            program.uniformLocation("u_texel"),
            QVector2D(
                1.0 / max(1, fbo.width()),
                1.0 / max(1, fbo.height()),
            ),
        )
        vao.bind()
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)
        vao.release()
        gl.glBindTexture(GL_TEXTURE_2D, 0)
        program.release()
        gl.glDepthMask(1)
        gl.glEnable(GL_BLEND)
        gl.glEnable(GL_DEPTH_TEST)

    def _paint_background(self, gl, width: int, height: int) -> None:
        """全屏渐变 + 暗角，比纯色背景更有空间感。"""
        program = self._background_program
        vao = self._background_vao
        if program is None or vao is None:
            return
        r, g, b = self._background[:3]
        top = (
            min(1.0, r * 1.35 + 0.025),
            min(1.0, g * 1.35 + 0.025),
            min(1.0, b * 1.35 + 0.03),
        )
        bottom = (r * 0.55, g * 0.55, b * 0.62)
        program.bind()
        program.setUniformValue(
            program.uniformLocation("u_top"), *top
        )
        program.setUniformValue(
            program.uniformLocation("u_bottom"), *bottom
        )
        program.setUniformValue1f(
            program.uniformLocation("u_aspect"), width / max(height, 1)
        )
        gl.glDisable(GL_DEPTH_TEST)
        gl.glDepthMask(0)
        vao.bind()
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)
        vao.release()
        gl.glDepthMask(1)
        gl.glEnable(GL_DEPTH_TEST)
        program.release()

    def _paint_shadow(self, gl) -> None:
        """魔方正下方的柔和投影，让魔方不再像悬空。"""
        if not self.show_cube:
            return
        program = self._shadow_program
        vao = self._shadow_vao
        if program is None or vao is None:
            return
        program.bind()
        program.setUniformValue("u_mvp", self._mvp)
        program.setUniformValue1f(
            program.uniformLocation("u_z"), -1.82
        )
        gl.glDisable(GL_DEPTH_TEST)
        gl.glDepthMask(0)
        vao.bind()
        gl.glDrawArrays(GL_TRIANGLES, 0, 6)
        vao.release()
        gl.glDepthMask(1)
        gl.glEnable(GL_DEPTH_TEST)
        program.release()

    def _paint_cube(self) -> None:
        gl = self._gl
        program = self._solid_program
        if program is None or self._sticker_vao is None:
            return

        eye = self.camera.eye()
        # 光从"观察者斜上方"打过来，像产品摄影
        light = np.array([eye.x(), eye.y(), eye.z()], dtype=float)
        light = light / (np.linalg.norm(light) or 1.0)
        light = light + np.array([0.0, 0.0, 1.1])
        light = light / (np.linalg.norm(light) or 1.0)

        program.bind()
        program.setUniformValue("u_mvp", self._mvp)
        # 向量/浮点 uniform 用 location 形式：部分 PySide6 版本不导出
        # setUniformValue(str, QVector3D) 这个重载
        if self._u_light < 0:
            self._u_light = program.uniformLocation("u_light_dir")
            self._u_camera = program.uniformLocation("u_camera_pos")
            self._u_opacity = program.uniformLocation("u_opacity")
            self._u_spec_strength = program.uniformLocation(
                "u_spec_strength"
            )
            self._u_shininess = program.uniformLocation("u_shininess")
            self._u_rim_strength = program.uniformLocation(
                "u_rim_strength"
            )
            self._u_grain_strength = program.uniformLocation(
                "u_grain_strength"
            )
            self._u_sticker_half = program.uniformLocation(
                "u_sticker_half"
            )
            self._u_sticker_radius = program.uniformLocation(
                "u_sticker_radius"
            )
        program.setUniformValue(
            self._u_light, float(light[0]), float(light[1]), float(light[2])
        )
        program.setUniformValue(self._u_camera, eye.x(), eye.y(), eye.z())
        program.setUniformValue1f(self._u_opacity, 1.0)
        spec, shine, rim, grain = MATERIAL_STYLES.get(
            self.material_style, MATERIAL_STYLES["classic"]
        )
        program.setUniformValue1f(self._u_spec_strength, spec)
        program.setUniformValue1f(self._u_shininess, shine)
        program.setUniformValue1f(self._u_rim_strength, rim)
        program.setUniformValue1f(self._u_grain_strength, grain)
        program.setUniformValue1f(
            self._u_sticker_half, STICKER_SIZE / 2.0
        )
        program.setUniformValue1f(self._u_sticker_radius, 0.07)

        if self._selection_dim_active():
            self._paint_dimmed(gl, program, eye)
            program.release()
            return

        # --- 不透明：贴纸（被隐藏的块连贴纸一起不画）---
        vao, _vbo, count = self._sticker_vao
        gl.glEnable(GL_SAMPLE_ALPHA_TO_COVERAGE)
        vao.bind()
        if self.hidden_cubies or self.hidden_stickers:
            for slot in STICKER_SLOTS:
                occupant = self._block_at_slot[_BLOCK_INDEX[slot.owner]]
                if occupant in self.hidden_cubies:
                    continue
                if self._sticker_ids[slot.index] in self.hidden_stickers:
                    continue
                gl.glDrawArrays(
                    GL_TRIANGLES, slot.index * VERTICES_PER_BOX, VERTICES_PER_BOX
                )
        else:
            gl.glDrawArrays(GL_TRIANGLES, 0, count)
        vao.release()
        gl.glDisable(GL_SAMPLE_ALPHA_TO_COVERAGE)

        # --- 半透明：块（由远到近）---
        if self._block_vao is not None:
            vao_b, _vbo_b, count_b = self._block_vao
            program.setUniformValue1f(self._u_opacity, float(self.block_opacity))
            opaque = self.block_opacity >= 0.99
            if not opaque:
                gl.glDepthMask(0)

            vao_b.bind()
            if opaque:
                self._draw_blocks(gl, count_b)
            else:
                order = sorted(
                    (
                        i
                        for i in range(len(self._block_centers))
                        if self._block_at_slot[i] not in self.hidden_cubies
                    ),
                    key=lambda i: -(
                        (self._block_centers[i][0] - eye.x()) ** 2
                        + (self._block_centers[i][1] - eye.y()) ** 2
                        + (self._block_centers[i][2] - eye.z()) ** 2
                    ),
                )
                for i in order:
                    gl.glDrawArrays(GL_TRIANGLES, i * VERTICES_PER_BOX, VERTICES_PER_BOX)
            vao_b.release()

            if not opaque:
                gl.glDepthMask(1)

        program.release()

    def _selection_dim_active(self) -> bool:
        return (
            bool(self.selected_cubies or self.selected_sticker_ids)
            and self.unselected_opacity < 0.999
        )

    def _block_visible(self, index: int) -> bool:
        return self._block_at_slot[index] not in self.hidden_cubies

    def _sticker_visible(self, index: int) -> bool:
        slot = STICKER_SLOTS[index]
        occupant = self._block_at_slot[_BLOCK_INDEX[slot.owner]]
        return (
            occupant not in self.hidden_cubies
            and self._sticker_ids[index] not in self.hidden_stickers
        )

    def _sticker_selected(self, index: int) -> bool:
        slot = STICKER_SLOTS[index]
        if self._sticker_ids[index] in self.selected_sticker_ids:
            return True
        occupant = self._block_at_slot[_BLOCK_INDEX[slot.owner]]
        return occupant in self.selected_cubies

    def _selection_distance(self, kind: str, index: int, eye) -> float:
        progress = self._select_progress
        if kind == "b":
            center = np.array(BLOCK_SLOTS[index].coord, dtype=float)
            center += (
                self._block_vertex_offset[index * VERTICES_PER_BOX] * progress
            )
        else:
            center = np.array(STICKER_SLOTS[index].coord, dtype=float)
            center += (
                self._sticker_vertex_offset[index * VERTICES_PER_BOX]
                * progress
            )
        delta = center - np.array((eye.x(), eye.y(), eye.z()))
        return float(delta @ delta)

    def _paint_dimmed(self, gl, program, eye) -> None:
        """选中块保持清晰，其余块和贴纸按设定透明度混合。"""
        block_vao = self._block_vao
        sticker_vao = self._sticker_vao
        if sticker_vao is None:
            return
        sticker_handle = sticker_vao[0]

        # 1) 选中贴纸不透明，写深度
        gl.glDepthMask(1)
        program.setUniformValue1f(self._u_opacity, 1.0)
        gl.glEnable(GL_SAMPLE_ALPHA_TO_COVERAGE)
        sticker_handle.bind()
        for index in range(len(STICKER_SLOTS)):
            if (
                self._sticker_visible(index)
                and self._sticker_selected(index)
            ):
                gl.glDrawArrays(
                    GL_TRIANGLES,
                    index * VERTICES_PER_BOX,
                    VERTICES_PER_BOX,
                )
        sticker_handle.release()
        gl.glDisable(GL_SAMPLE_ALPHA_TO_COVERAGE)

        selected_blocks = [
            index
            for index in range(len(BLOCK_SLOTS))
            if self._block_visible(index)
            and self._block_at_slot[index] in self.selected_cubies
        ]
        dim_blocks = [
            index
            for index in range(len(BLOCK_SLOTS))
            if self._block_visible(index)
            and self._block_at_slot[index] not in self.selected_cubies
        ]

        # 2) 选中块；整体不透明度足够时直接不透明绘制
        transparent: list[tuple[float, str, int, float]] = []
        if block_vao is not None:
            block_handle = block_vao[0]
            block_alpha = float(self.block_opacity)
            if block_alpha >= 0.99:
                program.setUniformValue1f(self._u_opacity, 1.0)
                block_handle.bind()
                for index in selected_blocks:
                    gl.glDrawArrays(
                        GL_TRIANGLES,
                        index * VERTICES_PER_BOX,
                        VERTICES_PER_BOX,
                    )
                block_handle.release()
            else:
                for index in selected_blocks:
                    transparent.append(
                        (
                            self._selection_distance("b", index, eye),
                            "b",
                            index,
                            block_alpha,
                        )
                    )
            dim_alpha = block_alpha * float(self.unselected_opacity)
            for index in dim_blocks:
                transparent.append(
                    (
                        self._selection_distance("b", index, eye),
                        "b",
                        index,
                        dim_alpha,
                    )
                )

        # 3) 未选中贴纸与未选中块一起由远到近混合
        dim_stickers = [
            index
            for index in range(len(STICKER_SLOTS))
            if self._sticker_visible(index)
            and not self._sticker_selected(index)
        ]
        for index in dim_stickers:
            transparent.append(
                (
                    self._selection_distance("s", index, eye),
                    "s",
                    index,
                    float(self.unselected_opacity),
                )
            )
        if not transparent:
            return
        transparent.sort(key=lambda item: item[0], reverse=True)
        gl.glDepthMask(0)
        for _distance, kind, index, alpha in transparent:
            program.setUniformValue1f(self._u_opacity, alpha)
            if kind == "b":
                if block_vao is None:
                    continue
                handle = block_vao[0]
            else:
                handle = sticker_handle
            handle.bind()
            gl.glDrawArrays(
                GL_TRIANGLES,
                index * VERTICES_PER_BOX,
                VERTICES_PER_BOX,
            )
            handle.release()
        gl.glDepthMask(1)

    def _draw_blocks(self, gl, count: int) -> None:
        """全部可见时一次画完；有隐藏块时逐个绘制。"""
        if not self.hidden_cubies:
            gl.glDrawArrays(GL_TRIANGLES, 0, count)
            return
        for i in range(len(BLOCK_SLOTS)):
            if self._block_at_slot[i] in self.hidden_cubies:
                continue
            gl.glDrawArrays(GL_TRIANGLES, i * VERTICES_PER_BOX, VERTICES_PER_BOX)

    def _paint_lines(self) -> None:
        program = self._line_program
        if program is None:
            return
        gl = self._gl
        program.bind()
        program.setUniformValue("u_mvp", self._mvp)
        for name, visible in self.visible_layers.items():
            if not visible:
                continue
            layer = self._line_layers.get(name)
            if layer is None:
                continue
            vao, _vbo, count = layer
            vao.bind()
            gl.glDrawArrays(GL_LINES, 0, count)
            vao.release()
        program.release()

    def _project(self, p) -> tuple[float, float] | None:
        if self._mvp is None:
            return None
        v = self._mvp.map(QVector3D(float(p[0]), float(p[1]), float(p[2])))
        if v.z() < -1.0 or v.z() > 1.0:
            return None
        return (
            (v.x() * 0.5 + 0.5) * self.width(),
            (1.0 - (v.y() * 0.5 + 0.5)) * self.height(),
        )

    def _draw_overlay(self) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        scale = self._ui_scale
        font = QFont("Segoe UI", max(7, int(round(11 * scale))))
        font.setBold(True)
        painter.setFont(font)

        # 坐标轴文字跟随坐标系图层一起显示/隐藏
        if self.visible_layers.get("axes"):
            face_names = {"U": "白", "R": "红", "F": "绿", "D": "黄", "L": "橙", "B": "蓝"}
            for i, axis in enumerate(AXES):
                pos = self._project(axis_label_anchor(i))
                if pos is None:
                    continue
                painter.setPen(QColor(COLOR_HEX[Color(FACE_ORDER.index(axis.face))]))
                painter.drawText(
                    int(pos[0]) - int(6 * scale),
                    int(pos[1]) + int(5 * scale),
                    f"{axis.name}  {face_names[axis.face]}",
                )

        if self.visible_layers.get("face_slots"):
            painter.setFont(QFont("Segoe UI", max(6, int(round(10 * scale)))))
            for face in FACE_ORDER:
                pos = self._project(face_label_anchor(face))
                if pos is None:
                    continue
                color = QColor(COLOR_HEX[Color(FACE_ORDER.index(face))])
                color.setAlpha(210)
                painter.setPen(color)
                painter.drawText(
                    int(pos[0]) - int(4 * scale), int(pos[1]) + int(4 * scale), face
                )

        self._draw_symmetry_axis(painter)
        self._draw_preview_curves(painter)
        if self._preview_message:
            self._draw_preview_message(painter)
        self._draw_space_texts(painter)

        painter.end()

    def _draw_symmetry_axis(
        self, painter: QPainter, scale: float = 1.0
    ) -> None:
        """把整体旋转 / 镜像的旋转轴画在画面最上层，穿过魔方内部。"""
        axis = self._symmetry_axis
        if axis is None or not SHOW_SYMMETRY_AXIS:
            return
        length = math.sqrt(sum(value * value for value in axis))
        if length < 1e-9:
            return
        unit = tuple(value / length for value in axis)
        reach = 3.0
        start = self._project(tuple(-value * reach for value in unit))
        end = self._project(tuple(value * reach for value in unit))
        if start is None or end is None:
            return
        start_point = QPointF(start[0] * scale, start[1] * scale)
        end_point = QPointF(end[0] * scale, end[1] * scale)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        shadow = QPen(QColor(0, 0, 0, 170))
        shadow.setWidthF(max(1.0, 6.0 * scale))
        shadow.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(shadow)
        painter.drawLine(start_point, end_point)

        pen = QPen(QColor(0, 225, 255, 255))
        pen.setWidthF(max(1.0, 3.0 * scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(start_point, end_point)

    def _draw_space_texts(self, painter: QPainter) -> None:
        """绘制脚本 text 指令添加的文本。"""
        self._paint_space_texts(painter, 1.0)

    def _paint_space_texts(
        self, painter: QPainter, scale: float
    ) -> None:
        """按当前空间尺寸排版并绘制文本；scale 用于超采样截图。"""
        blocks = self._layout_space_texts(
            max(1, self.width()), max(1, self.height())
        )
        if not blocks:
            return
        max_width = max(1.0, self.width()) * scale
        for block in blocks:
            font = QFont("Segoe UI")
            font.setPixelSize(
                max(4, int(round(block.item.size * scale)))
            )
            painter.setFont(font)
            painter.setPen(QColor(block.item.color))
            x = block.x * scale
            y = block.y * scale
            line_height = block.line_height * scale
            for index, line in enumerate(block.lines):
                box = QRectF(
                    x,
                    y + index * line_height,
                    max(0.0, max_width - x),
                    line_height,
                )
                painter.drawText(
                    box,
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignTop,
                    line,
                )

    def _text_font(self, size: int) -> tuple[QFont, QFontMetrics]:
        font = QFont("Segoe UI")
        font.setPixelSize(max(4, int(size)))
        return font, QFontMetrics(font)

    def _layout_space_texts(
        self, width: float, height: float
    ) -> list[TextBlock]:
        """计算每条文本的换行、实际位置和是否越界。

        显式坐标的文本按 x/y 排；没有坐标的文本自动向下找空位，
        避开所有显式文本和已经排好的自动文本。
        """
        if not self._texts:
            return []
        width = max(1.0, float(width))
        height = max(1.0, float(height))
        margin = max(4.0, min(width, height) * 0.02)
        gap = max(5.0, height * 0.015)
        right = max(margin + 1.0, width - margin)
        bottom = max(margin + 1.0, height - margin)
        occupied: list[QRectF] = []
        blocks: list[TextBlock | None] = [None] * len(self._texts)
        items = list(self._texts)

        # 先排好显式坐标的文本，自动文本再避开它们。
        for index, item in enumerate(items):
            if item.x is None or item.y is None:
                continue
            font, metrics = self._text_font(item.size)
            x = item.x / 100.0 * width
            y = item.y / 100.0 * height
            max_width = max(1.0, right - x)
            lines = wrap_lines(item.text, font, max_width)
            text_width, _text_height = block_size(lines, font)
            block = TextBlock(
                item=item,
                x=x,
                y=y,
                lines=lines,
                line_height=metrics.height(),
                width=text_width,
                overflow=(
                    x + text_width > right + 0.5
                    or y + metrics.height() * max(1, len(lines))
                    > bottom + 0.5
                ),
            )
            blocks[index] = block
            occupied.append(
                QRectF(
                    x - gap / 2,
                    y - gap / 2,
                    text_width + gap,
                    block.height + gap,
                )
            )

        for index, item in enumerate(items):
            if item.x is not None and item.y is not None:
                continue
            font, metrics = self._text_font(item.size)
            x = margin
            max_width = max(1.0, right - margin)
            lines = wrap_lines(item.text, font, max_width)
            text_width, _text_height = block_size(lines, font)
            block_height = metrics.height() * max(1, len(lines))
            y = margin
            for _attempt in range(1000):
                rect = QRectF(
                    x - gap / 2,
                    y - gap / 2,
                    text_width + gap,
                    block_height + gap,
                )
                hit = next(
                    (
                        other
                        for other in occupied
                        if rect.intersects(other)
                    ),
                    None,
                )
                if hit is None:
                    break
                y = hit.bottom() + gap
                if y > bottom:
                    break
            overflow = y + block_height > bottom + 0.5
            if overflow:
                y = max(margin, bottom - block_height)
            block = TextBlock(
                item=item,
                x=x,
                y=y,
                lines=lines,
                line_height=metrics.height(),
                width=text_width,
                overflow=overflow,
            )
            blocks[index] = block
            occupied.append(
                QRectF(
                    x - gap / 2,
                    y - gap / 2,
                    text_width + gap,
                    block_height + gap,
                )
            )
        return [block for block in blocks if block is not None]

    def _draw_preview_curves(self, painter: QPainter) -> None:
        """叠加绘制置换预览的移动曲线。"""
        if not self._preview_curves:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._ui_scale
        for index, curve in enumerate(self._preview_curves):
            screen = [self._project(point) for point in curve]
            if len(screen) < 2 or any(point is None for point in screen):
                continue
            path = QPainterPath(QPointF(screen[0][0], screen[0][1]))
            for x, y in screen[1:]:
                path.lineTo(float(x), float(y))
            color = QColor(
                PREVIEW_CURVE_COLORS[index % len(PREVIEW_CURVE_COLORS)]
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(0, 0, 0, 120), 5.0 * scale))
            painter.drawPath(path)
            painter.setPen(QPen(color, 2.4 * scale))
            painter.drawPath(path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            start_x, start_y = screen[0]
            painter.drawEllipse(
                QPointF(float(start_x), float(start_y)),
                3.2 * scale,
                3.2 * scale,
            )
            self._draw_curve_arrow(painter, color, screen[-2], screen[-1])

    def _draw_curve_arrow(self, painter, color, previous, tip) -> None:
        """在曲线末端画一个箭头，表示移动方向。"""
        dx = float(tip[0]) - float(previous[0])
        dy = float(tip[1]) - float(previous[1])
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        dx /= length
        dy /= length
        scale = self._ui_scale
        size = 9.0 * scale
        half = 4.5 * scale
        end = QPointF(float(tip[0]), float(tip[1]))
        base = QPointF(end.x() - dx * size, end.y() - dy * size)
        polygon = QPolygonF(
            [
                end,
                QPointF(base.x() - dy * half, base.y() + dx * half),
                QPointF(base.x() + dy * half, base.y() - dx * half),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(polygon)

    def _draw_preview_message(self, painter: QPainter) -> None:
        """3D 页没有数据时显示提示。"""
        text = self._preview_message
        scale = self._ui_scale
        font = QFont("Segoe UI", max(9, int(round(12 * scale))))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 26
        height = metrics.height() + 14
        box = QRectF(
            (self.width() - width) / 2.0,
            (self.height() - height) / 2.0,
            width,
            height,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        painter.drawRoundedRect(box, 8, 8)
        painter.setPen(QColor(232, 232, 232))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    # ================================================================== 交互
    def set_layer_visible(self, name: str, visible: bool) -> None:
        self.visible_layers[name] = bool(visible)
        self.layerVisibilityChanged.emit(name, bool(visible))
        self.update()

    def set_show_cube(self, visible: bool) -> None:
        visible = bool(visible)
        if self.show_cube == visible:
            return
        self.show_cube = visible
        self.showCubeChanged.emit(visible)
        self.update()

    def set_input_locked(self, locked: bool) -> None:
        """脚本播放期间锁住键盘动作（相机拖拽、缩放仍可用）。"""
        self.input_locked = bool(locked)

    def set_kind_visible(self, kind: BlockKind, visible: bool) -> None:
        """整类显示/隐藏角块、棱块或中心块（连同它们的贴纸）。"""
        self.set_cubies_visible(
            [i for i, slot in enumerate(BLOCK_SLOTS) if slot.kind == kind], visible
        )

    def set_cubie_visible(self, cubie: int, visible: bool) -> None:
        """按代号显示/隐藏一个可见块（连同它携带的贴纸）。

        cubie 是可见块编号（还原时所在的 BLOCK_SLOTS 下标）。隐藏跟着块本身
        走，旋转后无论块转到哪个槽位都保持隐藏。
        """
        self.set_cubies_visible([cubie], visible)

    def set_cubies_visible(self, cubies, visible: bool) -> None:
        """批量显示/隐藏可见块，只触发一次重绘。"""
        changed = False
        for cubie in cubies:
            if not 0 <= cubie < len(BLOCK_SLOTS):
                continue
            if visible:
                if cubie in self.hidden_cubies:
                    self.hidden_cubies.discard(cubie)
                    changed = True
            elif cubie not in self.hidden_cubies:
                self.hidden_cubies.add(cubie)
                changed = True
        if changed:
            self.cubieVisibilityChanged.emit()
            self.update()

    def toggle_kind_visible(self, kind: BlockKind) -> None:
        """整类显示 / 隐藏切换：只要有块可见就全部隐藏，否则全部显示。"""
        indices = [
            i for i, slot in enumerate(BLOCK_SLOTS) if slot.kind == kind
        ]
        if not indices:
            return
        all_hidden = all(i in self.hidden_cubies for i in indices)
        self.set_cubies_visible(indices, all_hidden)

    def set_stickers_visible(self, stickers, visible: bool) -> None:
        """按贴纸编号批量显示/隐藏贴纸（编号是贴纸身份，旋转后跟着走）。"""
        changed = False
        for sticker in stickers:
            if not 0 <= sticker < len(STICKER_SLOTS):
                continue
            if visible:
                if sticker in self.hidden_stickers:
                    self.hidden_stickers.discard(sticker)
                    changed = True
            elif sticker not in self.hidden_stickers:
                self.hidden_stickers.add(sticker)
                changed = True
        if changed:
            self.update()

    def set_sticker_colors_by_id(self, stickers, color) -> None:
        """按贴纸编号填色（``color=None`` 表示未填色）。"""
        targets = {sticker for sticker in stickers if 0 <= sticker < len(STICKER_SLOTS)}
        changed = False
        for slot, sticker_id in enumerate(self._sticker_ids):
            if sticker_id not in targets:
                continue
            if self._sticker_colors[slot] != color:
                self._sticker_colors[slot] = color
                changed = True
        if not changed:
            return
        self._sticker_base = build_stickers(self._sticker_colors)
        self._refresh_geometry()
        self.cubeChanged.emit()
        self.update()

    def set_selected_cubies(self, cubies) -> None:
        """替换当前选中的块（脚本 select 指令用）。"""
        selected = {c for c in cubies if 0 <= c < len(BLOCK_SLOTS)}
        self.selected_cubies = selected
        self.last_selected_cubie = max(selected, default=None)
        self._on_selection_changed()
        self._snap_selection()

    def set_selected_stickers(self, stickers) -> None:
        """替换当前选中的贴纸（脚本 select 指令用）。"""
        selected = {s for s in stickers if 0 <= s < len(STICKER_SLOTS)}
        self.selected_sticker_ids = selected
        self.last_selected_sticker = max(selected, default=None)
        self._on_selection_changed()
        self._snap_selection()

    def identity_state(self) -> tuple[list[int], list[int]]:
        """(块身份, 贴纸身份) 的副本，逻辑状态面板用。"""
        return list(self._block_at_slot), list(self._sticker_ids)

    def _snapshot(self) -> CubeSnapshot:
        """当前魔方的完整快照（颜色 + 块身份 + 贴纸身份）。"""
        return CubeSnapshot(
            colors=tuple(self._sticker_colors),
            block_at_slot=tuple(self._block_at_slot),
            sticker_ids=tuple(self._sticker_ids),
        )

    def state_snapshot(self) -> CubeSnapshot:
        """当前状态的公开副本（旋转序列线用）。"""
        return self._snapshot()

    def apply_sequence_snapshot(self, snapshot: CubeSnapshot) -> None:
        """立即显示序列中的某个状态，并把记录起点设为该状态。"""
        self.stop_animations()
        self._sticker_colors = list(snapshot.colors)
        self._block_at_slot = list(snapshot.block_at_slot)
        self._sticker_ids = list(snapshot.sticker_ids)
        self._sticker_base = build_stickers(self._sticker_colors)
        self._timeline.reset(self._snapshot())
        self._rebuild_offsets()
        self._refresh_geometry()
        self._on_selection_changed()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()

    def timeline(self) -> CubeTimeline:
        """当前空间的旋转历史时间线。"""
        return self._timeline

    def move_history(self) -> list[Move]:
        """从起点到当前节点的旋转记录副本。"""
        return self._timeline.current.moves()

    def go_to_history_node(self, node: HistoryNode) -> bool:
        """传送到时间线上的某个节点（恢复当时的颜色和块身份）。"""
        if not self._timeline.contains(node):
            return False
        self.stop_animations()
        self._timeline.go_to(node)
        self._restore_history_node(node)
        return True

    @property
    def can_undo(self) -> bool:
        return self._timeline.can_undo

    @property
    def can_redo(self) -> bool:
        return self._timeline.can_redo

    def undo_move(self) -> bool:
        """撤销一步基本旋转；不产生新的旋转记录。"""
        if self.busy or not self._timeline.undo():
            return False
        self._restore_history_node(self._timeline.current)
        return True

    def redo_move(self) -> bool:
        """重做一步被撤销的基本旋转。"""
        if self.busy or not self._timeline.redo():
            return False
        self._restore_history_node(self._timeline.current)
        return True

    def _restore_history_node(self, node: HistoryNode) -> None:
        """把时间线节点快照应用到画面（不改变时间线当前节点）。"""
        snapshot = node.snapshot
        self._sticker_colors = list(snapshot.colors)
        self._block_at_slot = list(snapshot.block_at_slot)
        self._sticker_ids = list(snapshot.sticker_ids)
        self._sticker_base = build_stickers(self._sticker_colors)
        self._rebuild_offsets()
        self._refresh_geometry()
        self._on_selection_changed()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()

    def clear_move_history(self) -> None:
        """把当前状态设为新的记录起点（不改变魔方）。"""
        if self._timeline.node_count == 1:
            return
        self._timeline.reset(self._snapshot())
        self.historyChanged.emit()

    def delete_history_node(self, node: HistoryNode) -> bool:
        """删除节点及其后续分支；当前节点在子树里时退回父节点。"""
        timeline = self._timeline
        if node.parent is None or not timeline.contains(node):
            return False
        was_inside = node in timeline.current.path()
        if not timeline.remove_subtree(node):
            return False
        if was_inside and timeline.current is not None:
            self.go_to_history_node(timeline.current)
        else:
            self.historyChanged.emit()
        return True

    def capture_state(self) -> ViewState:
        """记录完整状态（脚本单步回退用）。"""
        return ViewState(
            sticker_colors=tuple(self._sticker_colors),
            block_at_slot=tuple(self._block_at_slot),
            sticker_ids=tuple(self._sticker_ids),
            timeline=self._timeline.clone(),
            camera_yaw=self.camera.yaw,
            camera_pitch=self.camera.pitch,
            camera_distance=self.camera.distance,
            hidden_cubies=frozenset(self.hidden_cubies),
            hidden_stickers=frozenset(self.hidden_stickers),
            selected_cubies=frozenset(self.selected_cubies),
            selected_sticker_ids=frozenset(self.selected_sticker_ids),
            last_selected_cubie=self.last_selected_cubie,
            last_selected_sticker=self.last_selected_sticker,
            visible_layers=dict(self.visible_layers),
            show_cube=self.show_cube,
            block_opacity=self.block_opacity,
            speed=self._speed,
            record_enabled=bool(self.record_enabled),
            texts=tuple(self._texts),
        )

    def restore_state(self, state: ViewState) -> None:
        """恢复 capture_state() 记录的状态。"""
        self.stop_animations()
        self._sticker_colors = list(state.sticker_colors)
        self._block_at_slot = list(state.block_at_slot)
        self._sticker_ids = list(state.sticker_ids)
        self._timeline = state.timeline.clone()
        self.camera.yaw = state.camera_yaw
        self.camera.pitch = state.camera_pitch
        self.camera.distance = state.camera_distance
        hidden_before = (frozenset(self.hidden_cubies), frozenset(self.hidden_stickers))
        self.hidden_cubies = set(state.hidden_cubies)
        self.hidden_stickers = set(state.hidden_stickers)
        self.selected_cubies = set(state.selected_cubies)
        self.selected_sticker_ids = set(state.selected_sticker_ids)
        self.last_selected_cubie = state.last_selected_cubie
        self.last_selected_sticker = state.last_selected_sticker
        show_before = self.show_cube
        self.show_cube = bool(state.show_cube)
        self.block_opacity = float(state.block_opacity)
        self._speed = float(state.speed)
        self.record_enabled = bool(state.record_enabled)
        self._texts = list(state.texts)
        for name, visible in state.visible_layers.items():
            if self.visible_layers.get(name) != visible:
                self.visible_layers[name] = visible
                self.layerVisibilityChanged.emit(name, bool(visible))
        if hidden_before != (
            frozenset(self.hidden_cubies),
            frozenset(self.hidden_stickers),
        ):
            self.cubieVisibilityChanged.emit()
        if show_before != self.show_cube:
            self.showCubeChanged.emit(self.show_cube)
        self._sticker_base = build_stickers(self._sticker_colors)
        self._rebuild_offsets()
        self._refresh_geometry()
        self._on_selection_changed()
        self._snap_selection()
        self.cubeChanged.emit()
        self.historyChanged.emit()
        self.update()

    @property
    def busy(self) -> bool:
        """是否有旋转 / 整体操作动画在播放或排队。"""
        return (
            self._symmetry is not None
            or self._turn is not None
            or self._block_twist is not None
            or bool(self._queue)
        )

    @property
    def animating(self) -> bool:
        """是否有旋转 / 整体 / 块翻转 / 相机动画在播放。"""
        return self.busy or self._camera_anim is not None

    def stop_animations(self) -> None:
        """立即停止旋转 / 整体操作 / 视角 / 选择动画，回到当前逻辑状态。"""
        self._queue.clear()
        self._turn = None
        self._turn_angle = 0.0
        self._timer.stop()
        self._block_twist = None
        self._twist_angle = 0.0
        self._twist_distance = 0.0
        self._twist_progress = 0.0
        self._twist_timer.stop()
        self._symmetry = None
        self._symmetry_axis = None
        self._sym_progress = 0.0
        self._sym_timer.stop()
        self._cancel_camera_animation(emit=False)
        self._snap_selection()
        self.update()

    def set_block_opacity(self, alpha: float) -> None:
        self.block_opacity = max(0.0, min(1.0, float(alpha)))
        self.update()

    # ================================================================== 置换 3D 预览
    def set_permutation_preview(
        self,
        before,
        move: Move,
        cubies,
        curves,
        outward: float,
        slot_indices=None,
        fraction: float = 0.5,
        hidden_cubies=(),
    ) -> None:
        """显示一次旋转的中途状态和 4 个块的移动曲线。

        ``before`` 是旋转前快照；画面停在中途角度（90° 转 45°，
        180° 转 90°），不写入历史、不影响主空间。
        """
        self.apply_sequence_snapshot(before)
        self.visible_layers["block_slots"] = True
        self.visible_layers["axes"] = False
        self.visible_layers["sticker_slots"] = False
        self.visible_layers["face_slots"] = False
        self.hidden_cubies = set(hidden_cubies)
        self.hidden_stickers.clear()
        self.selection_offset = float(outward)
        self.set_block_slot_indices(slot_indices)
        self.selected_sticker_ids.clear()
        self.set_selected_cubies(cubies)
        # 预览不需要选择动画，直接让选中块停在向外偏移后的位置。
        self._select_progress = 1.0
        self._select_timer.stop()
        self._set_static_turn(move, fraction)
        self.set_preview_curves(curves)
        self._preview_message = ""
        self.update()

    def set_block_slot_indices(self, indices) -> None:
        """只显示指定的块槽位线框；``None`` 恢复全部 26 个。"""
        self._block_slot_indices = (
            None if indices is None else set(indices)
        )
        if self._line_program is not None:
            self._upload_vertices(
                "block_slots",
                build_block_slots(self._block_slot_indices).array(),
            )
            self.update()

    def set_preview_curves(self, curves) -> None:
        """设置 3D 预览曲线（每条曲线是一串三维点）。"""
        self._preview_curves = [
            [
                (float(point[0]), float(point[1]), float(point[2]))
                for point in curve
            ]
            for curve in curves
        ]
        self.update()

    def _set_static_turn(self, move: Move, fraction: float) -> None:
        """把指定层停在中途角度，不启动计时器、不落定。"""
        self._queue.clear()
        self._timer.stop()
        self._symmetry = None
        self._symmetry_axis = None
        self._sym_progress = 0.0
        self._sym_timer.stop()
        self._turn = _Turn(move, time.monotonic(), 1.0)
        ratio = max(0.0, min(1.0, float(fraction)))
        self._turn_angle = move.angle * ratio
        self._refresh_geometry()
        self.update()

    def clear_permutation_preview(
        self, message: str = "选中一次旋转后显示 3D 图"
    ) -> None:
        self._preview_curves = []
        self._preview_message = message
        self._select_progress = 0.0
        self._select_timer.stop()
        self.hidden_cubies.clear()
        self.hidden_stickers.clear()
        self.set_block_slot_indices(None)
        self.reset_cube()
        self.update()

    def add_space_text(
        self,
        text: str,
        x: float | None,
        y: float | None,
        size: int,
        color: str,
    ) -> str:
        """在空间画面上叠加一条文本；x/y 为 None 时自动排版。"""
        item = SpaceText(
            text=str(text),
            x=None if x is None else float(x),
            y=None if y is None else float(y),
            size=int(size),
            color=str(color),
        )
        self._texts.append(item)
        self.update()
        return self._text_overflow_message(item)

    def _text_overflow_message(self, item: SpaceText) -> str:
        """按实际换行结果检查文本块是否越界。"""
        width = max(1, self.width())
        height = max(1, self.height())
        for block in self._layout_space_texts(width, height):
            if block.item is not item or not block.overflow:
                continue
            if item.x is None or item.y is None:
                return "文本过多，自动排版空间不足，可能重叠"
            return "文本超出空间画面范围，可能显示不全"
        return ""

    def clear_space_texts(self) -> None:
        """清除当前空间的所有叠加文本。"""
        if not self._texts:
            return
        self._texts.clear()
        self.update()

    def space_texts(self) -> list[SpaceText]:
        return list(self._texts)

    def set_unselected_opacity(self, alpha: float) -> None:
        """有选中块时，未选中块和贴纸的不透明度（0~1）。"""
        self.unselected_opacity = max(0.0, min(1.0, float(alpha)))
        self.update()

    def set_material_style(self, name: str) -> None:
        """切换材质预设：classic / matte / frosted / metal。"""
        if name not in MATERIAL_STYLES:
            return
        self.material_style = name
        self.update()

    def set_ui_scale(self, scale: float) -> None:
        """画布缩放系数：叠加文字的字号和偏移跟着变。"""
        self._ui_scale = max(0.5, min(2.0, float(scale)))
        self.update()

    def set_animation_speed(self, factor: float) -> None:
        """动画速度倍率：1.0 = 默认，越大越快。"""
        self._speed = max(0.25, min(4.0, float(factor)))

    @property
    def animation_speed(self) -> float:
        return self._speed

    def set_background(self, rgb) -> None:
        """设置画布背景色（随主题切换）。"""
        r, g, b = (float(value) for value in rgb[:3])
        self._background = (r, g, b, 1.0)
        self.update()

    def background_rgb(self) -> tuple[int, int, int]:
        """背景色的 0~255 整数形式（调试截图用）。"""
        return tuple(int(round(value * 255)) for value in self._background[:3])

    def reset_view(self) -> None:
        self._cancel_camera_animation(emit=True)
        self.camera.reset()
        self.update()

    def _execute_binding(self, action_id: str) -> bool:
        """执行一个绑定操作；成功返回 True。"""
        if self.action_fanout is not None and self.action_fanout(action_id):
            return True
        if action_id.startswith("seq:"):
            try:
                index = int(action_id[4:])
            except ValueError:
                return False
            moves = sequence_moves(index)
            if not moves:
                return False
            for move in moves:
                self.turn(move)
            return True

        spec = action_spec(action_id)
        if spec is None:
            return False
        if spec.kind == "face":
            self.turn(Move(spec.face, spec.turns))
        elif spec.kind == "layer":
            if action_id not in self.visible_layers:
                return False
            self.set_layer_visible(
                action_id, not self.visible_layers[action_id]
            )
        elif action_id == "scramble":
            self.scramble()
        elif action_id == "scramble_instant":
            self.scramble_instant()
        elif action_id == "reset":
            self.reset_space()
        elif action_id == "reset_view":
            self.reset_view()
        elif action_id == "undo":
            return self.undo_move()
        elif action_id == "redo":
            return self.redo_move()
        elif action_id in ("toggle_centers", "toggle_edges", "toggle_corners"):
            kind = {
                "toggle_centers": BlockKind.CENTER,
                "toggle_edges": BlockKind.EDGE,
                "toggle_corners": BlockKind.CORNER,
            }[action_id]
            self.toggle_kind_visible(kind)
        else:
            return False
        return True

    def mousePressEvent(self, event) -> None:
        self.interacted.emit()
        if event.button() == Qt.MouseButton.RightButton:
            if self.selection_enabled:
                self.clear_selection()
        elif event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._last_mouse = event.position()
            self._press_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._last_mouse is not None:
            delta = event.position() - self._last_mouse
            self._last_mouse = event.position()
            self._cancel_camera_animation(emit=True)
            self.camera.orbit(delta.x(), delta.y())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            # 位移很小的左键按下-抬起才算"点击"，否则是拖拽转视角
            if self._press_pos is not None:
                delta = event.position() - self._press_pos
                if abs(delta.x()) <= 4.0 and abs(delta.y()) <= 4.0:
                    self._handle_click(event.position())
            self._press_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_view()
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # Ctrl+滚轮是画布整体缩放，交给父级处理
            event.ignore()
            return
        self._cancel_camera_animation(emit=True)
        self.camera.zoom(event.angleDelta().y() / 120.0)
        self.update()
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.input_locked:
            return
        # 按住不放时别连发，否则队列里会堆一长串
        if event.isAutoRepeat():
            return
        text = event_key_text(event)
        if text and not is_modifier_only(text):
            action_id = action_for_key(text)
            if action_id is not None and self._execute_binding(action_id):
                return
        super().keyPressEvent(event)
