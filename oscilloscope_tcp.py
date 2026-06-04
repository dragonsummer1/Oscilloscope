"""
简易示波器 (TCP版) - 专业UI风格
通过 TCP Socket 接收数据并实时显示波形

使用方法:
  1. 先运行发送器: python virtual_serial_sender.py
  2. 再运行示波器: python oscilloscope_tcp.py
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import queue
import time
import socket
import math
from collections import deque

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.animation as animation


# ==================== 配色方案 ====================
COLORS = {
    "bg":        "#1a1a2e",
    "panel":     "#16213e",
    "panel2":    "#0f3460",
    "accent":    "#00ff88",
    "text":      "#e0e0e0",
    "text_dim":   "#888888",
    "grid_major": "#2a2a4a",
    "grid_minor": "#1e1e3a",
    "plot_bg":   "#0a0a1a",
    "btn":       "#1e3a5f",
    "btn_hover": "#2a4a7a",
    "btn_red":   "#cc4444",
    "btn_green": "#33aa55",
    "btn_yellow":"#cc8833",
    "ch1":       "#00ff88",
    "ch2":       "#ff6644",
    "ch3":       "#44aaff",
    "ch4":       "#ffcc00",
    "status_ok": "#00ff88",
    "status_err":"#ff4444",
    "trigger":   "#ffdd00",
}

CHANNEL_COLORS = [COLORS["ch1"], COLORS["ch2"], COLORS["ch3"], COLORS["ch4"]]


# ==================== 网格参数（模拟真实示波器） ====================
H_DIV = 10   # 水平格数
V_DIV = 8    # 垂直格数
MINOR_PER_DIV = 5  # 每格子刻度数


# ==================== TCP 数据读取线程 ====================

class TCPDataReader(threading.Thread):
    """TCP 数据读取线程"""

    def __init__(self, host, port, data_queue):
        super().__init__(daemon=True)
        self.host = host
        self.port = port
        self.data_queue = data_queue
        self.running = False
        self.sock = None

    def run(self):
        self.running = True
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(5)
            self.sock.connect((self.host, self.port))
            self.sock.settimeout(0.1)
            buf = b""
            while self.running:
                try:
                    data = self.sock.recv(4096)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        decoded = line.decode("utf-8", errors="ignore").strip()
                        if decoded:
                            self.data_queue.put(decoded)
                except socket.timeout:
                    continue
                except (ConnectionResetError, BrokenPipeError, OSError):
                    break
        except Exception as e:
            self.data_queue.put(f"__ERROR__:{e}")

    def stop(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass


# ==================== 示波器主应用 ====================

class OscilloscopeApp:
    """示波器主应用 - 专业UI风格"""

    def __init__(self, root):
        self.root = root
        self.root.title("简易示波器")
        self.root.geometry("1200x800")
        self.root.configure(bg=COLORS["bg"])
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # ---- 数据状态 ----
        self.max_points = 1000
        self.data_buffers = {0: deque(maxlen=self.max_points)}
        self.channel_count = 1
        self.single_channel_mode = True
        self.data_queue = queue.Queue()
        self.reader = None
        self.paused = False

        # ---- 时基/电压控制 ----
        self.time_div_index = 4     # 索引映射到 time_div_values
        self.time_div_values = [
            "1ms", "2ms", "5ms", "10ms", "20ms", "50ms",
            "100ms", "200ms", "500ms", "1s"
        ]
        self.time_div_ms = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]

        self.volt_div_index = 2
        self.volt_div_values = ["0.1V", "0.2V", "0.5V", "1V", "2V", "5V", "10V"]
        # ADC 值范围 0~256，映射到电压
        self.volt_div_scales = [  # 每格对应的 ADC 值
            256 / 8 * 0.1, 256 / 8 * 0.2, 256 / 8 * 0.5,
            256 / 8 * 1,   256 / 8 * 2,   256 / 8 * 5,
            256 / 8 * 10
        ]
        # 简化：直接用 ADC 值范围
        # 每格 = 32 ADC (256/8), 对应 volt_div_scales[2] = 16 (0.5V 档)

        self.y_offset = 0      # 垂直偏移 (ADC 值)
        self.trigger_mode = "auto"  # auto / normal
        self.trigger_level = 128
        self.trigger_ch = 0

        # ---- 测量数据 ----
        self.measurements = {
            "freq": 0, "period": 0,
            "vpp": 0, "vmax": 0, "vmin": 0, "vavg": 0
        }

        # ---- 构建界面 ----
        self._build_top_bar()
        self._build_plot_area()
        self._build_control_bar()
        self._build_status_bar()
        self._setup_animation()
        self.root.after(50, self._process_data)
        self.root.after(1000, self._update_measurements_loop)

    # ==================== 顶部工具栏 ====================

    def _build_top_bar(self):
        """顶部工具栏：连接设置 + 模式选择 + 通道控制"""
        bar = tk.Frame(self.root, bg=COLORS["panel"], height=40)
        bar.pack(side=tk.TOP, fill=tk.X)
        bar.pack_propagate(False)

        # -- 连接区 --
        sec = tk.Frame(bar, bg=COLORS["panel"])
        sec.pack(side=tk.LEFT, padx=8, pady=4)
        self._make_label(sec, "主机:", 0, 0)
        e = tk.Entry(sec, textvariable=tk.StringVar(value="127.0.0.1"),
                     width=10, bg=COLORS["panel2"], fg=COLORS["text"],
                     insertbackground=COLORS["text"], relief=tk.FLAT, bd=4)
        self.host_var = e
        e.grid(row=0, column=1, padx=2)

        self._make_label(sec, "端口:", 0, 2)
        e = tk.Entry(sec, textvariable=tk.StringVar(value="9876"),
                     width=6, bg=COLORS["panel2"], fg=COLORS["text"],
                     insertbackground=COLORS["text"], relief=tk.FLAT, bd=4)
        self.port_var = e
        e.grid(row=0, column=3, padx=2)

        self.btn_connect = self._make_button(sec, "连接", self.toggle_connect,
                                              width=6, row=0, col=4, padx=4)

        # -- 模式区 --
        sec2 = tk.Frame(bar, bg=COLORS["panel"])
        sec2.pack(side=tk.LEFT, padx=12, pady=4)
        self._make_label(sec2, "模式:", 0, 0)
        mode_box = ttk.Combobox(sec2, values=["单通道", "多通道"],
                                state="readonly", width=8, height=4)
        mode_box.set("单通道")
        mode_box.bind("<<ComboboxSelected>>", self._on_mode_change)
        self.mode_combo = mode_box
        mode_box.grid(row=0, column=1, padx=2)

        # -- 通道按钮 --
        self.ch_buttons = {}
        ch_frame = tk.Frame(bar, bg=COLORS["panel"])
        ch_frame.pack(side=tk.RIGHT, padx=8, pady=4)
        for i, color in enumerate(CHANNEL_COLORS):
            btn = tk.Button(ch_frame, text=f"CH{i+1}",
                            bg=color, fg="#000000", font=("Segoe UI", 8, "bold"),
                            relief=tk.FLAT, bd=2, width=4,
                            command=lambda ch=i: self._toggle_channel(ch))
            btn.pack(side=tk.LEFT, padx=1)
            btn.config(state="disabled" if i > 0 else "normal")
            self.ch_buttons[i] = btn

    # ==================== 绘图区（专业示波器网格） ====================

    def _build_plot_area(self):
        """绘图区域 + 测量值 overlay"""
        container = tk.Frame(self.root, bg=COLORS["bg"])
        container.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Matplotlib figure
        self.fig = Figure(figsize=(12, 6), facecolor=COLORS["plot_bg"], dpi=100)
        self.ax = self.fig.add_axes([0.06, 0.08, 0.68, 0.84])

        # 背景色
        self.ax.set_facecolor(COLORS["plot_bg"])

        # 专业示波器网格
        self._setup_oscilloscope_grid()

        # 坐标轴隐藏
        self.ax.set_xticklabels([])
        self.ax.set_yticklabels([])
        self.ax.tick_params(length=0)
        for spine in self.ax.spines.values():
            spine.set_color("#333355")
            spine.set_linewidth(0.8)

        # 标题（显示时基和电压信息）
        self.plot_title = self.ax.set_title("", color=COLORS["text_dim"],
                                             fontsize=9, loc="left", pad=6)

        # 波形线条
        self.lines = []
        self._init_lines()

        # 触发标识线
        (self.trigger_line,) = self.ax.plot([0, 1], [self.trigger_level, self.trigger_level],
                                             color=COLORS["trigger"], linewidth=0.8,
                                             linestyle="--", alpha=0.6)

        # 嵌入 canvas
        canvas_frame = tk.Frame(container, bg=COLORS["bg"])
        canvas_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas = FigureCanvasTkAgg(self.fig, master=canvas_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # -- 右侧测量面板 --
        self._build_measure_panel(container)

    def _setup_oscilloscope_grid(self):
        """设置专业示波器风格网格"""
        self.ax.set_xlim(0, H_DIV)
        self.ax.set_ylim(0, V_DIV)

        # 主网格线 (粗)
        for i in range(H_DIV + 1):
            self.ax.axvline(i, color=COLORS["grid_major"], linewidth=0.6)
        for i in range(V_DIV + 1):
            self.ax.axhline(i, color=COLORS["grid_major"], linewidth=0.6)

        # 子网格线 (细)
        for i in range(H_DIV * MINOR_PER_DIV + 1):
            x = i / MINOR_PER_DIV
            if i % MINOR_PER_DIV != 0:
                self.ax.axvline(x, color=COLORS["grid_minor"], linewidth=0.3)
        for i in range(V_DIV * MINOR_PER_DIV + 1):
            y = i / MINOR_PER_DIV
            if i % MINOR_PER_DIV != 0:
                self.ax.axhline(y, color=COLORS["grid_minor"], linewidth=0.3)

    def _init_lines(self):
        """初始化波形线条"""
        count = self.channel_count
        for i in range(count):
            color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
            (line,) = self.ax.plot([], [], color=color, linewidth=1.5, alpha=0.95)
            self.lines.append(line)

    # ==================== 右侧测量面板 ====================

    def _build_measure_panel(self, parent):
        """右侧测量结果显示面板"""
        panel = tk.Frame(parent, bg=COLORS["panel"], width=220)
        panel.pack(side=tk.RIGHT, fill=tk.Y)
        panel.pack_propagate(False)

        # 标题
        tk.Label(panel, text="📊 测量结果", bg=COLORS["panel"],
                 fg=COLORS["accent"], font=("Segoe UI", 11, "bold")).pack(pady=(12, 6))

        # 测量项
        self.meas_labels = {}
        items = [
            ("频率", "freq", "Hz"),
            ("周期", "period", "ms"),
            ("峰峰值", "vpp", ""),
            ("最大值", "vmax", ""),
            ("最小值", "vmin", ""),
            ("平均值", "vavg", ""),
        ]
        for name, key, unit in items:
            frame = tk.Frame(panel, bg=COLORS["panel"])
            frame.pack(fill=tk.X, padx=12, pady=3)
            tk.Label(frame, text=name, bg=COLORS["panel"], fg=COLORS["text_dim"],
                     font=("Segoe UI", 9), anchor="w", width=8).pack(side=tk.LEFT)
            val = tk.Label(frame, text="--", bg=COLORS["panel"], fg=COLORS["accent"],
                           font=("Segoe UI", 10, "bold"), anchor="e")
            val.pack(side=tk.RIGHT)
            self.meas_labels[key] = (val, unit)

        # 分隔线
        ttk.Separator(panel, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=12, pady=8)

        # 时基控制
        tk.Label(panel, text="⏱ 时基控制", bg=COLORS["panel"],
                 fg=COLORS["text"], font=("Segoe UI", 10, "bold")).pack(pady=(0, 6))

        self._make_arrow_control(panel, self.time_div_index, "time",
                                 "时基", self.time_div_values)

        # 电压控制
        tk.Label(panel, text="⚡ 电压控制", bg=COLORS["panel"],
                 fg=COLORS["text"], font=("Segoe UI", 10, "bold")).pack(pady=(12, 6))

        self._make_arrow_control(panel, self.volt_div_index, "volt",
                                 "垂直", self.volt_div_values)

        # 触发控制
        tk.Label(panel, text="⚡ 触发", bg=COLORS["panel"],
                 fg=COLORS["text"], font=("Segoe UI", 10, "bold")).pack(pady=(12, 6))

        trig_frame = tk.Frame(panel, bg=COLORS["panel"])
        trig_frame.pack(pady=4)
        modes = [("自动", "auto"), ("正常", "normal")]
        self.trigger_mode_var = tk.StringVar(value="自动")
        for text, val in modes:
            btn = tk.Radiobutton(trig_frame, text=text, variable=self.trigger_mode_var,
                                 value=text, bg=COLORS["panel"], fg=COLORS["text"],
                                 selectcolor=COLORS["panel2"],
                                 activebackground=COLORS["panel"],
                                 activeforeground=COLORS["accent"],
                                 command=lambda v=val: self._set_trigger_mode(v))
            btn.pack(side=tk.LEFT, padx=4)

        # 触发电平滑块
        tk.Label(panel, text="触发电平", bg=COLORS["panel"],
                 fg=COLORS["text_dim"], font=("Segoe UI", 8)).pack()
        level_var = tk.DoubleVar(value=self.trigger_level)
        self.trigger_level_var = level_var
        slider = tk.Scale(panel, from_=0, to=256, orient=tk.HORIZONTAL,
                          variable=level_var, bg=COLORS["panel"],
                          fg=COLORS["trigger"], troughcolor=COLORS["panel2"],
                          activebackground=COLORS["accent"],
                          highlightthickness=0, length=160,
                          command=self._on_trigger_level_change)
        slider.pack(pady=(0, 8))

        # 底部按钮
        ttk.Separator(panel, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=12, pady=8)
        btn_frame = tk.Frame(panel, bg=COLORS["panel"])
        btn_frame.pack(pady=6)
        tk.Button(btn_frame, text="⏸ 暂停", command=self.toggle_pause,
                  bg=COLORS["btn"], fg=COLORS["text"], relief=tk.FLAT, bd=2,
                  width=8).pack(side=tk.LEFT, padx=2)
        tk.Button(btn_frame, text="🗑 清除", command=self.clear_data,
                  bg=COLORS["btn"], fg=COLORS["text"], relief=tk.FLAT, bd=2,
                  width=8).pack(side=tk.LEFT, padx=2)
        tk.Button(btn_frame, text="💾 截图", command=self.save_screenshot,
                  bg=COLORS["btn"], fg=COLORS["text"], relief=tk.FLAT, bd=2,
                  width=8).pack(side=tk.LEFT, padx=2)

    def _make_arrow_control(self, parent, idx, prefix, label, values):
        """创建带箭头的数值选择控件"""
        frame = tk.Frame(parent, bg=COLORS["panel"])
        frame.pack(pady=4)

        btn_left = tk.Button(frame, text="◀", command=lambda: self._arrow_down(prefix),
                              bg=COLORS["panel2"], fg=COLORS["text"], relief=tk.FLAT,
                              bd=2, width=3)
        btn_left.pack(side=tk.LEFT)

        val_label = tk.Label(frame, text=values[idx], bg=COLORS["panel"],
                              fg=COLORS["accent"], font=("Segoe UI", 12, "bold"),
                              width=8)
        val_label.pack(side=tk.LEFT, padx=4)
        setattr(self, f"{prefix}_label", val_label)

        btn_right = tk.Button(frame, text="▶", command=lambda: self._arrow_up(prefix),
                               bg=COLORS["panel2"], fg=COLORS["text"], relief=tk.FLAT,
                               bd=2, width=3)
        btn_right.pack(side=tk.LEFT)

    def _arrow_down(self, prefix):
        if prefix == "time":
            self.time_div_index = max(0, self.time_div_index - 1)
            self.time_label.config(text=self.time_div_values[self.time_div_index])
        elif prefix == "volt":
            self.volt_div_index = max(0, self.volt_div_index - 1)
            self.volt_label.config(text=self.volt_div_values[self.volt_div_index])

    def _arrow_up(self, prefix):
        if prefix == "time":
            self.time_div_index = min(len(self.time_div_values) - 1, self.time_div_index + 1)
            self.time_label.config(text=self.time_div_values[self.time_div_index])
        elif prefix == "volt":
            self.volt_div_index = min(len(self.volt_div_values) - 1, self.volt_div_index + 1)
            self.volt_label.config(text=self.volt_div_values[self.volt_div_index])

    def _set_trigger_mode(self, mode):
        self.trigger_mode = mode

    def _on_trigger_level_change(self, val):
        try:
            self.trigger_level = float(val)
            # 更新触发线位置
            y = self.trigger_level / self._get_volt_scale_per_div() * V_DIV / 2
            # 简化处理
        except Exception:
            pass

    # ==================== 底部控制栏 ====================

    def _build_control_bar(self):
        """底部控制栏：连接状态 / 信息"""
        bar = tk.Frame(self.root, bg=COLORS["panel"], height=28)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        bar.pack_propagate(False)

        self.status_led = tk.Canvas(bar, width=12, height=12, bg=COLORS["panel"],
                                     highlightthickness=0)
        self.status_led.pack(side=tk.LEFT, padx=(8, 2), pady=6)
        self.led = self.status_led.create_oval(2, 2, 10, 10, fill=COLORS["status_err"],
                                                outline="")

        self.status_label = tk.Label(bar, text="未连接", fg=COLORS["status_err"],
                                      bg=COLORS["panel"], font=("Segoe UI", 9))
        self.status_label.pack(side=tk.LEFT, padx=2)

        self.info_label = tk.Label(bar, text="", fg=COLORS["text_dim"],
                                    bg=COLORS["panel"], font=("Segoe UI", 9))
        self.info_label.pack(side=tk.RIGHT, padx=8)

        self.fps_label = tk.Label(bar, text="FPS: --", fg=COLORS["text_dim"],
                                   bg=COLORS["panel"], font=("Segoe UI", 9))
        self.fps_label.pack(side=tk.RIGHT, padx=8)

    def _build_status_bar(self):
        pass  # 已在 _build_control_bar 中实现

    # ==================== UI 工具方法 ====================

    def _make_label(self, parent, text, row, col, **kwargs):
        lbl = tk.Label(parent, text=text, bg=COLORS["panel"],
                        fg=COLORS["text_dim"], font=("Segoe UI", 9))
        lbl.grid(row=row, column=col, padx=kwargs.get("padx", 2), sticky="e")
        return lbl

    def _make_button(self, parent, text, cmd, row, col, **kwargs):
        btn = tk.Button(parent, text=text, command=cmd,
                         bg=COLORS["btn"], fg=COLORS["text"],
                         relief=tk.FLAT, bd=2, font=("Segoe UI", 9),
                         width=kwargs.get("width", 6),
                         activebackground=COLORS["btn_hover"])
        btn.grid(row=row, column=col, padx=kwargs.get("padx", 2))
        return btn

    # ==================== 数据映射 ====================

    def _get_volt_scale_per_div(self):
        """获取每格的 ADC 值范围"""
        idx = self.volt_div_index
        return self.volt_div_scales[idx]

    def _adc_to_grid(self, adc_val):
        """ADC 值 (0~256) 转换为网格坐标 (0~V_DIV)"""
        scale_per_div = self._get_volt_scale_per_div()
        if scale_per_div == 0:
            return V_DIV / 2
        # 映射: 0 ADC -> 0 grid, 256 ADC -> V_DIV * 比例
        # scale_per_div 表示"每格对应多少 ADC 值"
        return adc_val / scale_per_div

    def _grid_to_adc(self, grid_y):
        scale_per_div = self._get_volt_scale_per_div()
        return grid_y * scale_per_div

    def _samples_to_grid(self, samples):
        """将一连串 ADC 采样值映射到网格坐标"""
        return [self._adc_to_grid(v) for v in samples]

    # ==================== 动画 ====================

    def _setup_animation(self):
        self.frame_count = 0
        self.last_fps_time = time.time()
        self.ani = animation.FuncAnimation(
            self.fig, self._animate, interval=30, blit=False, cache_frame_data=False
        )

    def _animate(self, frame):
        """matplotlib 动画回调"""
        if self.paused:
            return self.lines + [self.trigger_line]

        # 更新波形线条
        max_len_display = H_DIV * 100  # 每格显示 100 个采样点

        for i, line in enumerate(self.lines):
            buf = self.data_buffers.get(i, deque())
            if not buf:
                line.set_data([], [])
                continue

            # 取最新的 N 个点
            data = list(buf)[-max_len_display:]
            # 映射到网格
            grid_y = self._samples_to_grid(data)
            # 映射 x: 最后一个在右边界，向左延伸
            n = len(grid_y)
            if n < 2:
                line.set_data([], [])
                continue
            x_start = max(0, H_DIV - n / 100)
            x_vals = np.linspace(x_start, H_DIV, n)
            line.set_data(x_vals, grid_y)

        # 更新触发线
        t_y = self._adc_to_grid(self.trigger_level)
        self.trigger_line.set_data([0, H_DIV], [t_y, t_y])

        # 更新标题（时基/电压信息）
        time_str = self.time_div_values[self.time_div_index]
        volt_str = self.volt_div_values[self.volt_div_index]
        self.plot_title.set_text(f"  ⏱ {time_str}/div   ⚡ {volt_str}/div")

        # FPS
        self.frame_count += 1
        now = time.time()
        if now - self.last_fps_time >= 1.0:
            fps = self.frame_count / (now - self.last_fps_time)
            self.fps_label.config(text=f"FPS: {fps:.0f}")
            self.frame_count = 0
            self.last_fps_time = now

            # 更新状态栏信息
            buf_len = len(self.data_buffers.get(0, deque()))
            self.info_label.config(text=f"缓冲: {buf_len} 点 | {time_str}/div | {volt_str}/div")

        return self.lines + [self.trigger_line]

    # ==================== 数据处理 ====================

    def _process_data(self):
        try:
            while True:
                raw = self.data_queue.get_nowait()
                if raw.startswith("__ERROR__:"):
                    err = raw.split(":", 1)[1]
                    self.root.after(0, lambda e=err: self._on_error(e))
                    continue
                if self.paused:
                    continue
                self._parse_line(raw)
        except queue.Empty:
            pass
        finally:
            self.root.after(50, self._process_data)

    def _parse_line(self, line):
        try:
            parts = [p.strip() for p in line.split(",") if p.strip()]
            values = []
            for p in parts:
                try:
                    values.append(float(p))
                except ValueError:
                    continue
            if not values:
                return

            if self.single_channel_mode:
                buf = self.data_buffers.get(0)
                if buf is not None:
                    for v in values:
                        buf.append(v)
            else:
                for i, v in enumerate(values):
                    if i >= self.channel_count:
                        self.root.after(0, self._expand_channels, i + 1)
                    buf = self.data_buffers.get(i)
                    if buf is not None:
                        buf.append(v)
        except Exception:
            pass

    def _expand_channels(self, new_count):
        if new_count > self.channel_count:
            old_count = self.channel_count
            self.channel_count = new_count
            # 更新线
            for i in range(old_count, new_count):
                if i not in self.data_buffers:
                    self.data_buffers[i] = deque(maxlen=self.max_points)
                color = CHANNEL_COLORS[i % len(CHANNEL_COLORS)]
                (line,) = self.ax.plot([], [], color=color, linewidth=1.5, alpha=0.95)
                self.lines.append(line)
            # 启用通道按钮
            for i in range(new_count):
                if i in self.ch_buttons:
                    self.ch_buttons[i].config(state="normal")

    # ==================== 测量更新 ====================

    def _update_measurements_loop(self):
        """每秒更新一次测量值"""
        if not self.paused:
            self._calc_measurements()
        self.root.after(1000, self._update_measurements_loop)

    def _calc_measurements(self):
        """计算波形测量值"""
        buf = self.data_buffers.get(0, deque())
        if len(buf) < 10:
            return

        data = np.array(buf)
        vmax = float(np.max(data))
        vmin = float(np.min(data))
        vpp = vmax - vmin
        vavg = float(np.mean(data))

        # 频率检测: 过零点检测
        zero = (vmax + vmin) / 2
        crossings = np.where(np.diff((data > zero).astype(int)) > 0)[0]
        freq = 0
        period = 0
        if len(crossings) >= 2:
            # 计算平均周期
            intervals = np.diff(crossings)
            avg_interval = float(np.mean(intervals))
            # 采样率估计: 500 samples/sec (来自发送器)
            sample_rate = 500
            period = avg_interval / sample_rate * 1000  # ms
            freq = 1000 / period if period > 0 else 0

        self.measurements["freq"] = freq
        self.measurements["period"] = period
        self.measurements["vpp"] = vpp
        self.measurements["vmax"] = vmax
        self.measurements["vmin"] = vmin
        self.measurements["vavg"] = vavg

        # 更新界面标签
        for key, (label, unit) in self.meas_labels.items():
            val = self.measurements.get(key, 0)
            if key == "freq":
                text = f"{val:.1f} Hz" if val > 0 else "-- Hz"
            elif key == "period":
                text = f"{val:.1f} ms" if val > 0 else "-- ms"
            elif key == "vpp":
                text = f"{val:.1f}"
            else:
                text = f"{val:.1f}"
            label.config(text=text)

    # ==================== 控制事件 ====================

    def toggle_connect(self):
        if self.reader and self.reader.running:
            self._disconnect()
        else:
            self._connect()

    def _connect(self):
        host = self.host_var.get().strip()
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("错误", "端口号格式错误")
            return

        self.reader = TCPDataReader(host, port, self.data_queue)
        self.reader.start()
        self.btn_connect.config(text="断开", bg=COLORS["btn_red"])
        self.status_label.config(text=f"已连接 {host}:{port}", fg=COLORS["status_ok"])
        self.status_led.itemconfig(self.led, fill=COLORS["status_ok"])
        self.root.title(f"简易示波器 - {host}:{port}")

    def _disconnect(self):
        if self.reader:
            self.reader.stop()
            self.reader = None
        self.btn_connect.config(text="连接", bg=COLORS["btn"])
        self.status_label.config(text="未连接", fg=COLORS["status_err"])
        self.status_led.itemconfig(self.led, fill=COLORS["status_err"])
        self.root.title("简易示波器")

    def toggle_pause(self):
        self.paused = not self.paused

    def clear_data(self):
        for buf in self.data_buffers.values():
            buf.clear()

    def save_screenshot(self):
        from tkinter.filedialog import asksaveasfilename
        path = asksaveasfilename(defaultextension=".png",
                                  filetypes=[("PNG 图片", "*.png"), ("所有文件", "*.*")])
        if path:
            self.fig.savefig(path, dpi=150, facecolor=self.fig.get_facecolor())
            messagebox.showinfo("提示", f"截图已保存到:\n{path}")

    def _on_mode_change(self, event=None):
        mode = self.mode_combo.get()
        self.single_channel_mode = "单通道" in mode
        if self.single_channel_mode:
            self.channel_count = 1
        else:
            self.channel_count = 2
        # 更新线条
        for line in self.lines:
            line.remove()
        self.lines.clear()
        # 确保 buffer
        if 0 not in self.data_buffers:
            self.data_buffers[0] = deque(maxlen=self.max_points)
        self._init_lines()
        # 通道按钮
        for i, btn in self.ch_buttons.items():
            btn.config(state="normal" if i < self.channel_count else "disabled")

    def _toggle_channel(self, ch_idx):
        """切换通道显示（暂未实现隐藏，保留接口）"""
        pass

    def _on_error(self, err_msg):
        messagebox.showerror("连接错误", f"连接异常:\n{err_msg}")
        self._disconnect()

    def on_close(self):
        if self.reader and self.reader.running:
            self.reader.stop()
        self.root.destroy()


# ==================== 入口 ====================

def main():
    root = tk.Tk()
    app = OscilloscopeApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()