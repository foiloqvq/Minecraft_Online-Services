import ctypes
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import qrcode

from blocklink import APP, AUTHOR, DATA, RoomShare, digest, discover, get_room, json_read, json_write, local_ips, mod_files, sync_mods
from server import LOADERS, MinecraftServer, VERSION


BG, SIDEBAR, CARD, FIELD = "#101916", "#14211c", "#1a2923", "#111d18"
LINE, BUTTON, HOVER = "#2b4035", "#273a30", "#344c3e"
TEXT, MUTED, GREEN, DARK = "#eef5ef", "#acbeb3", "#c5eda1", "#142319"
FONT = "Microsoft YaHei UI"
SETTINGS = DATA / "settings.json"
ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
ICON = ASSETS / ("favicon.ico" if getattr(sys, "frozen", False) else "docs/favicon.ico")
MARK = ASSETS / ("desktop-mark.png" if getattr(sys, "frozen", False) else "assets/desktop-mark.png")
RELEASES = "https://github.com/foiloqvq/Minecraft_Online-Services/releases"
DESKTOP_VERSION = "1.2.0"


def create_desktop_shortcut(executable, icon, arguments=""):
    script = """
    $ErrorActionPreference = 'Stop'
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    if (-not $desktop) { throw 'Windows desktop folder is unavailable.' }
    $path = Join-Path $desktop '方块联机.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($path)
    if ((Test-Path -LiteralPath $path) -and $shortcut.TargetPath -ne $env:BLOCKLINK_SHORTCUT_TARGET) {
        throw 'An existing shortcut named 方块联机 points to another file.'
    }
    $shortcut.TargetPath = $env:BLOCKLINK_SHORTCUT_TARGET
    $shortcut.Arguments = [string]$env:BLOCKLINK_SHORTCUT_ARGS
    $shortcut.WorkingDirectory = Split-Path -Parent $env:BLOCKLINK_SHORTCUT_TARGET
    $shortcut.IconLocation = $env:BLOCKLINK_SHORTCUT_ICON + ',0'
    $shortcut.Description = '方块联机 · 大肥龙'
    $shortcut.Save()
    Write-Output $path
    """
    env = dict(os.environ, BLOCKLINK_SHORTCUT_TARGET=str(executable),
               BLOCKLINK_SHORTCUT_ICON=str(icon), BLOCKLINK_SHORTCUT_ARGS=arguments)
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
    result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8",
                            errors="replace", timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError(f"Windows 未能保存快捷方式。\n{result.stderr.strip()}")
    return result.stdout.strip()


def create_room_path(version, loader):
    return DATA / "rooms" / f"{version}-{loader.lower()}"


def selected_mods(path):
    return path if path.name.casefold() == "mods" else path / "mods"


def mod_environment(file):
    try:
        with zipfile.ZipFile(file) as archive:
            if archive.getinfo("fabric.mod.json").file_size > 1024 * 1024:
                return "*"
            item = json.loads(archive.read("fabric.mod.json"))
            return item.get("environment", "*")
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, AttributeError):
        return "*"


def copy_mods(source, targets, mode):
    sources = mod_files(source)
    if not sources:
        raise ValueError("所选文件夹里没有启用的 .jar Mod 文件。")
    planned = []
    destinations = {label: mod_files(target) for label, target in targets}
    for file in sources.values():
        side = mod_environment(file)
        for label, target in targets:
            if mode == "both" and ((label == "client" and side == "server") or (label == "server" and side == "client")):
                continue
            existing = destinations[label].get(file.name.casefold(), target / file.name)
            if existing.exists():
                if existing.is_symlink() or not existing.is_file() or digest(existing) != digest(file):
                    raise ValueError(f"目标已有不同内容的同名文件：{existing}")
            else:
                planned.append((file, target / file.name))
    for file, destination in planned:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with file.open("rb") as reader, destination.open("xb") as output:
            try:
                shutil.copyfileobj(reader, output)
            except OSError:
                output.close()
                destination.unlink()
                raise
    return len(planned)


