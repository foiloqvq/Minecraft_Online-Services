import hashlib
import html
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from functools import lru_cache
from pathlib import Path


APP = "方块联机"
AUTHOR = "大肥龙"
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "BlockLink"
DISCOVERY_PORT = 37654
DISCOVERY_QUERY = b"BlockLink/1 discover"
MINECRAFT_LAN = ("224.0.2.60", 4445)
MAX_MODS = 5000
MAX_FILE = 4 * 1024**3
TOKEN = re.compile(r"[0-9a-f]{32}")
WINDOWS_RESERVED = re.compile(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)")


def mod_name(name):
    return (
        isinstance(name, str) and 5 <= len(name) <= 180 and name.lower().endswith(".jar")
        and not name.startswith((" ", ".")) and not WINDOWS_RESERVED.match(name)
        and not any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
    )


def digest(file, algorithm="sha256"):
    checksum = hashlib.new(algorithm)
    with Path(file).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def json_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def json_read(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def direct_opener(proxy=True):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    if proxy:
        return urllib.request.build_opener()
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def fetch(url, path=None, checksum=None, size=None, *, peer=False, algorithm="sha256", timeout=35, replace=True):
    request = urllib.request.Request(url, headers={"User-Agent": "BlockLink/1.0"})
    opener = direct_opener(not peer)
    with opener.open(request, timeout=timeout) as response:
        if path is None:
            raw = response.read(12 * 1024 * 1024 + 1)
            if len(raw) > 12 * 1024 * 1024:
                raise ValueError("服务器返回的清单过大。")
            return raw
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".blocklink-{uuid.uuid4().hex}.part")
        try:
            hash_value = hashlib.new(algorithm)
            written = 0
            with temporary.open("xb") as output:
                for block in iter(lambda: response.read(1024 * 1024), b""):
                    written += len(block)
                    if (size is not None and written > size) or written > MAX_FILE:
                        raise ValueError(f"文件超过预期大小：{path.name}")
                    output.write(block)
                    hash_value.update(block)
            if (size is not None and written != size) or (checksum and hash_value.hexdigest() != checksum):
                raise ValueError(f"文件校验失败：{path.name}")
            if replace:
                temporary.replace(path)
            elif os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def get_json(url, *, peer=False):
    return json.loads(fetch(url, peer=peer))


def local_ips():
    preferred = None
    addresses = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            preferred = sock.getsockname()[0]
            addresses.add(preferred)
    except OSError:
        pass
    try:
        addresses.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    accessible = (address for address in addresses if not ipaddress.ip_address(address).is_loopback
                  and not ipaddress.ip_address(address).is_link_local)
    return sorted(accessible, key=lambda address: (address != preferred, address))


def invite_base(url):
    parts = urllib.parse.urlsplit(url.strip())
    if (parts.scheme != "http" or not parts.hostname or parts.username or parts.password
            or not parts.port or parts.query or parts.fragment or any(c.isspace() for c in parts.netloc)
            or not re.fullmatch(r"/r/[0-9a-f]{32}/?", parts.path)):
        raise ValueError("请输入方块联机生成的完整邀请链接。")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def url_host(host):
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def mod_files(directory):
    if not directory.is_dir():
        return {}
    result = {}
    for file in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if not file.is_file() or file.is_symlink() or not file.name.lower().endswith(".jar"):
            continue
        if not mod_name(file.name):
            raise ValueError(f"文件名无法在两端安全使用：{file.name}")
        if file.name.casefold() in result:
            raise ValueError(f"存在仅大小写不同的 Mod 文件：{file.name}")
        result[file.name.casefold()] = file
    return result


