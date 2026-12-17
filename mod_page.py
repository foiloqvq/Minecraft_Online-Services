import re
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import modrinth
from blocklink import mod_files


class ModPage:
    def __init__(self, app, tab, list_colors, resolve_mod_directory):
        self.app = app
        self.tab = tab
        self.resolve_mod_directory = resolve_mod_directory
        self.results = []
        self.files = {}
        self.busy = False
        self.local_status = tk.StringVar()
        self.catalog_status = tk.StringVar()
        self.game = tk.StringVar(value=app.version.get())
        self.loader = tk.StringVar(value="Fabric")
        self.query = tk.StringVar()

        location = ttk.Frame(tab, style="Card.TFrame", padding=12)
        location.pack(fill="x", pady=(0, 8))
        ttk.Label(location, text="游戏实例", style="Heading.Card.TLabel").pack(anchor="w")
        row = ttk.Frame(location, style="Card.TFrame")
        row.pack(fill="x", pady=(6, 0))
        self.instances = ttk.Combobox(row, state="readonly")
        self.instances.pack(side="left", fill="x", expand=True)
        self.instances.bind("<<ComboboxSelected>>", self.select)
        ttk.Button(row, text="选择游戏目录", command=app.pick_join).pack(side="left", padx=(7, 0))
        ttk.Button(row, text="添加启动器目录", command=app.pick_instance_root).pack(side="left", padx=(7, 0))
        ttk.Label(location, textvariable=app.in_path, style="Muted.Card.TLabel", wraplength=655).pack(anchor="w", pady=(5, 0))

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        body.columnconfigure((0, 1), weight=1, uniform="manager")
        body.rowconfigure(0, weight=1)
        local = ttk.Frame(body, style="Card.TFrame", padding=12)
        local.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        online = ttk.Frame(body, style="Card.TFrame", padding=12)
        online.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        ttk.Label(local, text="已安装的 Mod", style="Heading.Card.TLabel").pack(anchor="w")
        ttk.Label(local, textvariable=self.local_status, style="Status.Card.TLabel", wraplength=270).pack(anchor="w", pady=(5, 5))
        self.installed = self.listbox(local, list_colors)
        self.installed.bind("<<ListboxSelect>>", lambda _: self.update_controls())
        buttons = ttk.Frame(local, style="Card.TFrame")
        buttons.pack(fill="x", pady=(8, 0))
        self.remove_button = ttk.Button(buttons, text="删除选中", command=self.delete)
        self.remove_button.pack(side="left")
        ttk.Button(buttons, text="检查 Mod", command=self.refresh).pack(side="left", padx=5)

        ttk.Label(online, text="搜索 Modrinth", style="Heading.Card.TLabel").pack(anchor="w")
        filters = ttk.Frame(online, style="Card.TFrame")
        filters.pack(fill="x", pady=(6, 4))
        ttk.Label(filters, text="游戏版本", style="Muted.Card.TLabel").pack(side="left")
        ttk.Entry(filters, width=9, textvariable=self.game).pack(side="left", padx=5)
        ttk.Combobox(filters, values=modrinth.LOADERS, state="readonly", width=9,
                     textvariable=self.loader).pack(side="left")
        query = ttk.Frame(online, style="Card.TFrame")
        query.pack(fill="x", pady=(3, 4))
        field = ttk.Entry(query, width=12, textvariable=self.query)
        field.pack(side="left", fill="x", expand=True)
        app.input_hint(field, self.query, "例如 Sodium 或 JEI")
        field.bind("<Return>", lambda _: self.search())
        self.search_button = ttk.Button(query, text="搜索", command=self.search)
        self.search_button.pack(side="left", padx=(6, 0))
        self.found = self.listbox(online, list_colors)
        self.found.bind("<<ListboxSelect>>", lambda _: self.update_controls())
        self.install_button = ttk.Button(online, text="安装选中及必需依赖", style="Primary.TButton", command=self.install)
        self.install_button.pack(anchor="w", pady=(7, 0))
        ttk.Label(online, textvariable=self.catalog_status, style="Status.Card.TLabel", wraplength=270).pack(anchor="w", pady=(5, 0))
        app.in_path.trace_add("write", self.path_updated)
        self.target_changed()

    def listbox(self, parent, colors):
        panel = ttk.Frame(parent, style="Card.TFrame")
        panel.pack(fill="both", expand=True)
        listing = tk.Listbox(panel, height=6, bg=colors[0], fg=colors[1], selectbackground=colors[2],
                             relief="flat", highlightthickness=0, exportselection=False, activestyle="none")
        bar = ttk.Scrollbar(panel, command=listing.yview)
        bar.pack(side="right", fill="y")
        listing.configure(yscrollcommand=bar.set)
        listing.pack(side="left", fill="both", expand=True)
        return listing

    def choices(self):
        self.instances.configure(values=self.app.instance_list.cget("values"))
        index = self.app.instance_list.current()
        if index >= 0:
            self.instances.current(index)
        else:
            self.instances.set("")

    def select(self, _):
        index = self.instances.current()
        if index >= 0:
            self.app.instance_list.current(index)
            self.app.select_instance(None)

    def target(self):
        value = self.app.in_path.get().strip()
        return self.resolve_mod_directory(Path(value)) if value else None

    def path_updated(self, *_):
        if self.app.active_page is self.tab:
            self.target_changed()

    def target_changed(self):
        label = self.app.instance_list.get()
        selected = self.app.instance_versions.get(label)
        title = label.split(" · ", 1)[0]
        if selected and selected[1].known:
            version = selected[1]
            self.game.set(version.minecraft)
            if version.loader in modrinth.LOADERS:
                self.loader.set(version.loader)
            self.choices()
            self.refresh()
            return
        if not title and self.app.in_path.get():
            title = Path(self.app.in_path.get()).name
        version = re.search(r"\b1\.\d+(?:\.\d+)?\b|\b26\.\d+(?:\.\d+)?\b", title)
        if version:
            self.game.set(version.group())
        for loader in ("NeoForge", "Fabric", "Forge", "Quilt"):
            if loader.lower() in title.lower():
                self.loader.set(loader)
                break
        self.choices()
        self.refresh()

    def update_controls(self):
        self.search_button.configure(state="disabled" if self.busy else "normal")
        self.remove_button.configure(state="normal" if self.installed.curselection() and not self.busy else "disabled")
        self.install_button.configure(state="normal" if self.target() and self.found.curselection() and not self.busy else "disabled")

    def refresh(self):
        self.installed.delete(0, "end")
        self.files = {}
        target = self.target()
        if target:
            try:
                self.files = mod_files(target)
                for file in self.files.values():
                    self.installed.insert("end", file.name)
                self.local_status.set(f"发现 {len(self.files)} 个启用的 Mod")
            except (OSError, ValueError) as error:
                self.local_status.set(str(error))
        else:
            self.local_status.set("选择游戏实例后检查 Mod。")
        self.update_controls()

    def delete(self):
        selection = self.installed.curselection()
        if not selection or self.busy:
            return
        name = self.installed.get(selection[0])
        file = self.files.get(name.casefold())
        if file and file.parent == self.target() and messagebox.askyesno("删除 Mod", f"确认从当前实例删除？\n\n{file}"):
            try:
                file.unlink()
            except OSError as error:
                messagebox.showerror("删除失败", str(error))
            self.refresh()
            self.app.rescan_mods()

    def work(self, operation, finish):
        self.busy = True
        self.update_controls()

        def enable():
            self.busy = False
            self.update_controls()

        self.app.run_job(operation, finish, self.catalog_status.set, enable)

    def search(self):
        if self.busy:
            return
        game, loader = self.game.get().strip(), self.loader.get()
        if not game:
            self.catalog_status.set("请填写 Minecraft 游戏版本。")
            return
        self.results = []
        self.found.delete(0, "end")
        self.catalog_status.set("搜索兼容的 Mod…")
        self.search_filter = game, loader
        query = self.query.get().strip()
        self.work(lambda: modrinth.search(query, game, loader), self.display_results)

    def display_results(self, hits):
        self.results = hits
        for hit in hits:
            self.found.insert("end", f"{hit['title']} · {hit['author']}")
        self.catalog_status.set(f"找到 {len(hits)} 个结果" if hits else "没有找到兼容的 Mod。")

    def install(self):
        selection = self.found.curselection()
        target = self.target()
        if not target or not selection or self.busy:
            return
        hit = self.results[selection[0]]
        game, loader = self.search_filter
        if (game, loader) != (self.game.get().strip(), self.loader.get()):
            self.catalog_status.set("版本筛选已更改，请重新搜索。")
            return
        if not messagebox.askyesno("安装 Mod", f"{hit['title']} · Minecraft {game} / {loader}\n\n安装到 {target}？"):
            return
        self.catalog_status.set("正在读取 Mod 及必需依赖…")
        self.work(lambda: modrinth.install(modrinth.install_plan(hit["project_id"], game, loader), target,
                                         lambda status: self.app.post(self.catalog_status.set, status)),
                  self.installed_online)

    def installed_online(self, count):
        self.catalog_status.set(f"安装完成，新增 {count} 个文件。")
        self.refresh()
        self.app.rescan_mods()
