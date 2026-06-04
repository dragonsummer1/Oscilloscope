"""
简易示波器 - 通过串口接收数据并实时显示波形
串口数据格式：每行以逗号分隔的采样值，例如: 128,256,512,768,900,800,600,300,128
支持多通道（每行一个通道的值），单通道模式（每行多个值作为连续采样点）
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import queue
import time
from collections import deque

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
import matplotlib.animation as animation

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None


class SerialReader(threading.Thread):
    """串口读取线程，持续从串口读取数据并放入队列"""

    def __init__(self, port, baudrate, data_queue, max_points=1000):
        super().__init__(daemon=True)
        self.port = port
        self.baudrate = baudrate
        self.data_queue = data_queue
        self.max_points = max_points
        self.running = False
        self.ser = None

    def run(self):
        self.running = True
        try:
            self.ser = serial.Serial(self.port, self.baudrate, timeout=0.1)
            while self.running:
                try:
                    line = self.ser.readline()
                    if line:
                        decoded = line.decode("utf-8", errors="ignore").strip()
                        if decoded:
                            self.data_queue.put(decoded)
                except (serial.SerialException, OSError):
                    break
                except Exception:
                    continue
        except Exception as e:
            self.data_queue.put(f"__ERROR__:{e}")

    def stop(self):
        self.running = False
        if self.ser and self.ser.is_open:
            try:
                self.ser.close()
            except Exception:
                pass


class OscilloscopeApp:
    """示波器主应用"""

    def __init__(self, root):
        self.root = root
        self.root.title("简易示波器 - 串口波形显示")
        self.root.geometry("1100x750")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # 数据缓存
        self.max_points = 1000
        self.data_buffers = {}       # channel_index -> deque
        self.channel_count = 1       # 通道数
        self.single_channel_mode = True  # True: 每行多个值=连续采样点; False: 每行一个值=多通道
        self.data_queue = queue.Queue()
        self.reader = None
        self.paused = False

        # 通道颜色
        self.channel_colors = ["#00FF00", "#FF4444", "#44AAFF", "#FFAA00",
                               "#FF00FF", "#00FFFF", "#FFFF00", "#FFFFFF"]

        # 构建界面
        self._build_control_panel()
        self._build_plot()
        self._setup_animation()

        # 定时处理串口数据
        self.root.after(50, self._process_serial_data)

    # ==================== 控制面板 ====================

    def _build_control_panel(self):
        panel = tk.Frame(self.root, bg="#2d2d2d")
        panel.pack(side=tk.TOP, fill=tk.X, padx=4, pady=2)

        # ---- 串口设置 ----
        tk.Label(panel, text="串口:", fg="#cccccc", bg="#2d2d2d").pack(side=tk.LEFT, padx=(4, 2))
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(panel, textvariable=self.port_var, width=12, state="readonly")
        self.port_combo.pack(side=tk.LEFT, padx=2)
        self._refresh_ports()

        tk.Label(panel, text="波特率:", fg="#cccccc", bg="#2d2d2d").pack(side=tk.LEFT, padx=(8, 2))
        self.baud_var = tk.StringVar(value="115200")
        baud_combo = ttk.Combobox(panel, textvariable=self.baud_var, width=10,
                                  values=["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"])
        baud_combo.pack(side=tk.LEFT, padx=2)

        # 连接按钮
        self.btn_connect = tk.Button(panel, text="连接", command=self.toggle_connect,
                                     bg="#4a4a4a", fg="#ffffff", width=6)
        self.btn_connect.pack(side=tk.LEFT, padx=(8, 2))

        tk.Button(panel, text="刷新串口", command=self._refresh_ports,
                  bg="#4a4a4a", fg="#cccccc", width=7).pack(side=tk.LEFT, padx=2)

        # 分隔
        ttk.Separator(panel, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=4)

        # ---- 数据模式 ----
        tk.Label(panel, text="模式:", fg="#cccccc", bg="#2d2d2d").pack(side=tk.LEFT, padx=(4, 2))
        self.mode_var = tk.StringVar(value="单通道(行内采样)")
        mode_combo = ttk.Combobox(panel, textvariable=self.mode_var, width=16, state="readonly",
                                  values=["单通道(行内采样)", "多通道(每行一值)"])
        mode_combo.pack(side=tk.LEFT, padx=2)
        mode_combo.bind("<<ComboboxSelected>>", self._on_mode_change)

        tk.Label(panel, text="缓冲点数:", fg="#cccccc", bg="#2d2d2d").pack(side=tk.LEFT, padx=(8, 2))
        self.buffer_var = tk.StringVar(value="1000")
        buffer_combo = ttk.Combobox(panel, textvariable=self.buffer_var, width=7,
                                    values=["500", "1000", "2000", "5000", "10000"])
        buffer_combo.pack(side=tk.LEFT, padx=2)
        buffer_combo.bind("<<ComboboxSelected>>", self._on_buffer_change)

        # ---- 控制按钮 ----
        ttk.Separator(panel, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8, pady=4)

        self.btn_pause = tk.Button(panel, text="暂停", command=self.toggle_pause,
                                   bg="#4a4a4a", fg="#cccccc", width=6)
        self.btn_pause.pack(side=tk.LEFT, padx=2)

        tk.Button(panel, text="清除", command=self.clear_data,
                  bg="#4a4a4a", fg="#cccccc", width=6).pack(side=tk.LEFT, padx=2)

        tk.Button(panel, text="截图保存", command=self.save_screenshot,
                  bg="#4a4a4a", fg="#cccccc", width=7).pack(side=tk.LEFT, padx=2)

        # ---- 状态栏 ----
        self.status_label = tk.Label(panel, text="● 未连接", fg="#ff6666", bg="#2d2d2d")
        self.status_label.pack(side=tk.RIGHT, padx=8)

        self.fps_label = tk.Label(panel, text="FPS: --", fg="#888888", bg="#2d2d2d")
        self.fps_label.pack(side=tk.RIGHT, padx=8)

    def _refresh_ports(self):
        ports = []
        if serial:
            ports = [p.device for p in serial.tools.list_ports.comports()]
        if not ports:
            ports = ["(无可用串口)"]
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    # ==================== 绘图区 ====================

    def _build_plot(self):
        self.fig = Figure(figsize=(10, 5), facecolor="#1a1a1a")
        self.ax = self.fig.add_subplot(111)
        self.ax.set_facecolor("#0d0d0d")

        # 网格
        self.ax.grid(True, color="#333333", linewidth=0.5, linestyle="-")
        self.ax.set_xlim(0, self.max_points)
        self.ax.set_ylim(0, 256)
        self.ax.tick_params(colors="#666666", labelsize=8)

        # 坐标轴标签
        self.ax.set_xlabel("采样点", color="#888888", fontsize=9)
        self.ax.set_ylabel("数值", color="#888888", fontsize=9)
        self.ax.set_title("串口波形显示", color="#cccccc", fontsize=11)

        # 边框颜色
        for spine in self.ax.spines.values():
            spine.set_color("#444444")

        # 初始线条（后续动态创建）
        self.lines = []
        self._update_lines()

        # 嵌入 tkinter
        canvas_frame = tk.Frame(self.root, bg="#1a1a1a")
        canvas_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.canvas = FigureCanvasTkAgg(self.fig, master=canvas_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # matplotlib 工具栏
        toolbar_frame = tk.Frame(canvas_frame, bg="#2d2d2d")
        toolbar_frame.pack(side=tk.BOTTOM, fill=tk.X)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

    def _update_lines(self):
        """根据通道数创建/更新绘图线条"""
        # 清除旧线条
        for line in self.lines:
            line.remove()
        self.lines.clear()

        # 更新图例显示
        count = self.channel_count
        for i in range(count):
            color = self.channel_colors[i % len(self.channel_colors)]
            label = f"CH{i + 1}" if count > 1 else "信号"
            (line,) = self.ax.plot([], [], color=color, linewidth=1.2, label=label)
            self.lines.append(line)

        if count > 1:
            self.ax.legend(loc="upper right", fontsize=8,
                           facecolor="#2d2d2d", edgecolor="#555555",
                           labelcolor="#cccccc")

        # 确保数据缓存匹配通道数
        existing = list(self.data_buffers.keys())
        for i in range(count):
            if i not in self.data_buffers:
                self.data_buffers[i] = deque(maxlen=self.max_points)
        for k in existing:
            if k >= count:
                del self.data_buffers[k]

    # ==================== 动画 ====================

    def _setup_animation(self):
        self.frame_count = 0
        self.last_fps_time = time.time()
        self.ani = animation.FuncAnimation(
            self.fig, self._animate, interval=30,
            blit=False, cache_frame_data=False
        )

    def _animate(self, frame):
        """matplotlib 动画回调，更新绘图"""
        if self.paused:
            return self.lines

        for i, line in enumerate(self.lines):
            buf = self.data_buffers.get(i, deque())
            if buf:
                x = np.arange(len(buf))
                y = np.array(buf)
                line.set_data(x, y)
            else:
                line.set_data([], [])

        # 动态调整 x 轴范围
        max_len = max((len(self.data_buffers.get(i, deque())) for i in range(self.channel_count)), default=0)
        if max_len > 0:
            self.ax.set_xlim(0, max(self.max_points, max_len))

        # 动态调整 y 轴范围
        all_vals = []
        for i in range(self.channel_count):
            buf = self.data_buffers.get(i, deque())
            if buf:
                all_vals.extend(buf)
        if all_vals:
            y_min, y_max = min(all_vals), max(all_vals)
            margin = max((y_max - y_min) * 0.1, 1)
            self.ax.set_ylim(y_min - margin, y_max + margin)

        # FPS 统计
        self.frame_count += 1
        now = time.time()
        if now - self.last_fps_time >= 1.0:
            fps = self.frame_count / (now - self.last_fps_time)
            self.fps_label.config(text=f"FPS: {fps:.0f}")
            self.frame_count = 0
            self.last_fps_time = now

        return self.lines

    # ==================== 串口数据处理 ====================

    def _process_serial_data(self):
        """定时从队列取出串口数据并解析"""
        try:
            while True:
                raw = self.data_queue.get_nowait()
                if raw.startswith("__ERROR__:"):
                    err = raw.split(":", 1)[1]
                    self.root.after(0, lambda e=err: self._on_serial_error(e))
                    continue
                if self.paused:
                    continue
                self._parse_line(raw)
        except queue.Empty:
            pass
        finally:
            self.root.after(50, self._process_serial_data)

    def _parse_line(self, line):
        """解析一行串口数据"""
        try:
            parts = [p.strip() for p in line.split(",") if p.strip()]
            if not parts:
                return

            values = []
            for p in parts:
                try:
                    values.append(float(p))
                except ValueError:
                    continue

            if not values:
                return

            if self.single_channel_mode:
                # 单通道模式：该行所有值追加到 CH0
                buf = self.data_buffers.get(0)
                if buf is not None:
                    for v in values:
                        buf.append(v)
            else:
                # 多通道模式：每行每个值对应一个通道
                for i, v in enumerate(values):
                    if i >= self.channel_count:
                        # 动态扩展通道
                        self.root.after(0, self._expand_channels, i + 1)
                    buf = self.data_buffers.get(i)
                    if buf is not None:
                        buf.append(v)
        except Exception:
            pass

    def _expand_channels(self, new_count):
        """动态增加通道数"""
        if new_count > self.channel_count:
            self.channel_count = new_count
            self._update_lines()

    # ==================== 按钮事件 ====================

    def toggle_connect(self):
        if self.reader and self.reader.running:
            self._disconnect()
        else:
            self._connect()

    def _connect(self):
        if serial is None:
            messagebox.showerror("错误", "未安装 pyserial 库\n请运行: pip install pyserial")
            return

        port = self.port_var.get()
        if not port or port == "(无可用串口)":
            messagebox.showwarning("提示", "请先选择一个串口")
            return

        try:
            baudrate = int(self.baud_var.get())
        except ValueError:
            messagebox.showerror("错误", "波特率格式错误")
            return

        try:
            self.max_points = int(self.buffer_var.get())
        except ValueError:
            self.max_points = 1000

        # 更新 deque maxlen
        for buf in self.data_buffers.values():
            new_buf = deque(buf, maxlen=self.max_points)
            buf.clear()
            buf.extend(new_buf)

        self.reader = SerialReader(port, baudrate, self.data_queue, self.max_points)
        self.reader.start()

        self.btn_connect.config(text="断开", bg="#cc4444")
        self.port_combo.config(state="disabled")
        self.status_label.config(text=f"● 已连接 {port} @ {baudrate}", fg="#66ff66")
        self.root.title(f"简易示波器 - {port} @ {baudrate}")

    def _disconnect(self):
        if self.reader:
            self.reader.stop()
            self.reader = None
        self.btn_connect.config(text="连接", bg="#4a4a4a")
        self.port_combo.config(state="readonly")
        self.status_label.config(text="● 未连接", fg="#ff6666")
        self.root.title("简易示波器 - 串口波形显示")

    def toggle_pause(self):
        self.paused = not self.paused
        self.btn_pause.config(
            text="继续" if self.paused else "暂停",
            bg="#cc8844" if self.paused else "#4a4a4a"
        )

    def clear_data(self):
        for buf in self.data_buffers.values():
            buf.clear()

    def save_screenshot(self):
        from tkinter.filedialog import asksaveasfilename
        path = asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("所有文件", "*.*")]
        )
        if path:
            self.fig.savefig(path, dpi=150, facecolor=self.fig.get_facecolor())
            messagebox.showinfo("提示", f"截图已保存到:\n{path}")

    def _on_mode_change(self, event=None):
        mode = self.mode_var.get()
        if "单通道" in mode:
            self.single_channel_mode = True
            self.channel_count = 1
        else:
            self.single_channel_mode = False
            self.channel_count = 1  # 动态扩展
        self._update_lines()

    def _on_buffer_change(self, event=None):
        try:
            self.max_points = int(self.buffer_var.get())
            for key in self.data_buffers:
                old = self.data_buffers[key]
                new_buf = deque(old, maxlen=self.max_points)
                self.data_buffers[key] = new_buf
            self.ax.set_xlim(0, self.max_points)
        except ValueError:
            pass

    def _on_serial_error(self, err_msg):
        messagebox.showerror("串口错误", f"串口异常:\n{err_msg}")
        self._disconnect()

    def on_close(self):
        if self.reader and self.reader.running:
            self.reader.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = OscilloscopeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()