class RoomShare:
    def __init__(self, name, version, loader, loader_version, game_port, directory, apk=None):
        self.token = secrets.token_hex(16)
        self.directory = directory
        self.apk = apk
        self.discoverable = False
        self.announce_ip = ""
        self.httpd = None
        self.udp = None
        self.stopped = threading.Event()
        self.metadata = {
            "protocol": 1, "name": name, "version": version, "loader": loader,
            "loaderVersion": loader_version, "gamePort": game_port,
        }
        self.refresh_mods()

    def refresh_mods(self):
        files = {}
        for file in mod_files(self.directory).values():
            stat = file.stat()
            if stat.st_size > MAX_FILE:
                raise ValueError(f"Mod 文件超过 4 GB：{file.name}")
            sha = digest(file)
            final = file.stat()
            if (stat.st_size, stat.st_mtime_ns) != (final.st_size, final.st_mtime_ns):
                raise ValueError(f"文件正在修改，请稍后刷新：{file.name}")
            files[file.name] = (file, stat.st_size, stat.st_mtime_ns, sha)
        if len(files) > MAX_MODS:
            raise ValueError("房间的 Mod 数量超过上限。")
        metadata = dict(self.metadata, mods=[{"name": name, "size": size, "sha256": sha}
                        for name, (_, size, _, sha) in files.items()])
        self._snapshot = files, metadata
        self.metadata = metadata
        return len(files)

    def invite(self, host):
        return f"http://{url_host(host)}:{self.httpd.server_port}/r/{self.token}/"

    def start(self, port):
        room = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_bytes(self, payload, content_type):
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(payload)

            def send_file(self, file, name, size, content_type):
                with file.open("rb") as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(size))
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile)

            def do_GET(self):
                prefix = f"/r/{room.token}"
                path = urllib.parse.urlsplit(self.path).path
                try:
                    if path in (prefix, prefix + "/"):
                        self.send_bytes(room.landing(), "text/html; charset=utf-8")
                    elif path == prefix + "/manifest":
                        self.send_bytes(json.dumps(room._snapshot[1], ensure_ascii=False).encode(), "application/json; charset=utf-8")
                    elif path == prefix + "/android.apk" and room.apk and room.apk.is_file():
                        self.send_file(room.apk, "BlockLink-Android.apk", room.apk.stat().st_size,
                                       "application/vnd.android.package-archive")
                    elif path.startswith(prefix + "/mod/"):
                        name = urllib.parse.unquote(path[len(prefix + "/mod/"):])
                        record = room._snapshot[0].get(name)
                        if record is None:
                            self.send_error(404)
                            return
                        file, size, modified, _ = record
                        stat = file.stat()
                        if stat.st_size != size or stat.st_mtime_ns != modified or file.is_symlink():
                            self.send_error(409, "Mod changed. Reopen the invitation.")
                            return
                        self.send_file(file, name, size, "application/octet-stream")
                    else:
                        self.send_error(404)
                except (ConnectionError, TimeoutError):
                    pass
                except FileNotFoundError:
                    self.send_error(404)

            def setup(self):
                self.request.settimeout(20)
                super().setup()

        self.httpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        try:
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.bind(("", DISCOVERY_PORT))
            self.udp.settimeout(0.5)
        except OSError:
            if self.udp:
                self.udp.close()
                self.udp = None
        if self.udp:
            threading.Thread(target=self.discovery_loop, daemon=True).start()
        threading.Thread(target=self.announce_minecraft_lan, daemon=True).start()

    def announce_minecraft_lan(self):
        name = self.metadata["name"].replace("[", "［").replace("]", "］")
        port = self.metadata["gamePort"]
        packet = f"[MOTD]{name}[/MOTD][AD]{port}[/AD]".encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sender:
            sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            while not self.stopped.is_set():
                if self.discoverable:
                    try:
                        sender.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.announce_ip or "0.0.0.0"))
                        sender.sendto(packet, MINECRAFT_LAN)
                    except OSError:
                        pass
                self.stopped.wait(1.5)

    def discovery_loop(self):
        while not self.stopped.is_set():
            try:
                request, source = self.udp.recvfrom(128)
                if self.discoverable and request == DISCOVERY_QUERY:
                    data = json.dumps({"service": "BlockLink/1", "name": self.metadata["name"],
                                       "port": self.httpd.server_port, "token": self.token})
                    self.udp.sendto(data.encode(), source)
            except socket.timeout:
                continue
            except OSError:
                break

    def stop(self):
        self.stopped.set()
        if self.udp:
            self.udp.close()
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()

    def landing(self):
        escape = html.escape
        files, meta = self._snapshot
        prefix = f"/r/{self.token}"
        mods = "".join(f'<li><a href="{prefix}/mod/{urllib.parse.quote(name)}">{escape(name)}</a></li>'
                       for name in files)
        apk = (f'<a class="button" href="{prefix}/android.apk">下载 Android 同步助手</a>'
               if self.apk and self.apk.is_file() else "")
        return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<title>{escape(meta["name"])} · 方块联机</title><style>
