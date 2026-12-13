"""动画脚本指令白名单、参数范围与帮助文本。"""

from __future__ import annotations

import re

from ..enums import COLOR_HEX, Color
from ..layout import BLOCK_SLOTS, STICKER_SLOTS
from ..symmetry import mirrors, rotations

#: 可用图层名（与 CubeGLWidget.visible_layers 的键一致）
LAYER_NAMES = ("axes", "block_slots", "sticker_slots", "face_slots")

#: on / off 的写法
ON_OFF = {"on": True, "off": False}

#: 指令名（顺序用于错误提示）
COMMAND_NAMES = (
    "turn",
    "wait",
    "say",
    "read",
    "waitread",
    "waitword",
    "voice",
    "reset",
    "scramble",
    "space",
    "record",
    "speed",
    "layer",
    "showcube",
    "opacity",
    "rotation",
    "mirror",
    "flip",
    "camera",
    "orbit",
    "zoom",
    "resetview",
    "centers",
    "edges",
    "corners",
    "blocks",
    "stickers",
    "select",
    "fill",
    "text",
    "setview",
    "setzoom",
)

#: 动画速度倍率范围（与视图的 set_animation_speed 一致）
SPEED_RANGE = (0.25, 4.0)

#: 立即打乱的最大步数
SCRAMBLE_MAX = 1000

#: wait / 视角过渡的上限（秒），避免明显写错的数字把界面卡住
MAX_WAIT_SECONDS = 3600.0

#: 视角参数范围（与 render/camera.py 的相机限制一致）
CAMERA_DISTANCE_RANGE = (3.0, 40.0)
CAMERA_PITCH_RANGE = (-89.0, 89.0)
#: 相对缩放倍率范围
ZOOM_RANGE = (0.25, 4.0)
#: 视角 / 缩放指令的默认过渡时长（秒）
DEFAULT_CAMERA_SECONDS = 0.6

#: 块代号 -> 块下标（26 个，含中心块、棱块、角块）
BLOCK_CODES = tuple(slot.code for slot in BLOCK_SLOTS)
BLOCK_CODE_TO_INDEX = {slot.code: i for i, slot in enumerate(BLOCK_SLOTS)}

#: 贴纸总数（贴纸编号 0 ~ STICKER_COUNT-1）
STICKER_COUNT = len(STICKER_SLOTS)

#: 48 个对称操作（编号从 1 开始，与顶部菜单顺序一致）
ROTATIONS = rotations()
MIRRORS = mirrors()

#: 填色指令的颜色写法
FILL_COLORS = {
    "u": Color.U,
    "r": Color.R,
    "f": Color.F,
    "d": Color.D,
    "l": Color.L,
    "b": Color.B,
    "白": Color.U,
    "红": Color.R,
    "绿": Color.F,
    "黄": Color.D,
    "橙": Color.L,
    "蓝": Color.B,
}
#: 填色指令里表示“未填色”的写法
FILL_CLEAR = {"none", "clear", "empty", "."}

#: 空间文本的坐标范围（相对画面宽高的百分比）
TEXT_POSITION_RANGE = (0.0, 100.0)
#: 空间文本的字号范围（像素）
TEXT_SIZE_RANGE = (6, 200)
#: 文本默认字号 / 颜色（text style 可以一次性修改）
DEFAULT_TEXT_SIZE = 24
DEFAULT_TEXT_COLOR = "white"

#: 文本颜色名：魔方六色和常用颜色
TEXT_FACE_COLORS = {
    "u": "U",
    "r": "R",
    "f": "F",
    "d": "D",
    "l": "L",
    "b": "B",
    "白": "U",
    "红": "R",
    "绿": "F",
    "黄": "D",
    "橙": "L",
    "蓝": "B",
    "white": "U",
    "red": "R",
    "green": "F",
    "yellow": "D",
    "orange": "L",
    "blue": "B",
}


def text_color_hex(name: str) -> str | None:
    """把文本颜色名 / RRGGBB 转成十六进制；无效时返回 None。

    脚本里 ``#`` 是注释开头，所以十六进制颜色不加 ``#``，
    直接写 6 位或 3 位，例如 ``FFD700``、``0xF00``。
    """
    key = (name or "").strip()
    lowered = key.lower()
    face = TEXT_FACE_COLORS.get(lowered)
    if face is not None:
        return COLOR_HEX[Color[face]]
    if lowered in ("black", "黑"):
        return "#000000"
    if lowered in ("gray", "grey", "灰"):
        return "#808080"
    hex_text = lowered[2:] if lowered.startswith("0x") else key
    if re.fullmatch(r"[0-9a-fA-F]{6}", hex_text):
        return f"#{hex_text.upper()}"
    if re.fullmatch(r"[0-9a-fA-F]{3}", hex_text):
        return "#" + "".join(ch * 2 for ch in hex_text).upper()
    return None

