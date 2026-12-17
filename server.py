import concurrent.futures
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from blocklink import DATA, fetch, get_json, json_read, json_write


MOJANG = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
FABRIC = "https://meta.fabricmc.net/v2/versions"
FORGE = "https://maven.minecraftforge.net/net/minecraftforge/forge"
NEOFORGE = "https://maven.neoforged.net/releases/net/neoforged/neoforge"
NEOFORGE_MIRROR = "https://bmclapi2.bangbang93.com/maven/net/neoforged/neoforge"
VERSION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,79}")
LOADERS = ("Fabric", "Forge", "NeoForge", "Vanilla")
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def minecraft_details(version):
    catalog = get_json(MOJANG)
    match = next((item for item in catalog["versions"] if item["id"] == version), None)
    if not match:
        raise ValueError(f"Mojang 版本列表里没有 {version}。")
    return get_json(match["url"])


def neoforge_download(path, destination=None):
    try:
        return fetch(NEOFORGE + path, destination, timeout=10)
    except OSError:
        return fetch(NEOFORGE_MIRROR + path, destination)


def loader_build(version, loader, requested):
    if not VERSION.fullmatch(version) or (requested and not VERSION.fullmatch(requested)):
        raise ValueError("版本号格式错误。")
    if loader == "Vanilla":
        return ""
    if loader == "Fabric":
        builds = [item["loader"] for item in get_json(f"{FABRIC}/loader/{version}")]
        if requested and any(item["version"] == requested for item in builds):
            return requested
        choices = [item["version"] for item in builds if item["stable"]] or [item["version"] for item in builds]
    else:
        metadata = (fetch(FORGE + "/maven-metadata.xml") if loader == "Forge"
                    else neoforge_download("/maven-metadata.xml"))
        builds = [item.text for item in ET.fromstring(metadata).findall(".//versions/version")]
        if loader == "Forge":
            parts = version.split(".")
            if len(parts) < 2 or parts[0] != "1" or not parts[1].isdigit() or int(parts[1]) < 17:
                raise ValueError("目前支持 Minecraft 1.17 及以上的 Forge 专用服务器。")
            prefix = version + "-"
            available = [build.removeprefix(prefix) for build in builds if build.startswith(prefix)]
        else:
            parts = version.split(".")
            if len(parts) < 2 or parts[0] != "1" or not all(part.isdigit() for part in parts):
                raise ValueError("这个 Minecraft 版本的 NeoForge 请使用「共享已有服务器」。")
            prefix = ".".join((parts + ["0"])[1:3]) + "."
            available = [build for build in builds if build.startswith(prefix)]
        choices = [item for item in available if re.fullmatch(r"\d+(\.\d+)+", item)]
        choices.sort(key=lambda item: tuple(map(int, item.split("."))), reverse=True)
        if requested and requested in available:
            return requested
    if requested:
        if requested not in choices:
            raise ValueError(f"{loader} 没有为 Minecraft {version} 发布 {requested}。")
        return requested
    if not choices:
        raise ValueError(f"找不到与 Minecraft {version} 对应的 {loader} 正式版本。")
    return choices[0]


def java_major_64(executable):
    try:
        result = subprocess.run([str(executable), "-XshowSettings:properties", "-version"], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=HIDDEN, timeout=8)
        match = re.search(rb'version "(?:1\.)?(\d+)', result.stdout)
        width = re.search(rb"^\s*sun\.arch\.data\.model\s*=\s*64\s*$", result.stdout, re.MULTILINE)
        return int(match.group(1)) if result.returncode == 0 and match and width else None
    except (OSError, subprocess.SubprocessError):
        return None