body{{margin:0;background:#f4f6ed;color:#1a2a21;font:16px/1.6 Inter,"Microsoft YaHei UI",system-ui,sans-serif}}
main{{max-width:630px;margin:auto;padding:42px 22px}}section{{background:#fcfdf8;border:1px solid #d6ddcf;border-radius:14px;padding:20px;margin:20px 0}}
h1{{margin:0;font-size:2.25rem;overflow-wrap:anywhere}}a{{color:#28543c}}
header,footer{{color:#516156;font-size:.88rem}}header{{margin-bottom:.6rem}}footer{{margin-top:27px}}
input{{width:min(24ch,95%);background:#f4f6ed;color:#1a2a21;border:1px solid #b7c4b6;border-radius:5px;padding:5px 6px;font:inherit}}
.button,button{{display:inline-block;background:#254d38;color:#f4f6ed;padding:9px 13px;border:0;border-radius:7px;text-decoration:none;font:inherit;cursor:pointer}}
button{{padding:5px 9px}}li{{overflow-wrap:anywhere}}
</style></head><body><main><header>方块联机 · 房间邀请</header><h1>{escape(meta["name"])}</h1>
<section><strong>Minecraft Java {escape(meta["version"])}</strong><br>
{escape(meta["loader"])} {escape(meta["loaderVersion"])}
<p><label for="server">游戏地址</label><br><input id="server" readonly> <button id="copy" type="button">复制</button></p></section>
{apk}<p>安装后，打开同步助手扫描电脑上的邀请二维码，或粘贴当前网页地址。</p>
<section><strong>手动下载 Mod（{len(files)}）</strong><ul>{mods}</ul></section>
<footer>开发者 · {AUTHOR}</footer>
<script>
const address = document.getElementById('server');
address.value = location.hostname + ':{meta["gamePort"]}';
document.getElementById('copy').addEventListener('click', (event) => {{
  address.select();
  if (document.execCommand('copy')) event.currentTarget.textContent = '已复制';
}});
</script>
</main></body></html>""".encode()


@lru_cache(maxsize=1)
def broadcast_targets(_minute):
    targets = {"255.255.255.255", "127.0.0.1"}
    if os.name == "nt":
        import subprocess
        command = ("Get-NetIPAddress -AddressFamily IPv4 | "
                   "ForEach-Object { \"$($_.IPAddress)/$($_.PrefixLength)\" }")
        try:
            output = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", command],
                                             creationflags=subprocess.CREATE_NO_WINDOW, timeout=4)
            for line in output.decode("ascii", errors="ignore").splitlines():
                network = ipaddress.ip_interface(line.strip()).network
                if network.prefixlen < 31:
                    targets.add(str(network.broadcast_address))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return targets


def discover(refresh_interfaces=False):
    if refresh_interfaces:
        broadcast_targets.cache_clear()
    rooms = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.2)
        for target in broadcast_targets(int(time.monotonic() // 60)):
            try:
                sock.sendto(DISCOVERY_QUERY, (target, DISCOVERY_PORT))
            except OSError:
                continue
        deadline = time.monotonic() + 1.6
        while time.monotonic() < deadline:
            try:
                data, address = sock.recvfrom(2048)
                item = json.loads(data)
                if item["service"] == "BlockLink/1" and TOKEN.fullmatch(item["token"]):
                    port = int(item["port"])
                    if 1 <= port <= 65535:
                        url = f"http://{address[0]}:{port}/r/{item['token']}/"
                        previous = rooms.get(item["token"])
                        if previous is None or url < previous[0]:
                            rooms[item["token"]] = url, str(item["name"])[:100]
            except (socket.timeout, ConnectionResetError, ValueError, KeyError, TypeError):
                continue
    return dict(sorted(rooms.values(), key=lambda entry: (entry[1].casefold(), entry[0])))


def get_room(url):
    url = invite_base(url)
    manifest = get_json(url + "/manifest", peer=True)
    if not isinstance(manifest, dict) or manifest.get("protocol") != 1:
        raise ValueError("无法识别邀请清单版本。")
    for key in ("name", "version", "loader", "loaderVersion"):
        if not isinstance(manifest.get(key), str) or len(manifest[key]) > 120:
            raise ValueError("邀请清单缺少房间资料。")
    files = manifest.get("mods")
    port = manifest.get("gamePort")
    if type(port) is not int or not 1 <= port <= 65535 or not isinstance(files, list) or len(files) > MAX_MODS:
        raise ValueError("邀请清单格式错误。")
    seen = set()
    for file in files:
        if not isinstance(file, dict):
            raise ValueError("邀请清单包含无效文件。")
        name = file.get("name")
        size = file.get("size")
        sha = file.get("sha256")
        if (not mod_name(name) or type(size) is not int or not 0 <= size <= MAX_FILE
                or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha) or name.casefold() in seen):
            raise ValueError("邀请清单包含无效或重复的 Mod。")
        seen.add(name.casefold())
    manifest["url"] = url
    manifest["address"] = f"{url_host(urllib.parse.urlsplit(url).hostname)}:{port}"
    return manifest


def scan_mods(room, target):
    if not target.parent.is_dir():
        raise ValueError("所选游戏目录不存在。")
    if target.is_symlink():
        raise ValueError("请选择实际的 Mod 目录。")
    if target.exists() and not target.is_dir():
        raise ValueError("所选游戏目录下的 mods 是文件。")
    current = mod_files(target)
    if room is None:
        return [], [], [file.name for file in current.values()]
    expected = {spec["name"].casefold() for spec in room["mods"]}
    extras = [file.name for key, file in current.items() if key not in expected]
    missing = []
    conflicts = []
    for spec in room["mods"]:
        file = current.get(spec["name"].casefold())
        candidate = target / spec["name"]
        if file is None and not candidate.exists() and not candidate.is_symlink():
            missing.append(spec)
        elif file is None or file.stat().st_size != spec["size"] or digest(file) != spec["sha256"]:
            conflicts.append(spec["name"])
    return missing, conflicts, extras


def sync_mods(room, target, update):
    missing, conflicts, extras = scan_mods(room, target)
    if conflicts:
        raise ValueError("以下同名文件内容不同，请检查所选实例或手动处理后重试。\n" + "\n".join(conflicts))
    if not missing:
        return 0, extras
    target.mkdir(parents=True, exist_ok=True)
    staging = target / f".blocklink-{uuid.uuid4().hex}"
    try:
        for index, spec in enumerate(missing, 1):
            name = spec["name"]
            update(f"正在下载 {index}/{len(missing)}  {name}")
            fetch(room["url"] + "/mod/" + urllib.parse.quote(name, safe=""),
                  staging / name, spec["sha256"], spec["size"], peer=True)
        for spec in missing:
            name = spec["name"]
            try:
                os.link(staging / name, target / name)
            except FileExistsError:
                raise ValueError(f"同步期间出现同名文件，请检查后重试：{name}") from None
            except OSError:
                with (staging / name).open("rb") as source, (target / name).open("xb") as output:
                    try:
                        shutil.copyfileobj(source, output)
                    except OSError:
                        output.close()
                        (target / name).unlink()
                        raise
    finally:
        if staging.is_dir():
            shutil.rmtree(staging)
    return len(missing), extras
