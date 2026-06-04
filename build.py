"""
打包脚本 - 将示波器封装为独立 exe 文件
运行方式: python build.py
"""

import os
import sys
import shutil
import subprocess

# 使用 Conda 的 Python 解释器（已安装 PyInstaller）
PYTHON_EXE = r"c:\users\23562\miniconda3\python.exe"

# 输出目录
DIST_DIR = os.path.join(os.path.dirname(__file__), "dist")
BUILD_DIR = os.path.join(os.path.dirname(__file__), "build")


def clean():
    """清理旧的构建产物"""
    for d in [DIST_DIR, BUILD_DIR]:
        if os.path.exists(d):
            shutil.rmtree(d)


def build_oscilloscope():
    """打包示波器主程序"""
    print("=" * 50)
    print("  [1/2] 打包示波器 (Oscilloscope)...")
    print("=" * 50)

    cmd = [
        PYTHON_EXE, "-m", "PyInstaller",
        "--onefile",                     # 单文件 exe
        "--windowed",                    # 无控制台窗口 (GUI 模式)
        "--name", "Oscilloscope",
        "--distpath", DIST_DIR,
        "--workpath", BUILD_DIR,
        "--specpath", BUILD_DIR,
        "--hidden-import", "numpy",
        "--hidden-import", "matplotlib",
        "--hidden-import", "matplotlib.backends.backend_tkagg",
        "--hidden-import", "PIL",
        "--collect-submodules", "matplotlib",
        "oscilloscope_tcp.py",
    ]
    subprocess.run(cmd, check=True)
    print("  -> 示波器打包完成")


def build_sender():
    """打包波形发生器"""
    print("=" * 50)
    print("  [2/2] 打包波形发生器 (Waveform Sender)...")
    print("=" * 50)

    cmd = [
        PYTHON_EXE, "-m", "PyInstaller",
        "--onefile",
        "--name", "WaveformSender",
        "--distpath", DIST_DIR,
        "--workpath", BUILD_DIR,
        "--specpath", BUILD_DIR,
        "--hidden-import", "numpy",
        "virtual_serial_sender.py",
    ]
    subprocess.run(cmd, check=True)
    print("  -> 波形发生器打包完成")


def create_distribution():
    """创建发布文件夹"""
    release_dir = os.path.join(DIST_DIR, "简易示波器_发布版")
    if os.path.exists(release_dir):
        shutil.rmtree(release_dir)
    os.makedirs(release_dir)

    # 复制 exe 文件
    shutil.copy2(os.path.join(DIST_DIR, "Oscilloscope.exe"), release_dir)
    shutil.copy2(os.path.join(DIST_DIR, "WaveformSender.exe"), release_dir)

    # 复制说明文件
    readme_src = os.path.join(os.path.dirname(__file__), "README.md")
    if os.path.exists(readme_src):
        shutil.copy2(readme_src, release_dir)

    # 创建启动说明 (txt)
    help_txt = """简易示波器 - 使用说明
============================

1. 先运行 WaveformSender.exe（波形发生器）
   -> 在窗口中输入 1/2/3 切换波形
   -> 输入 q 退出

2. 再运行 Oscilloscope.exe（示波器）
   -> 点击"连接"按钮即可看到波形
   -> 右侧面板可调节时基、电压、触发电平

无需安装 Python，双击即可运行！
"""
    with open(os.path.join(release_dir, "使用说明.txt"), "w", encoding="utf-8") as f:
        f.write(help_txt)

    print()
    print("=" * 50)
    print(f"  发布包已创建:")
    print(f"  {release_dir}")
    print("=" * 50)
    print()
    print("  文件列表:")
    for f in os.listdir(release_dir):
        size = os.path.getsize(os.path.join(release_dir, f)) // 1024
        print(f"    {f}  ({size} KB)")


def main():
    print()
    print("=" * 50)
    print("  简易示波器 - 打包工具")
    print("=" * 50)
    print()

    clean()
    os.makedirs(DIST_DIR, exist_ok=True)

    try:
        build_oscilloscope()
        build_sender()
        create_distribution()

        # 清理临时文件
        clean()

        print()
        print("  OK - 打包成功！发布包位于 dist/简易示波器_发布版/ 目录")
        print()
    except subprocess.CalledProcessError as e:
        print(f"  打包失败: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"  错误: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()