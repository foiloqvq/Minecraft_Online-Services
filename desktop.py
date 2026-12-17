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


BG, CARD, FIELD = "#111e2a", "#1c2d3b", "#142430"
TEXT, MUTED, GREEN = "#edf5f2", "#aabfc8", "#a8ecc0"
FONT = "Microsoft YaHei UI"
SETTINGS = DATA / "settings.json"
ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent / "docs"))
ICON = ASSETS / "favicon.ico"
RELEASES = "https://github.com/foiloqvq/Minecraft_Online-Services/releases"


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
        self.root.geometry("900x790")
        self.root.minsize(800, 735)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.setup_style()

        title = ttk.Frame(root, padding=(24, 16, 24, 9))
        title.pack(fill="x")
        ttk.Label(title, text=f"开发者 · {AUTHOR}", style="Muted.TLabel").pack(side="right", anchor="n", pady=(6, 0))
        ttk.Label(title, text=APP, style="Title.TLabel").pack(anchor="w")
        ttk.Label(title, text="Minecraft Java 联机与 Mod 同步", style="Muted.TLabel").pack(anchor="w", pady=(1, 0))
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(expand=True, fill="both", padx=24, pady=(0, 22))
        self.host_tab = ttk.Frame(self.tabs, padding=15)
        self.join_tab = ttk.Frame(self.tabs, padding=15)
        self.download_tab = ttk.Frame(self.tabs, padding=15)
        self.log_tab = ttk.Frame(self.tabs, padding=15)
        self.tabs.add(self.host_tab, text="开房")
        self.tabs.add(self.join_tab, text="加入房间")
        self.tabs.add(self.download_tab, text="快速下载")
        self.tabs.add(self.log_tab, text="运行日志")
        self.make_host()
        self.make_join()
        self.make_downloads()
        self.log = tk.Text(self.log_tab, bg=FIELD, fg=TEXT, relief="flat", wrap="word",
                           font=("Consolas", 10), padx=10, pady=10, state="disabled")
        bar = ttk.Scrollbar(self.log_tab, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log.pack(expand=True, fill="both")
        self.root.after(60, self.pump)

    def make_downloads(self):
        tab = self.download_tab
        ttk.Label(tab, text="客户端下载", style="Heading.TLabel").pack(anchor="w")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 0))
        for label, asset in (("下载 Windows 版", "BlockLink.exe"), ("下载 Android 版", "BlockLink-Android.apk")):
            ttk.Button(row, text=label, style="Primary.TButton",
                       command=lambda name=asset: webbrowser.open(f"{RELEASES}/latest/download/{name}")).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="版本记录", command=lambda: webbrowser.open(RELEASES)).pack(side="left")
        ttk.Separator(tab).pack(fill="x", pady=17)
        self.shortcut_button = ttk.Button(tab, text="添加到电脑桌面", command=self.add_desktop_icon)
        self.shortcut_button.pack(anchor="w")
        self.shortcut_status = tk.StringVar()
        ttk.Label(tab, textvariable=self.shortcut_status, style="Status.TLabel", wraplength=745).pack(anchor="w", pady=(8, 0))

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
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=(FONT, 10), bordercolor=BG)
        style.configure("Title.TLabel", foreground=TEXT, font=(FONT, 24, "bold"))
        style.configure("Heading.TLabel", foreground=TEXT, font=(FONT, 13, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Status.TLabel", foreground=GREEN)
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=FIELD, padding=(18, 9), foreground=MUTED, borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", TEXT)])
        style.configure("TButton", background=CARD, foreground=TEXT, padding=(9, 5), focuscolor=BG)
        style.map("TButton", background=[("active", "#304959")], foreground=[("disabled", "#83949e")])
        style.configure("Primary.TButton", background=GREEN, foreground="#142b23", font=(FONT, 10, "bold"))
        style.map("Primary.TButton", background=[("disabled", CARD), ("active", "#c6f5d6")])
        style.configure("TEntry", fieldbackground=FIELD, insertcolor=TEXT, padding=5)
        style.map("TEntry", fieldbackground=[("readonly", FIELD)])
        style.configure("TCombobox", fieldbackground=FIELD, arrowcolor=TEXT, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        style.map("TCheckbutton", background=[("active", BG)], indicatorcolor=[("selected", GREEN)])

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
        self.eula = tk.BooleanVar(value=self.settings.get("accepted", False))
        self.public = tk.BooleanVar(value=False)
        self.out_url = tk.StringVar()
        self.out_mc = tk.StringVar()
        self.host_status = tk.StringVar(value="准备开服")
        form = ttk.Frame(self.host_tab)
        form.pack(fill="x")
        fields = [("房间名", self.name, None), ("游戏版本", self.version, None),
                  ("加载器", self.loader, LOADERS), ("加载器版本（可留空）", self.build, None),
                  ("游戏端口", self.game_port, None), ("共享端口", self.share_port, None),
                  ("服务器内存 MiB", self.memory, None), ("邀请使用的电脑 IP", self.host_ip, ips + ["127.0.0.1"])]
        self.host_inputs = []
        for index, (label, value, options) in enumerate(fields):
            frame = ttk.Frame(form, padding=(0, 0, 10, 5))
            frame.grid(row=index // 4, column=index % 4, sticky="ew")
            form.columnconfigure(index % 4, weight=1, uniform="field")
            ttk.Label(frame, text=label, style="Muted.TLabel").pack(anchor="w", pady=(0, 3))
            widget = (ttk.Combobox(frame, textvariable=value, values=options, width=17,
                                   state="readonly" if label == "加载器" else "normal")
                      if options is not None else ttk.Entry(frame, textvariable=value, width=18))
            widget.pack(fill="x")
            if value is not self.host_ip:
                self.host_inputs.append((widget, "readonly" if value is self.loader else "normal"))
        self.host_ip.trace_add("write", lambda *_: self.update_invite())

        mods = ttk.Frame(self.host_tab)
        mods.pack(fill="x", pady=(8, 6))
        self.import_both = ttk.Button(mods, text="导入一套 Mod", command=lambda: self.import_mods("both"))
        self.import_both.pack(side="left", padx=(0, 6))
        self.import_client = ttk.Button(mods, text="导入客户端 Mod", command=lambda: self.import_mods("client"))
        self.import_client.pack(side="left", padx=(0, 6))
        ttk.Button(mods, text="服务器 Mod 文件夹", command=lambda: self.open_folder("server")).pack(side="left", padx=(0, 6))
        ttk.Button(mods, text="共享 Mod 文件夹", command=lambda: self.open_folder("client")).pack(side="left")
        consent = ttk.Frame(self.host_tab)
        consent.pack(fill="x", pady=(1, 3))
        ttk.Checkbutton(consent, text="同意 Minecraft EULA", variable=self.eula).pack(side="left")
        ttk.Button(consent, text="阅读协议", command=lambda: webbrowser.open("https://www.minecraft.net/eula")).pack(side="left", padx=7)
        ttk.Checkbutton(consent, text="允许局域网搜索并获得邀请", variable=self.public,
                        command=self.apply_discovery).pack(side="left", padx=10)
        actions = ttk.Frame(self.host_tab)
        actions.pack(fill="x", pady=(5, 7))
        self.start_button = ttk.Button(actions, text="一键开服", style="Primary.TButton", command=lambda: self.start_host(False))
        self.start_button.pack(side="left", padx=(0, 8))
        self.external_button = ttk.Button(actions, text="共享已有服务器", command=lambda: self.start_host(True))
        self.external_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(actions, text="关闭房间", command=self.stop_host, state="disabled")
        self.stop_button.pack(side="left")
        ttk.Label(self.host_tab, textvariable=self.host_status, style="Status.TLabel", wraplength=790).pack(anchor="w", pady=(2, 7))
        ttk.Separator(self.host_tab).pack(fill="x", pady=(0, 7))

        result = ttk.Frame(self.host_tab)
        result.pack(fill="x")
        data = ttk.Frame(result)
        data.pack(side="left", fill="x", expand=True, anchor="nw", padx=(0, 14))
        ttk.Label(data, text="邀请好友", style="Heading.TLabel").pack(anchor="w", pady=(0, 7))
        self.copy_field(data, self.out_url, "邀请链接")
        self.copy_field(data, self.out_mc, "游戏地址")
        ttk.Label(data, text="邀请链接用于同步 Mod，游戏地址填入多人游戏。", style="Muted.TLabel",
                  wraplength=410).pack(anchor="w", pady=(3, 0))
        self.qr_label = tk.Label(result, text="开房后显示二维码", bg=FIELD, fg=MUTED, font=(FONT, 10),
                                 width=22, height=8, padx=10, pady=6)
        self.qr_label.pack(side="right", anchor="ne")

    def make_join(self):
        self.in_url = tk.StringVar()
        self.in_mc = tk.StringVar()
        self.in_info = tk.StringVar(value="粘贴房主的邀请链接，或搜索局域网房间。")
        self.in_path = self.variable("join_path", "")
        self.in_progress = tk.StringVar()
        ttk.Label(self.join_tab, text="房间邀请", style="Heading.TLabel").pack(anchor="w")
        invitation = ttk.Frame(self.join_tab)
        invitation.pack(fill="x", pady=(5, 10))
        ttk.Entry(invitation, textvariable=self.in_url).pack(side="left", expand=True, fill="x")
        ttk.Button(invitation, text="读取邀请", command=lambda: self.load_invite(self.in_url.get())).pack(side="left", padx=(8, 0))
        ttk.Button(invitation, text="搜索局域网", command=self.scan_network).pack(side="left", padx=(8, 0))
        self.room_list = ttk.Combobox(self.join_tab, state="readonly")
        self.room_list.bind("<<ComboboxSelected>>", self.select_room)
        self.room_list.pack(fill="x", pady=(0, 12))
        ttk.Label(self.join_tab, textvariable=self.in_info, style="Status.TLabel", wraplength=740).pack(anchor="w")
        self.copy_field(self.join_tab, self.in_mc, "游戏地址")
        ttk.Separator(self.join_tab).pack(fill="x", pady=15)
        ttk.Label(self.join_tab, text="PCL 游戏实例", style="Heading.TLabel").pack(anchor="w")
        path_frame = ttk.Frame(self.join_tab)
        path_frame.pack(fill="x", pady=(5, 8))
        ttk.Entry(path_frame, textvariable=self.in_path).pack(side="left", expand=True, fill="x")
        ttk.Button(path_frame, text="选择游戏目录", command=self.pick_join).pack(side="left", padx=(8, 0))
        ttk.Button(path_frame, text="扫描实例", command=self.scan_instances).pack(side="left", padx=(8, 0))
        self.instance_list = ttk.Combobox(self.join_tab, state="readonly")
        self.instance_list.bind("<<ComboboxSelected>>", self.select_instance)
        self.instance_list.pack(fill="x", pady=(0, 9))
        self.instances = []
        ttk.Label(self.join_tab, text="开启版本隔离时，选择 PCL「版本设置 → 游戏文件夹」打开的目录。",
                  style="Muted.TLabel", wraplength=745).pack(anchor="w")
        ttk.Button(self.join_tab, text="同步缺少的 Mod", style="Primary.TButton", command=self.join_sync).pack(anchor="w", pady=12)
        ttk.Label(self.join_tab, textvariable=self.in_progress, style="Status.TLabel", wraplength=745).pack(anchor="w")

    def copy_field(self, parent, variable, title):
        ttk.Label(parent, text=title, style="Muted.TLabel").pack(anchor="w", pady=(5, 2))
        frame = ttk.Frame(parent)
        frame.pack(fill="x")
        ttk.Entry(frame, textvariable=variable, state="readonly").pack(side="left", expand=True, fill="x")
        ttk.Button(frame, text="复制", command=lambda: self.copy(variable.get())).pack(side="left", padx=(7, 0))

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
        host = self.host_ip.get().strip()
        if not self.share or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,250}", host):
            self.out_url.set("")
            self.out_mc.set("")
            self.qr_label.configure(image="", text="开房后显示二维码", width=22, height=8)
            return
        link = self.share.invite(host)
        self.out_url.set(link)
        self.out_mc.set(f"[{host}]:{self.share.metadata['gamePort']}" if ":" in host else
                       f"{host}:{self.share.metadata['gamePort']}")
        code = qrcode.QRCode(border=4)
        code.add_data(link)
        matrix = code.get_matrix()
        scale = min(4, 180 // len(matrix))
        width = len(matrix) * scale
        pixels = b"".join(b"".join((b"\x12\x1e\x2a" if cell else b"\xff\xff\xff") * scale
                                  for cell in row) * scale for row in matrix)
        self.qr = tk.PhotoImage(data=f"P6\n{width} {width}\n255\n".encode("ascii") + pixels, format="PPM")
        self.qr_label.configure(image=self.qr, text="", width=self.qr.width(), height=self.qr.height(), padx=0, pady=0)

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