#: 指令说明（脚本窗口里显示）
COMMAND_HELP = (
    ("turn", "turn R U R' U2", "执行一个或多个 18 种基本旋转"),
    ("wait", "wait 0.5", "等待指定秒数；关闭输出框时自动跳过"),
    ("say", "say 你好，欢迎观看", "朗读；等上一条朗读结束再开始，自己不挡下一条"),
    ("read", "read 你好，欢迎观看", "朗读并等读完；开始前会等上一条朗读结束"),
    ("waitread", "waitread", "等待当前 say 朗读结束再继续"),
    ("waitword", "waitword 白色", "等待当前 say 朗读到指定词或字再继续"),
    ("voice list", "voice list", "在输出框列出可用语音包"),
    ("voice", "voice 2 / voice Huihui / voice default", "按编号或名称选择语音包"),
    ("reset", "reset", "回到空间初始状态（魔方、图层、实体、视角、缩放）"),
    ("scramble", "scramble 20", "随机打乱并立即完成，步数默认 20"),
    ("space create", "space create 空间A", "创建并命名空间，默认不选中"),
    ("space select", "space select 空间A", "按名称把空间加入选中组"),
    ("space deselect", "space deselect 空间A", "按名称从选中组移除"),
    ("space delete", "space delete 空间A", "按名称删除空间，允许删除最后一个"),
    ("space clear", "space clear", "取消所有空间的选中，但不删除空间"),
    ("space clearall", "space clearall", "删除全部魔方空间，清空画布"),
    ("record select", "record select 空间 042 0 0 100 100", "选择录制画面，不改变 space select 的操作目标"),
    ("record clear", "record clear", "清空已选的录制画面"),
    ("record start", "record start", "开始录制视频：系统声音 + 脚本输出框字幕"),
    (
        "record stop",
        "record stop 第03课",
        "结束录制并保存；可指定文件名，自动补 .mp4，重名自动加序号",
    ),
    ("speed", "speed 1.5", "设置动画速度倍率（0.25~4.0）"),
    ("layer", "layer axes on", "开关图层：axes / block_slots / sticker_slots / face_slots"),
    ("showcube", "showcube off", "显示或隐藏魔方实体"),
    ("opacity", "opacity 0.4", "设置块的不透明度（0~1）"),
    ("rotation", "rotation 3", "整体旋转（纯空间旋转）：编号 1~24 或完整名称"),
    ("mirror", "mirror 5", "镜像操作：编号 1~24 或完整名称"),
    ("flip", "flip URF / flip UF / flip URF -", "按身份翻转单个块：角块 120°，棱块 180°"),
    ("camera", "camera 45 35 9 0.6", "设置视角：yaw pitch 距离 [过渡秒数]"),
    ("orbit", "orbit 30 10 0.6", "相对当前视角旋转：dyaw dpitch [过渡秒数]"),
    ("zoom", "zoom 1.5 0.5", "相对缩放：2 = 放大两倍，0.5 = 缩小一半"),
    ("resetview", "resetview 0.8", "平滑回到标准视角 [过渡秒数]"),
    ("centers", "centers off", "显示或隐藏全部中心块"),
    ("edges", "edges off", "显示或隐藏全部棱块"),
    ("corners", "corners off", "显示或隐藏全部角块"),
    ("blocks", "blocks off UR URF", "按代号显示/隐藏块，可写多个或 all"),
    ("stickers", "stickers off 0 1 2", "按编号显示/隐藏贴纸，可写多个或 all"),
    ("select", "select blocks URF", "选中块 / 贴纸：select blocks … / stickers … / clear"),
    ("fill", "fill R 0 1 2", "填色：颜色 U/R/F/D/L/B（或中文），贴纸编号或 all"),
    (
        "text",
        "text 说明 / text 5 80 说明 / text style 24 白",
        "在空间画面显示文本：坐标可省略，省略时自动排版并自动换行；"
        "text style 统一设置字号颜色；\\n 换行，text clear 清除",
    ),
    ("setview", "setview 45 35 9", "立即设置视角：yaw pitch 距离（无动画）"),
    ("setzoom", "setzoom 1.5", "立即缩放：2 = 放大两倍（无动画）"),
)


