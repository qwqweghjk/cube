"""一键构建 Windows 便携版：生成图标 → PyInstaller → 复制运行数据。"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "魔方空间"
SPEC = ROOT / "packaging" / "魔方空间.spec"
DIST = ROOT / "dist" / APP_NAME


def run(command: list[str]) -> None:
    print(">", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def copy_tree(source: Path, destination: Path) -> None:
    if source.exists():
        shutil.copytree(source, destination, dirs_exist_ok=True)


def main() -> int:
    if importlib.util.find_spec("PyInstaller") is None:
        print("缺少 PyInstaller，请先运行：", flush=True)
        print("  python -m pip install -r requirements-build.txt", flush=True)
        return 1

    run([sys.executable, str(ROOT / "packaging" / "make_icon.py")])
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            str(SPEC),
            "--noconfirm",
            "--clean",
        ]
    )

    exe = DIST / f"{APP_NAME}.exe"
    if not exe.exists():
        print(f"构建失败：没有找到 {exe}", flush=True)
        return 1

    # 运行数据放在 exe 旁边，保持便携；不复制用户自己的 settings/状态列表。
    copy_tree(ROOT / "cache", DIST / "cache")
    copy_tree(ROOT / "scripts", DIST / "scripts")
    for name in ("screenshots", "recordings"):
        (DIST / name).mkdir(parents=True, exist_ok=True)
    readme = ROOT / "README.md"
    if readme.exists():
        shutil.copy2(readme, DIST / "README.md")

    total = sum(
        path.stat().st_size for path in DIST.rglob("*") if path.is_file()
    )
    print(f"\n构建完成：{exe}", flush=True)
    print(f"目录体积：{total / 1024 / 1024:.1f} MB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
