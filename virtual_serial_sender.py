"""
虚拟波形发送器 - 通过 TCP 发送三种测试波形
可在运行中输入数字 1/2/3 实时切换波形

使用方法:
  1. 运行本脚本:   python virtual_serial_sender.py
  2. 运行示波器:   python oscilloscope_tcp.py
  3. 在示波器界面点击「连接」
  4. 在本脚本窗口输入 1/2/3 切换波形
"""

import sys
import time
import math
import threading
import queue


# ==================== 波形参数 ====================
FREQ = 2.0       # 频率 (Hz)
AMP = 100        # 振幅
OFFSET = 128     # 直流偏置
DT = 0.002       # 采样间隔 (秒)，对应 500 采样点/秒
SAMPLES_PER_LINE = 20  # 每行发送的采样点数


# ==================== 波形生成 ====================

WAVES = {
    1: "正弦波",
    2: "方波",
    3: "三角波",
}


def generate_waveform(t, wave_id):
    """生成三种波形: 1=正弦波, 2=方波, 3=三角波"""
    if wave_id == 1:
        # 正弦波
        return OFFSET + AMP * math.sin(2 * math.pi * FREQ * t)
    elif wave_id == 2:
        # 方波
        return OFFSET + AMP * (1 if math.sin(2 * math.pi * FREQ * t) >= 0 else -1)
    elif wave_id == 3:
        # 三角波
        phase = (t * FREQ) % 1.0
        return OFFSET + AMP * (4 * abs(phase - 0.5) - 1)
    return OFFSET


# ==================== 键盘输入监听 ====================

def input_listener(wave_state):
    """后台线程：监听键盘输入，更新当前波形 ID"""
    print("")
    print("  ┌─────────────────────────────────┐")
    print("  │  输入数字切换波形:               │")
    print("  │    [1] 正弦波                    │")
    print("  │    [2] 方波                      │")
    print("  │    [3] 三角波                    │")
    print("  └─────────────────────────────────┘")
    print("")
    while True:
        try:
            cmd = sys.stdin.readline().strip()
            if cmd in ("1", "2", "3"):
                wave_state["id"] = int(cmd)
                print(f"  >>> 切换至: {WAVES[int(cmd)]}")
            elif cmd in ("q", "quit", "exit"):
                print("  收到退出指令，正在停止...")
                wave_state["running"] = False
                break
        except (EOFError, OSError):
            break


# ==================== TCP 桥接服务器 ====================

def run_tcp_bridge_server():
    """
    启动 TCP 服务器，持续发送波形数据。
    通过后台线程监听键盘输入，支持实时切换波形。
    """
    import socket

    HOST = "127.0.0.1"
    PORT = 9876

    # 共享波形状态（线程安全用普通变量，因为 GIL + 简单赋值）
    wave_state = {"id": 1, "running": True}

    # 启动键盘监听线程
    listener = threading.Thread(target=input_listener, args=(wave_state,), daemon=True)
    listener.start()

    # 启动 TCP 服务器
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)
    server.settimeout(1.0)

    print("=" * 55)
    print("  虚拟波形发送器 - TCP 服务器")
    print(f"  监听: {HOST}:{PORT}")
    print("  请另开窗口运行示波器: python oscilloscope_tcp.py")
    print("=" * 55)

    t = 0.0
    client_conn = None

    try:
        while wave_state["running"]:
            # 等待客户端连接
            if client_conn is None:
                try:
                    client_conn, addr = server.accept()
                    print(f"\n  ✅ 示波器已连接: {addr}")
                    t = 0.0  # 重置时间，波形从头开始
                except socket.timeout:
                    continue

            # 生成并发送波形数据
            wave_id = wave_state["id"]
            samples = []
            for _ in range(SAMPLES_PER_LINE):
                val = generate_waveform(t, wave_id)
                samples.append(f"{val:.1f}")
                t += DT

            line = ",".join(samples) + "\n"
            try:
                client_conn.sendall(line.encode())
            except (BrokenPipeError, ConnectionResetError, OSError):
                print("  ⚠ 示波器已断开，等待重新连接...")
                client_conn = None
                continue

            time.sleep(DT * SAMPLES_PER_LINE)

    except KeyboardInterrupt:
        print("\n  收到 Ctrl+C，正在停止...")
    finally:
        wave_state["running"] = False
        if client_conn:
            try:
                client_conn.close()
            except Exception:
                pass
        server.close()
        print("  服务器已停止。")


# ==================== 入口 ====================

def main():
    print("=" * 55)
    print("  简易示波器 - 虚拟波形发送器")
    print("=" * 55)
    run_tcp_bridge_server()


if __name__ == "__main__":
    main()