def java_for(major, update):
    destination = DATA / "java" / str(major)
    candidates = list(destination.glob("*/bin/java.exe"))
    if system_java := shutil.which("java"):
        candidates.insert(0, Path(system_java))
    if java_home := os.environ.get("JAVA_HOME"):
        candidates.insert(0, Path(java_home) / "bin" / "java.exe")
    candidates += list((Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Java").glob("*/bin/java.exe"))
    minecraft = Path(os.environ.get("APPDATA", Path.home())) / ".minecraft"
    candidates += list((minecraft / "runtime").glob("**/bin/java.exe"))
    for exe in candidates:
        if java_major_64(exe) == major:
            return exe

    update(f"正在下载 64 位 Java {major}。首次开服需要联网。")
    query = urllib.parse.urlencode({"java_version": major, "os": "windows", "arch": "x86_64",
                                    "archive_type": "zip", "java_package_type": "jre",
                                    "availability_types": "CA", "javafx_bundled": "false", "latest": "true"})
    packages = get_json("https://api.azul.com/metadata/v1/zulu/packages/?" + query)
    package = next((item for item in packages if item.get("download_url", "").endswith("-win_x64.zip")), None)
    if not package:
        raise ValueError(f"找不到 Java {major} 的 Windows x64 运行时，请安装对应版本再重试。")
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as temporary:
        stage = Path(temporary)
        archive = stage / "runtime.zip"
        fetch(package["download_url"], archive, package.get("sha256_hash"))
        with zipfile.ZipFile(archive) as source:
            for member in source.infolist():
                path = stage / member.filename
                if not path.resolve().is_relative_to(stage.resolve()):
                    raise ValueError("Java 压缩包路径校验失败。")
            source.extractall(stage)
        executable = next(stage.glob("*/bin/java.exe"), None)
        if not executable or java_major_64(executable) != major:
            raise ValueError("下载的 Java 运行时校验失败。")
        extracted = executable.parent.parent
        installed = destination / extracted.name
        if installed.exists():
            installed = destination / (extracted.name + "-" + stage.name)
        extracted.rename(installed)
        return installed / "bin" / "java.exe"


def install_loader(version, loader, build, installation, java, detail, update):
    installation.mkdir(parents=True, exist_ok=True)
    target = installation / "server.jar"
    if loader == "Vanilla":
        if not target.is_file():
            server = detail["downloads"]["server"]
            update("正在下载 Mojang 服务器。")
            fetch(server["url"], target, server["sha1"], server["size"], algorithm="sha1")
        return ["-jar", str(target), "nogui"]
    if loader == "Fabric":
        if not target.is_file():
            installer = next(item["version"] for item in get_json(FABRIC + "/installer") if item["stable"])
            update(f"正在下载 Fabric {build} 服务器。")
            fetch(f"{FABRIC}/loader/{version}/{build}/{installer}/server/jar", target)
        return ["-jar", str(target), "nogui"]

    group = "minecraftforge/forge" if loader == "Forge" else "neoforged/neoforge"
    artifact = f"{version}-{build}" if loader == "Forge" else build
    args = installation / "libraries" / "net" / group / artifact / "win_args.txt"
    marker = installation / "blocklink-installed.json"
    if not args.is_file() or not marker.is_file():
        installer = installation / "loader-installer.jar"
        filename = f"{loader.lower()}-{artifact}-installer.jar"
        update(f"正在下载 {loader} {build} 安装器。")
        if loader == "Forge":
            fetch(f"{FORGE}/{artifact}/{filename}", installer)
        else:
            neoforge_download(f"/{artifact}/{filename}", installer)
        update(f"正在安装 {loader} 服务器与依赖。")
        subprocess_log([str(java), "-Dfile.encoding=UTF-8", "-jar", str(installer), "--installServer"],
                       installation, update, timeout=900)
        if not args.is_file():
            raise ValueError(f"{loader} 安装完成后没有生成启动参数。请查看日志。")
        json_write(marker, {"loader": loader, "version": build})
    return ["@" + str(args), "nogui"]


def subprocess_log(command, directory, update, timeout=None):
    with subprocess.Popen(command, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", creationflags=HIDDEN) as process:
        def collect():
            for line in process.stdout:
                update(line.rstrip())

        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        try:
            result = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise ValueError("安装器等待超时。") from None
        finally:
            reader.join()
        if result:
            raise ValueError(f"安装器退出，代码 {result}。请查看日志。")


class MinecraftServer:
    def __init__(self, room, update, ready, finished):
        self.room = room
        self.update = update
        self.ready = ready
        self.finished = finished
        self.process = None
        self.stopping = threading.Event()
        self.lock = threading.Lock()

    def run(self, version, loader, requested, port, memory, accepted):
        try:
            if not accepted:
                raise ValueError("请先阅读并同意 Minecraft EULA。")
            installation = self.room / "server"
            config = installation / "blocklink-server.json"
            saved = json_read(config, {})
            if saved and (saved["version"] != version or saved["loader"] != loader
                          or (requested and saved["build"] != requested and loader != "Vanilla")):
                raise ValueError(f"这个存档使用 {loader} {saved['build']}。请填写原加载器版本。")
            detail = {}
            if saved.get("java"):
                build, major = saved["build"], saved["java"]
                if loader == "Vanilla" and not (installation / "server.jar").is_file():
                    detail = minecraft_details(version)
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                    details_task = executor.submit(minecraft_details, version)
                    build = loader_build(version, loader, requested)
                    detail = details_task.result()
                major = detail.get("javaVersion", {}).get("majorVersion", 8)
            java = java_for(major, self.update)
            args = install_loader(version, loader, build, installation, java, detail, self.update)
            json_write(config, {"version": version, "loader": loader, "build": build, "java": major})
            (installation / "eula.txt").write_text("eula=true\n", encoding="ascii")
            self.properties(installation / "server.properties", port)
            self.update(f"正在启动 Minecraft {version} / {loader} {build}，会生成世界并加载 Mod。")
            with self.lock:
                if self.stopping.is_set():
                    return
                command = [str(java), "-Dfile.encoding=UTF-8", "-Xms512M", f"-Xmx{memory}M", *args]
                self.process = subprocess.Popen(command, cwd=installation, stdin=subprocess.PIPE,
                                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                encoding="utf-8", errors="replace", creationflags=HIDDEN)
            announced = False
            heap_error = False
            with self.process:
                for line in self.process.stdout:
                    self.update(line.rstrip())
                    if "Could not reserve enough space" in line:
                        heap_error = True
                    if not announced and re.search(r'Done \([^)]+\)! For help', line) and not self.stopping.is_set():
                        announced = True
                        self.ready(build)
                code = self.process.wait()
            if not self.stopping.is_set():
                if heap_error:
                    self.update(f"开服失败：Java 无法分配 {memory} MiB 内存。请在「连接设置」调低服务器内存后重试。")
                elif code and not announced:
                    self.update(f"开服失败：服务器在启动完成前退出，代码 {code}。请查看运行日志。")
                else:
                    self.update(f"服务器已退出，代码 {code}。")
        except Exception as error:
            self.update(f"开服失败：{error}")
        finally:
            self.finished()

    @staticmethod
    def properties(path, port):
        original = path.read_text(encoding="latin-1").splitlines() if path.exists() else []
        updates = {"server-port": str(port), "server-ip": "", "motd": "BlockLink",
                   "enable-rcon": "false", "online-mode": "true"}
        lines = [line for line in original if line.split("=", 1)[0].strip() not in updates]
        lines += [f"{key}={value}" for key, value in updates.items()]
        path.write_text("\n".join(lines) + "\n", encoding="latin-1")

    def stop(self):
        with self.lock:
            self.stopping.set()
            process = self.process
            if not process or process.poll() is not None:
                return
            try:
                process.stdin.write("stop\n")
                process.stdin.flush()
            except (OSError, ValueError):
                pass