def command_help_text() -> str:
    """生成脚本窗口「指令说明」的完整文本（含 48 个对称操作编号）。"""
    lines = [
        "可用指令（一行一条，# 开头为注释）：",
        "  同一行可用 ; 或 ； 连写多条；没有选中空间时，",
        "  可先用 space create 创建、space select 选中。",
        "  输出：say 不等待自己读完，read 读完才继续，",
        "  waitread 等待读完，waitword 等待读到指定词或字。",
        "  say / read 都会等上一条 say / read 读完再开始；",
        "  等待期间可点「下一步」跳过等待并停止当前朗读。",
        "  输出框标题旁的「打印文字」可关闭：仍朗读，但不打印、不显示录屏字幕。",
        "  语音：voice list 查看编号；voice 编号 / 名称 选择；",
        "  也可以直接点脚本窗口顶部的「语音包」按钮选择。",
        "  网络 / 离线语音会在脚本开始前自动预合成；",
        "  本地系统语音为实时合成，不需要预合成。",
        "  voice default 恢复本地默认语音。0~9 为网络语音（需联网），",
        "  10~19 为离线神经语音（无需联网），20 之后为本地系统语音。",
        "",
        "录制视频：record select 名称 [x y w h] 选择画面，",
        "  连续写多条累加；x/y/w/h 为 0~100 的裁剪百分比；",
        "  record select 只管录制画面，不改变 space select 的操作目标；",
        "  录制中也可以继续 record select 增加画面，record clear 清空后重排网格；",
        "  要让 turn / reset 作用于某个空间，请另外写 space select 名称；",
        "  record clear 清空；record start 开始；record stop 保存。",
        "  record stop 可带文件名，例如 record stop 第03课；",
        "  只写名字、不能写目录；自动补 .mp4，重名时自动加 _2 序号。",
        "  录制时可用「录制预览」查看最终合成画面；",
        "  点脚本面板「停止」会丢弃本次录像，不生成视频。",
        "  不选画面时默认录当前主空间。字幕取脚本输出框内容，",
        "  声音录系统实际播放的 TTS 和音效（需要 ffmpeg 与 soundcard）。",
        "  可用名称：当前空间 / 主空间 / 空间 042 / 042 / 魔方空间 /",
        "  左侧面板 / 右侧面板 / 画布 / 动画脚本 / 脚本输出框 /",
        "  置换面板 / 记录 / 求解器 / 搜索树 / 旋转序列列表 /",
        "  旋转序列器 / 魔方状态列表。未打开的面板会自动隐藏创建。",
        "",
        "宏定义：def 名称 = 指令内容",
        "  带参数：def 名称(参数1, 参数2) = 指令内容，宏体用 {参数} 占位",
        "  例：def 亮白面 = select blocks U",
        "      def 开场 = reset; wait 0.3; camera 45 35 9 0.8",
        "      def 建空间 = space create 脚本空间; space select 脚本空间",
        "      def 亮面(块) = select blocks {块}",
        "      def 说(词) = say 现在看{词}; waitread",
        "  调用：宏名单独一行，或用 ; 连写，例如：开场; 亮白面",
        "  带参数宏在宏名后用空格写实参：亮面 U；说 白色中心块",
        "  宏名不能与内置指令同名；实参不能包含空格。",
        "",
    ]
    for _name, example, description in COMMAND_HELP:
        lines.append(f"  {example:<32}{description}")
    lines += [
        "",
        "整体旋转编号 1~24（与顶部「整体旋转 24」菜单顺序一致）：",
    ]
    for index, symmetry in enumerate(ROTATIONS, start=1):
        lines.append(f"  {index:>2}. {symmetry.name}")
    lines += [
        "",
        "镜像操作编号 1~24（与顶部「镜像操作 24」菜单顺序一致）：",
    ]
    for index, symmetry in enumerate(MIRRORS, start=1):
        lines.append(f"  {index:>2}. {symmetry.name}")
    lines += [
        "",
        "块代号：",
        "  " + "  ".join(BLOCK_CODES),
        "",
        f"贴纸编号 0~{STICKER_COUNT - 1}：还原态下的贴纸槽位编号。",
        "  U 0~8 · R 9~17 · F 18~26 · D 27~35 · L 36~44 · B 45~53",
        "视角的 yaw / pitch 单位是度；distance 范围 3~40，越小越近。",
        "过渡秒数写 0 表示瞬间完成；setview / setzoom 本身就是瞬间完成。",
    ]
    return "\n".join(lines)