class Desktop:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        DATA.mkdir(parents=True, exist_ok=True)
        settings = json_read(SETTINGS, {})
        self.settings = settings
        self.rooms = {}
        self.room = self.share = self.server = None
        self.host_busy = self.join_busy = False
        self.close_pending = False
        self.qr = None
        self.log_file = DATA / "blocklink.log"
        self.root.title(APP + " · Minecraft Java")
        if ICON.is_file():
            self.root.iconbitmap(default=str(ICON))
        self.root.configure(background=BG)
        width = max(930, min(1100, self.root.winfo_screenwidth() - 60))
        height = max(676, min(730, self.root.winfo_screenheight() - 92))
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height - 56) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(930, 676)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.setup_style()
        self.make_navigation()
        self.make_host()
        self.make_join()
        self.make_downloads()
        self.make_log()
        self.show_page(self.host_tab)
        self.root.after_idle(self.dark_caption)
        self.root.after(60, self.pump)

    def dark_caption(self, window=None):
        if sys.platform != "win32":
            return
        window = window or self.root
        if not window.winfo_exists():
            return
        get_parent = ctypes.windll.user32.GetParent
        get_parent.argtypes = [ctypes.c_void_p]
        get_parent.restype = ctypes.c_void_p
        hwnd = get_parent(window.winfo_id())
        enabled = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(enabled), ctypes.sizeof(enabled))

    def make_navigation(self):
        sidebar = ttk.Frame(self.root, style="Sidebar.TFrame", width=166, padding=(14, 24, 14, 17))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = ttk.Frame(sidebar, style="Sidebar.TFrame")
        brand.pack(fill="x", padx=3, pady=(0, 26))
        if MARK.is_file():
            self.mark = tk.PhotoImage(file=MARK)
            ttk.Label(brand, image=self.mark, style="Sidebar.TLabel").pack(side="left", padx=(0, 8))
        wordmark = ttk.Frame(brand, style="Sidebar.TFrame")
        wordmark.pack(side="left")
        ttk.Label(wordmark, text=APP, style="Brand.Sidebar.TLabel").pack(anchor="w")
        ttk.Label(wordmark, text="Minecraft Java", style="Small.Sidebar.TLabel").pack(anchor="w")

        footer = ttk.Frame(sidebar, style="Sidebar.TFrame", padding=(4, 0))
        footer.pack(side="bottom", fill="x")
        ttk.Label(footer, text=f"开发者 · {AUTHOR}", style="Sidebar.TLabel").pack(anchor="w")
        ttk.Label(footer, text=f"Windows  {DESKTOP_VERSION}", style="Small.Sidebar.TLabel").pack(anchor="w", pady=(4, 0))

        content = ttk.Frame(self.root, padding=(24, 20, 24, 18))
        content.pack(side="left", expand=True, fill="both")
        self.page_title = tk.StringVar()
        self.page_description = tk.StringVar()
        ttk.Label(content, textvariable=self.page_title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(content, textvariable=self.page_description, style="Muted.TLabel").pack(anchor="w", pady=(4, 17))
        self.deck = ttk.Frame(content)
        self.deck.pack(expand=True, fill="both")
        self.deck.columnconfigure(0, weight=1)
        self.deck.rowconfigure(0, weight=1)
        self.host_tab = ttk.Frame(self.deck)
        self.join_tab = ttk.Frame(self.deck)
        self.download_tab = ttk.Frame(self.deck)
        self.log_tab = ttk.Frame(self.deck)
        pages = [
            (self.host_tab, "⌂    开房", "创建房间", "启动 Minecraft Java 服务器，或为已有服务器生成邀请。"),
            (self.join_tab, "↪    加入房间", "加入房间", "读取房主的邀请、同步 Mod，再从 PCL 进入多人游戏。"),
            (self.download_tab, "↓    快速下载", "快速下载", "获取 Windows 和 Android 安装文件。"),
            (self.log_tab, "≡    运行日志", "运行日志", "查看 Java 服务端的启动、Mod 加载和存档进度。"),
        ]
        self.pages = {}
        self.active_page = None
        for page, label, title, description in pages:
            button = ttk.Button(sidebar, text=label, style="Nav.TButton",
                                command=lambda selected=page: self.show_page(selected))
            button.pack(fill="x", pady=(0, 5))
            self.pages[page] = button, title, description

    def show_page(self, page):
        if self.active_page:
            self.active_page.grid_remove()
            self.pages[self.active_page][0].state(["!selected"])
        button, title, description = self.pages[page]
        page.grid(row=0, column=0, sticky="nsew")
        self.active_page = page
        self.page_title.set(title)
        self.page_description.set(description)
        button.state(["selected"])

    def make_log(self):
        panel = ttk.Frame(self.log_tab, style="Card.TFrame", padding=8)
        panel.pack(expand=True, fill="both")
        self.log = tk.Text(panel, bg=FIELD, fg=TEXT, selectbackground=HOVER, selectforeground=TEXT,
                           relief="flat", borderwidth=0, highlightthickness=0, wrap="word",
                           font=("Consolas", 10), padx=12, pady=12)
        self.log.tag_configure("empty", foreground=MUTED, font=(FONT, 10))
        self.log.insert("end", "等待服务器输出…", "empty")
        self.log.configure(state="disabled")
        bar = ttk.Scrollbar(panel, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log.pack(expand=True, fill="both")

    def make_downloads(self):
        downloads = ttk.Frame(self.download_tab)
        downloads.pack(fill="x")
        options = (("Windows 版", "便携 EXE · 开服、加入房间、同步 Mod", "BlockLink.exe"),
                   ("Android 版", "签名 APK · 扫码加入、同步 Mod", "BlockLink-Android.apk"))
        for index, (name, detail, asset) in enumerate(options):
            downloads.columnconfigure(index, weight=1, uniform="download")
            panel = ttk.Frame(downloads, padding=18, style="Card.TFrame")
            panel.grid(row=0, column=index, sticky="nsew", padx=(0, 7) if index == 0 else (7, 0))
            ttk.Label(panel, text=name, style="Heading.Card.TLabel").pack(anchor="w")
            ttk.Label(panel, text=detail, style="Muted.Card.TLabel").pack(anchor="w", pady=(4, 16))
            ttk.Button(panel, text=f"下载 {name}", style="Primary.TButton",
                       command=lambda file=asset: webbrowser.open(f"{RELEASES}/latest/download/{file}")).pack(anchor="w")
        panel = ttk.Frame(self.download_tab, style="Card.TFrame", padding=18)
        panel.pack(fill="x", pady=(14, 0))
        ttk.Label(panel, text="快捷方式与更新", style="Heading.Card.TLabel").pack(anchor="w", pady=(0, 10))
        controls = ttk.Frame(panel, style="Card.TFrame")
        controls.pack(fill="x")
        self.shortcut_button = ttk.Button(controls, text="添加到电脑桌面", command=self.add_desktop_icon)
        self.shortcut_button.pack(side="left", padx=(0, 8))
        ttk.Button(controls, text="版本记录", command=lambda: webbrowser.open(RELEASES)).pack(side="left")
        self.shortcut_status = tk.StringVar()
        ttk.Label(panel, textvariable=self.shortcut_status, style="Status.Card.TLabel", wraplength=625).pack(anchor="w", pady=(8, 0))

    def add_desktop_icon(self):
        executable = Path(sys.executable).resolve()
        arguments = ""
        if getattr(sys, "frozen", False):
            icon = executable
        else:
            gui = executable.with_name("pythonw.exe")
            if gui.is_file():
                executable = gui
            icon = ICON
            arguments = subprocess.list2cmdline([str(Path(__file__).resolve())])
        self.shortcut_button.state(["disabled"])
        self.shortcut_status.set("正在创建快捷方式…")
        self.run_job(lambda: create_desktop_shortcut(executable, icon, arguments),
                     lambda location: self.shortcut_status.set(f"已添加到电脑桌面。\n{location}"),
                     self.shortcut_status.set,
                     lambda: self.shortcut_button.state(["!disabled"]))

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=(FONT, 10),
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, focuscolor=BG)
        style.configure("Title.TLabel", font=(FONT, 25, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Card.TLabel", background=CARD)
        style.configure("Heading.Card.TLabel", font=(FONT, 13, "bold"))
        style.configure("Muted.Card.TLabel", foreground=MUTED)
        style.configure("Status.Card.TLabel", foreground=GREEN)
        style.configure("Sidebar.TFrame", background=SIDEBAR)
        style.configure("Sidebar.TLabel", background=SIDEBAR)
        style.configure("Brand.Sidebar.TLabel", font=(FONT, 13, "bold"))
        style.configure("Small.Sidebar.TLabel", font=(FONT, 8), foreground=MUTED)
        style.configure("TButton", background=BUTTON, padding=(11, 7),
                        borderwidth=1, focusthickness=1, focuscolor=GREEN)
        style.map("TButton", background=[("disabled", CARD), ("pressed", LINE), ("active", HOVER)],
                  foreground=[("disabled", "#83978b")])
        style.configure("Primary.TButton", background=GREEN, foreground=DARK, padding=(13, 8),
                        bordercolor=GREEN, lightcolor=GREEN, darkcolor=GREEN, font=(FONT, 10, "bold"), focuscolor=DARK)
        style.map("Primary.TButton", background=[("disabled", CARD), ("pressed", "#a5cd88"), ("active", "#dcf6c3")],
                  bordercolor=[("disabled", LINE)], lightcolor=[("disabled", LINE)], darkcolor=[("disabled", LINE)])
        style.configure("Compact.TButton", padding=(8, 4), font=(FONT, 9))
        style.configure("Nav.TButton", background=SIDEBAR, foreground=MUTED, padding=(10, 10),
                        borderwidth=0, anchor="w", font=(FONT, 10, "bold"))
        style.map("Nav.TButton", background=[("selected", BUTTON), ("active", CARD)],
                  foreground=[("selected", GREEN), ("active", TEXT)])
        for field in ("TEntry", "TCombobox"):
            style.configure(field, fieldbackground=FIELD, background=FIELD, insertcolor=TEXT,
                            arrowcolor=MUTED, padding=(8, 6), borderwidth=1,
                            selectbackground=HOVER, selectforeground=TEXT)
            style.map(field, fieldbackground=[("disabled", CARD), ("readonly", FIELD)],
                      bordercolor=[("focus", "#73936e")], foreground=[("disabled", "#83978b")])
        for option, value in (("background", FIELD), ("foreground", TEXT), ("selectBackground", HOVER),
                              ("selectForeground", TEXT), ("font", (FONT, 10))):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)
        style.configure("Card.TCheckbutton", background=CARD, indicatorbackground=FIELD, indicatorforeground=DARK,
                        upperbordercolor=LINE, lowerbordercolor=LINE, focuscolor=GREEN)
        style.map("Card.TCheckbutton", background=[("active", CARD)],
                  indicatorbackground=[("selected", GREEN)], indicatorcolor=[("selected", GREEN), ("!selected", FIELD)])
        style.configure("Vertical.TScrollbar", background=BUTTON, troughcolor=FIELD, arrowcolor=MUTED, gripcount=0)

    def variable(self, name, default):
        return tk.StringVar(value=str(self.settings.get(name, default)))

    def make_host(self):
        self.name = self.variable("name", "我的方块房间")
        self.version = self.variable("version", "1.21.1")
        self.loader = self.variable("loader", "Fabric")
        self.build = self.variable("build", "")
        self.game_port = self.variable("game_port", 25565)
        self.share_port = self.variable("share_port", 37655)
        self.memory = self.variable("memory", 3072)
        ips = local_ips()
        self.host_ip = tk.StringVar(value=ips[0] if ips else "127.0.0.1")
        self.connection_fields = [("游戏端口", self.game_port, None), ("共享端口", self.share_port, None),
                                  ("服务器内存（MiB）", self.memory, None),
                                  ("邀请使用的电脑 IP", self.host_ip, ips + ["127.0.0.1"])]
        self.eula = tk.BooleanVar(value=self.settings.get("accepted", False))
        self.public = tk.BooleanVar(value=False)
        self.out_url = tk.StringVar()
        self.out_mc = tk.StringVar()
        self.host_status = tk.StringVar(value="等待开房")

        self.host_tab.columnconfigure(0, weight=1, minsize=398)
        self.host_tab.columnconfigure(1, weight=1, minsize=264)
        left = ttk.Frame(self.host_tab)
        left.grid(row=0, column=0, sticky="new", padx=(0, 7))
        settings = ttk.Frame(left, style="Card.TFrame", padding=(15, 12))
        settings.pack(fill="x")
        toolbar = ttk.Frame(settings, style="Card.TFrame")
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="房间设置", style="Heading.Card.TLabel").pack(side="left")
        ttk.Button(toolbar, text="连接设置", style="Compact.TButton", command=self.show_connection_settings).pack(side="right")
        self.host_inputs = self.form_fields(settings, [
            ("房间名", self.name, None), ("游戏版本", self.version, None),
            ("加载器", self.loader, LOADERS), ("加载器版本（可留空）", self.build, None),
        ])

        mods = ttk.Frame(left, style="Card.TFrame", padding=(15, 11))
        mods.pack(fill="x", pady=(11, 0))
        ttk.Label(mods, text="Mod 管理", style="Heading.Card.TLabel").pack(anchor="w", pady=(0, 7))
        tools = ttk.Frame(mods, style="Card.TFrame")
        tools.pack(fill="x")
        self.import_both = ttk.Button(tools, text="导入一套 Mod", command=lambda: self.import_mods("both"))
        self.import_client = ttk.Button(tools, text="导入客户端 Mod", command=lambda: self.import_mods("client"))
        mod_buttons = (self.import_both, self.import_client,
                       ttk.Button(tools, text="服务器 Mod 文件夹", command=lambda: self.open_folder("server")),
                       ttk.Button(tools, text="共享 Mod 文件夹", command=lambda: self.open_folder("client")))
        for index, button in enumerate(mod_buttons):
            tools.columnconfigure(index % 2, weight=1, uniform="mod")
            button.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, 4) if index % 2 == 0 else (4, 0),
                        pady=(0, 6) if index < 2 else 0)

        controls = ttk.Frame(left, style="Card.TFrame", padding=(15, 10))
        controls.pack(fill="x", pady=(11, 0))
        consent = ttk.Frame(controls, style="Card.TFrame")
        consent.pack(fill="x")
        ttk.Checkbutton(consent, text="同意 Minecraft EULA", variable=self.eula, style="Card.TCheckbutton").pack(side="left")
        ttk.Button(consent, text="阅读协议", style="Compact.TButton",
                   command=lambda: webbrowser.open("https://www.minecraft.net/eula")).pack(side="left", padx=(8, 0))
        ttk.Checkbutton(controls, text="允许局域网搜索并获得邀请", variable=self.public,
                        style="Card.TCheckbutton", command=self.apply_discovery).pack(anchor="w", pady=(5, 7))
        actions = ttk.Frame(controls, style="Card.TFrame")
        actions.pack(fill="x")
        self.start_button = ttk.Button(actions, text="一键开服", style="Primary.TButton", command=lambda: self.start_host(False))
        self.start_button.pack(side="left", padx=(0, 8))
        self.external_button = ttk.Button(actions, text="共享已有服务器", command=lambda: self.start_host(True))
        self.external_button.pack(side="left", padx=(0, 8), fill="x", expand=True)
        self.stop_button = ttk.Button(actions, text="关闭房间", command=self.stop_host, state="disabled")
        self.stop_button.pack(side="left")
        self.status_label(controls, self.host_status, 360).pack(anchor="w", fill="x", pady=(7, 0))

        invite = ttk.Frame(self.host_tab, style="Card.TFrame", padding=(16, 13))
        invite.grid(row=0, column=1, sticky="new", padx=(7, 0))
        ttk.Label(invite, text="邀请好友", style="Heading.Card.TLabel").pack(anchor="w")
        self.qr_view = tk.Canvas(invite, width=164, height=164, bg=FIELD, bd=0,
                                 highlightbackground=LINE, highlightthickness=1)
        self.qr_view.pack(pady=(13, 7))
        self.qr_hint = tk.StringVar()
        ttk.Label(invite, textvariable=self.qr_hint, style="Muted.Card.TLabel").pack()
        self.copy_field(invite, self.out_url, "邀请链接 · 同步 Mod")
        self.copy_field(invite, self.out_mc, "游戏地址 · 多人游戏")
        self.host_ip.trace_add("write", lambda *_: self.update_invite())
        self.update_invite()

    def form_fields(self, parent, fields):
        form = ttk.Frame(parent, style="Card.TFrame")
        form.pack(fill="x")
        controls = []
        for index, (label, value, choices) in enumerate(fields):
            column = index % 2
            form.columnconfigure(column, weight=1, uniform="field")
            cell = ttk.Frame(form, style="Card.TFrame")
            cell.grid(row=index // 2, column=column, sticky="ew",
                      padx=(0, 5) if column == 0 else (5, 0), pady=(0, 7) if index < 2 else 0)
            ttk.Label(cell, text=label, style="Muted.Card.TLabel").pack(anchor="w", pady=(0, 3))
            normal = "readonly" if value is self.loader else "normal"
            if choices is None:
                widget = ttk.Entry(cell, textvariable=value, width=12)
            else:
                widget = ttk.Combobox(cell, textvariable=value, values=choices, width=12, state=normal)
            widget.pack(fill="x")
            controls.append((widget, normal))
        return controls

    def show_connection_settings(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("连接设置 · 方块联机")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(background=CARD)
        panel = ttk.Frame(dialog, style="Card.TFrame", padding=18)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="连接设置", style="Heading.Card.TLabel").pack(anchor="w", pady=(0, 10))
        controls = self.form_fields(panel, self.connection_fields)
        if self.host_busy:
            for widget, _ in controls[:-1]:
                widget.state(["disabled"])
        ttk.Button(panel, text="完成", style="Primary.TButton", command=dialog.destroy).pack(anchor="e", pady=(12, 0))
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.update_idletasks()
        dialog.geometry(f"+{self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2}"
                        f"+{self.root.winfo_rooty() + 100}")
        self.dark_caption(dialog)
        dialog.grab_set()
        controls[0 if not self.host_busy else -1][0].focus_set()

    def status_label(self, parent, variable, wraplength):
        return ttk.Label(parent, textvariable=variable, style="Status.Card.TLabel", wraplength=wraplength)

    def make_join(self):
        self.in_url = tk.StringVar()
        self.in_mc = tk.StringVar()
        self.in_info = tk.StringVar(value="粘贴房主的邀请链接，或搜索局域网房间。")
        self.in_path = self.variable("join_path", "")
        self.in_progress = tk.StringVar()
        room = ttk.Frame(self.join_tab, style="Card.TFrame", padding=(16, 12))
        room.pack(fill="x")
        ttk.Label(room, text="房间邀请", style="Heading.Card.TLabel").pack(anchor="w")
        ttk.Label(room, text="房主的邀请链接", style="Muted.Card.TLabel").pack(anchor="w", pady=(6, 3))
        invitation = ttk.Frame(room, style="Card.TFrame")
        invitation.pack(fill="x")
        ttk.Entry(invitation, textvariable=self.in_url).pack(side="left", expand=True, fill="x")
        ttk.Button(invitation, text="读取邀请", style="Primary.TButton",
                   command=lambda: self.load_invite(self.in_url.get())).pack(side="left", padx=(8, 0))
        ttk.Button(invitation, text="搜索局域网", command=self.scan_network).pack(side="left", padx=(8, 0))
        ttk.Label(room, text="发现的局域网房间", style="Muted.Card.TLabel").pack(anchor="w", pady=(7, 3))
        self.room_list = ttk.Combobox(room, state="readonly")
        self.room_list.bind("<<ComboboxSelected>>", self.select_room)
        self.room_list.pack(fill="x")
        self.status_label(room, self.in_info, 660).pack(anchor="w", fill="x", pady=(6, 0))
        self.copy_field(room, self.in_mc, "游戏地址")

        game = ttk.Frame(self.join_tab, style="Card.TFrame", padding=(16, 12))
        game.pack(fill="x", pady=(10, 0))
        ttk.Label(game, text="PCL 游戏实例", style="Heading.Card.TLabel").pack(anchor="w")
        ttk.Label(game, text="同步目标目录", style="Muted.Card.TLabel").pack(anchor="w", pady=(6, 3))
        path_frame = ttk.Frame(game, style="Card.TFrame")
        path_frame.pack(fill="x")
        ttk.Entry(path_frame, textvariable=self.in_path).pack(side="left", expand=True, fill="x")
        ttk.Button(path_frame, text="选择游戏目录", command=self.pick_join).pack(side="left", padx=(8, 0))
        ttk.Button(path_frame, text="扫描实例", command=self.scan_instances).pack(side="left", padx=(8, 0))
        ttk.Label(game, text="扫描到的游戏实例", style="Muted.Card.TLabel").pack(anchor="w", pady=(6, 3))
        self.instance_list = ttk.Combobox(game, state="readonly")
        self.instance_list.bind("<<ComboboxSelected>>", self.select_instance)
        self.instance_list.pack(fill="x")
        self.instances = []
        ttk.Label(game, text="开启版本隔离时，选择 PCL「版本设置 → 游戏文件夹」打开的目录。",
                  style="Muted.Card.TLabel", wraplength=600).pack(anchor="w", pady=(5, 7))
        actions = ttk.Frame(game, style="Card.TFrame")
        actions.pack(fill="x")
        ttk.Button(actions, text="同步缺少的 Mod", style="Primary.TButton", command=self.join_sync).pack(side="left")
        self.status_label(actions, self.in_progress, 455).pack(side="left", fill="both", expand=True, padx=(9, 0))

    def copy_field(self, parent, variable, title):
        ttk.Label(parent, text=title, style="Muted.Card.TLabel").pack(anchor="w", pady=(9, 3))
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="x")
        ttk.Entry(frame, textvariable=variable, state="readonly", width=10).pack(side="left", expand=True, fill="x")

        def copy_value():
            self.copy(variable.get())
            button.configure(text="已复制")
            self.root.after(1100, lambda: button.configure(text="复制"))

        button = ttk.Button(frame, text="复制", width=5, command=copy_value)
        button.pack(side="left", padx=(7, 0))

        def refresh_button(*_):
            button.state(["!disabled"] if variable.get() else ["disabled"])

        variable.trace_add("write", refresh_button)
        refresh_button()

    def copy(self, value):
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.root.update_idletasks()

    def pump(self):
        while True:
            try:
                callback, args = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception as error:
                messagebox.showerror(APP, str(error))
        self.root.after(60, self.pump)

    def post(self, callback, *args):
        self.events.put((callback, args))

    def log_text(self, text):
        self.log.configure(state="normal")
        if self.log.tag_ranges("empty"):
            self.log.delete("1.0", "end")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 3000:
            self.log.delete("1.0", "300.0")
        self.log.see("end")
        self.log.configure(state="disabled")
        with self.log_file.open("a", encoding="utf-8") as log:
            log.write(text + "\n")
        if self.server and not self.share:
            self.host_status.set(text[-160:])

    def run_job(self, action, success, failure, done=None):
        def run():
            try:
                output = action()
            except Exception as error:
                self.post(failure, str(error))
            else:
                self.post(success, output)
            finally:
                if done:
                    self.post(done)

        threading.Thread(target=run, daemon=True).start()

    def path_for(self, side):
        version, loader = self.version.get().strip(), self.loader.get()
        if not VERSION.fullmatch(version) or loader not in LOADERS:
            raise ValueError("请填写有效的 Minecraft 版本和加载器。")
        room = create_room_path(version, loader)
        return room / "server" / "mods" if side == "server" else room / "client-mods"

    def open_folder(self, side):
        try:
            path = self.path_for(side)
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(path)
        except (OSError, ValueError) as error:
            messagebox.showerror(APP, str(error))

    def import_mods(self, mode):
        try:
            targets = [(side, self.path_for(side)) for side in ("client", "server") if mode in (side, "both")]
        except ValueError as error:
            messagebox.showerror(APP, str(error))
            return
        selection = filedialog.askdirectory(title="选择现有 Mod 文件夹或 Minecraft 游戏实例目录")
        if not selection:
            return
        path = Path(selection)
        source = path / "mods" if (path / "mods").is_dir() else path
        self.set_import(False)
        self.host_status.set("正在扫描并导入 Mod…")
        self.run_job(lambda: copy_mods(source, targets, mode),
                     lambda count: self.host_status.set(f"已复制 {count} 个文件。相同文件会跳过。"),
                     self.host_error, lambda: self.set_import(True))

    def set_import(self, enabled):
        for button in (self.import_both, self.import_client):
            button.configure(state="normal" if enabled else "disabled")
        self.importing = not enabled

    def host_error(self, error):
        self.host_status.set(error)
        messagebox.showerror(APP, error)

    def configure_host(self, running):
        self.host_busy = running
        for widget, normal in self.host_inputs:
            widget.configure(state="disabled" if running else normal)
        for button in (self.start_button, self.external_button):
            button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        self.set_import(not running)

    def start_host(self, external):
        if self.host_busy or getattr(self, "importing", False):
            return
        name, version, loader, build = (item.get().strip() for item in (self.name, self.version, self.loader, self.build))
        try:
            self.path_for("client")
            if not name or len(name) > 100 or (build and not VERSION.fullmatch(build)):
                raise ValueError("房间名应在 1～100 字之间，请检查加载器版本。")
            game_port, share_port, memory = map(int, (self.game_port.get(), self.share_port.get(), self.memory.get()))
            if not 1 <= game_port <= 65535 or not 1 <= share_port <= 65535 or game_port == share_port:
                raise ValueError("游戏端口和共享端口须不同，取值范围为 1～65535。")
            if not 512 <= memory <= 65536:
                raise ValueError("内存范围为 512～65536 MiB。")
            if not external and not self.eula.get():
                raise ValueError("请先阅读并同意 Minecraft EULA。")
            if external and loader != "Vanilla" and not build:
                raise ValueError("共享已有 Mod 服务器时，请填写它实际使用的加载器版本。")
            if not external:
                with socket.socket() as test:
                    test.bind(("0.0.0.0", game_port))
            with socket.socket() as test:
                test.bind(("0.0.0.0", share_port))
            self.settings.update(name=name, version=version, loader=loader, build=build, game_port=game_port,
                                 share_port=share_port, memory=memory, accepted=self.eula.get())
            json_write(SETTINGS, self.settings)
        except (OSError, ValueError) as error:
            self.host_error(str(error))
            return
        self.configure_host(True)
        self.host_status.set("正在准备房间，详情见运行日志。")
        self.host_attempt = object()
        attempt = self.host_attempt
        apk = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "BlockLink-Android.apk"
        channel = {"name": name, "version": version, "loader": loader, "game_port": game_port,
                   "directory": self.path_for("client"), "apk": apk}

        def begin_share(actual_build):
            if self.host_attempt is not attempt:
                return
            def setup():
                share = RoomShare(loader_version=actual_build, **channel)
                share.start(share_port)
                return share
            self.host_status.set("正在计算共享 Mod 校验值…")
            self.run_job(setup, lambda share: self.share_ready(share, attempt),
                         lambda error: self.share_error(error, attempt))

        if external:
            begin_share(build if loader != "Vanilla" else "")
            return
        self.server = MinecraftServer(create_room_path(version, loader),
                                      lambda line: self.post(self.log_text, line),
                                      lambda value: self.post(begin_share, value),
                                      lambda: self.post(self.server_finished))
        accepted = self.eula.get()
        threading.Thread(target=self.server.run, args=(version, loader, build, game_port, memory, accepted), daemon=True).start()

    def share_error(self, error, attempt):
        if self.host_attempt is not attempt:
            return
        self.host_error(error)
        self.stop_host()

    def share_ready(self, share, attempt):
        if self.host_attempt is not attempt or self.close_pending:
            share.stop()
            return
        self.share = share
        self.apply_discovery()
        meta = share.metadata
        self.host_status.set(f"房间已开放   ·   {meta['loader']} {meta['loaderVersion']}   ·   {len(meta['mods'])} 个共享 Mod")
        self.update_invite()

    def apply_discovery(self):
        if self.share:
            self.share.discoverable = self.public.get()
            if self.public.get() and self.share.udp is None:
                messagebox.showinfo(APP, "局域网发现端口正被占用。好友仍可使用邀请链接或二维码。")

    def update_invite(self):
        size = 164
        self.qr_view.delete("all")
        host = self.host_ip.get().strip()
        if not self.share or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,250}", host):
            self.out_url.set("")
            self.out_mc.set("")
            self.qr = None
            for x, y, dx, dy in ((35, 35, 1, 1), (129, 35, -1, 1), (35, 129, 1, -1), (129, 129, -1, -1)):
                self.qr_view.create_line(x, y + 19 * dy, x, y, x + 19 * dx, y, fill=LINE, width=3)
            for x, y in ((61, 61), (87, 61), (61, 87)):
                self.qr_view.create_rectangle(x, y, x + 16, y + 16, outline="#6f9276", width=2)
                self.qr_view.create_rectangle(x + 6, y + 6, x + 10, y + 10, fill="#6f9276", width=0)
            for x, y in ((87, 87), (87, 98), (98, 98)):
                self.qr_view.create_rectangle(x, y, x + 5, y + 5, fill="#6f9276", width=0)
            self.qr_hint.set("开房后生成二维码" if not self.share else "请在连接设置中填写有效的电脑 IP")
            return
        link = self.share.invite(host)
        self.out_url.set(link)
        self.out_mc.set(f"[{host}]:{self.share.metadata['gamePort']}" if ":" in host else
                       f"{host}:{self.share.metadata['gamePort']}")
        code = qrcode.QRCode(border=4)
        code.add_data(link)
        matrix = code.get_matrix()
        scale = min(4, size // len(matrix))
        width = len(matrix) * scale
        pixels = b"".join(b"".join((b"\x12\x1e\x2a" if cell else b"\xff\xff\xff") * scale
                                  for cell in row) * scale for row in matrix)
        self.qr = tk.PhotoImage(data=f"P6\n{width} {width}\n255\n".encode("ascii") + pixels, format="PPM")
        self.qr_view.create_image(size // 2, size // 2, image=self.qr)
        self.qr_hint.set("手机可以扫码加入")

    def server_finished(self):
        self.server = None
        self.stop_host()
        if self.close_pending:
            self.root.destroy()

    def stop_host(self):
        self.host_attempt = None
        if self.share:
            share, self.share = self.share, None
            threading.Thread(target=share.stop, daemon=True).start()
        self.update_invite()
        if self.server:
            self.server.stop()
            self.host_status.set("正在停止服务器并保存世界…")
        else:
            self.configure_host(False)
            if not self.host_status.get().startswith("开服失败"):
                self.host_status.set("房间已关闭。")

    def close(self):
        if self.server and not self.close_pending:
            self.close_pending = True
            self.stop_host()
        elif not self.server:
            self.stop_host()
            self.root.destroy()

    def load_invite(self, url):
        if self.join_busy:
            return
        self.room = None
        self.in_mc.set("")
        self.in_progress.set("")
        self.join_busy = True
        self.in_info.set("正在读取邀请…")
        self.run_job(lambda: get_room(url), self.invite_loaded, self.in_info.set, self.join_done)

    def invite_loaded(self, room):
        self.room = room
        self.in_mc.set(room["address"])
        self.in_info.set(f"{room['name']}   ·   Minecraft {room['version']}   ·   {room['loader']} "
                         f"{room['loaderVersion']}   ·   {len(room['mods'])} 个 Mod")

    def join_done(self):
        self.join_busy = False

    def scan_network(self):
        if not self.join_busy:
            self.join_busy = True
            self.in_info.set("正在搜索局域网房间…")
            self.run_job(discover, self.list_rooms, self.in_info.set, self.join_done)

    def list_rooms(self, rooms):
        self.rooms = rooms
        self.room_list.configure(values=[f"{name}   ·   {url.split('/')[2]}" for url, name in rooms.items()])
        self.room_list.set("")
        self.in_info.set(f"找到 {len(rooms)} 个房间，请从列表选择。" if rooms else "同网未发现房间，可粘贴房主邀请。")

    def select_room(self, _):
        index = self.room_list.current()
        if index >= 0:
            url = list(self.rooms)[index]
            self.in_url.set(url)
            self.load_invite(url)

    def pick_join(self):
        value = filedialog.askdirectory(title="选择 PCL 当前版本的游戏文件夹，或它的 mods 文件夹")
        if value:
            self.in_path.set(value)

    def scan_instances(self):
        start = filedialog.askdirectory(title="选择 PCL 所在目录或 Minecraft 游戏目录",
                                        initialdir=self.in_path.get() or Path.home())
        if not start:
            return
        try:
            base = Path(start)
            nearby = [base, base / ".minecraft", Path(os.environ.get("APPDATA", Path.home())) / ".minecraft"]
            nearby += [child for child in base.iterdir() if child.is_dir() and (child / "versions").is_dir()]
            found = {}
            for path in nearby:
                versions = path / "versions"
                if versions.is_dir() or (path / "mods").is_dir() or path.suffix == ".minecraft":
                    found[path.resolve()] = f"主目录（未隔离） · {path}"
                if versions.is_dir():
                    for instance in sorted(versions.iterdir()):
                        if instance.is_dir() and (instance / (instance.name + ".json")).exists():
                            found[instance.resolve()] = f"{instance.name}（版本隔离） · {instance}"
            self.instances = list(found)
            self.instance_list.configure(values=list(found.values()))
            self.instance_list.set("")
            self.in_progress.set(f"找到 {len(found)} 个游戏目录，请按 PCL 的隔离设置选择。" if found
                                 else "没有检测到版本目录，可以直接选择游戏实例文件夹。")
        except OSError as error:
            self.in_progress.set(str(error))

    def select_instance(self, _):
        index = self.instance_list.current()
        if index >= 0:
            self.in_path.set(str(self.instances[index]))

    def join_sync(self):
        if self.join_busy:
            return
        if not self.room or not self.in_path.get().strip():
            self.in_progress.set("请先读取房间邀请并选择游戏目录。")
            return
        path = Path(self.in_path.get().strip())
        if not path.is_dir():
            self.in_progress.set("所选游戏目录不存在。")
            return
        if not messagebox.askokcancel(APP, f"仅从可信房主接收 Mod。确认同步到以下目录？\n{selected_mods(path)}"):
            return
        self.join_busy = True
        self.settings["join_path"] = str(path)
        json_write(SETTINGS, self.settings)
        self.in_progress.set("正在扫描本地 Mod…")
        room = self.room
        self.run_job(lambda: sync_mods(room, selected_mods(path),
                                      lambda message: self.post(self.in_progress.set, message)),
                     self.sync_done, self.sync_error, self.join_done)

    def sync_error(self, error):
        self.in_progress.set("同步未完成。")
        messagebox.showerror(APP, error)

    def sync_done(self, result):
        count, extras = result
        self.in_progress.set(f"同步完成，新增 {count} 个 Mod。")
        if extras:
            messagebox.showinfo(APP, f"以下 {len(extras)} 个本地 Mod 已保留，若游戏提示不兼容，请检查。\n" +
                                "\n".join(extras[:25]))


if __name__ == "__main__":
    top = tk.Tk()
    Desktop(top)
    top.mainloop()
