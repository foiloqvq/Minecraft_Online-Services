import json
import re
import urllib.parse
from pathlib import Path

from blocklink import MAX_FILE, digest, fetch, get_json, mod_files, mod_name


API = "https://api.modrinth.com/v2/"
LOADERS = ("Fabric", "Forge", "NeoForge", "Quilt")


def request(path, **params):
    return get_json(API + path + ("?" + urllib.parse.urlencode(params) if params else ""))


def search(query, game, loader):
    facets = [["project_type:mod"], [f"versions:{game}"], [f"categories:{loader.lower()}"]]
    return request("search", query=query, facets=json.dumps(facets), limit=30)["hits"]


def install_plan(project, game, loader):
    loader = loader.lower()
    selected = {}
    visiting = set()

    def resolve(project_id, version_id=None):
        key = version_id or project_id
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9]{1,40}", key):
            raise ValueError("Modrinth 返回了无效的依赖标识。")
        if key in visiting:
            return
        if len(visiting) >= 60:
            raise ValueError("必需依赖数量过多。")
        visiting.add(key)
        if version_id:
            version = request(f"version/{version_id}")
        else:
            versions = request(f"project/{project_id}/version", game_versions=json.dumps([game]),
                               loaders=json.dumps([loader]))
            compatible = [item for item in versions if item["version_type"] == "release"]
            if not versions:
                raise ValueError(f"找不到支持 Minecraft {game} / {loader} 的版本（{project_id}）。")
            version = (compatible or versions)[0]
        if game not in version["game_versions"] or loader not in version["loaders"]:
            raise ValueError(f"依赖 {version['name']} 与所选游戏版本或加载器不兼容。")
        previous = selected.get(version["project_id"])
        if previous:
            if previous["version"] != version["id"]:
                raise ValueError("有两个依赖要求同一个 Mod 的不同版本。")
            return
        files = [item for item in version["files"] if mod_name(item["filename"])]
        if not files:
            raise ValueError(f"{version['name']} 没有可安装的 JAR 文件。")
        file = next((item for item in files if item["primary"]), files[0])
        url = urllib.parse.urlsplit(file["url"])
        checksum = file["hashes"].get("sha512")
        if (url.scheme != "https" or url.netloc != "cdn.modrinth.com"
                or not checksum or not re.fullmatch(r"[0-9a-f]{128}", checksum)
                or not 0 <= file["size"] <= MAX_FILE):
            raise ValueError("Modrinth 文件缺少有效的下载地址或校验值。")
        selected[version["project_id"]] = dict(file, checksum=checksum, version=version["id"])
        for dependency in version["dependencies"]:
            if dependency["dependency_type"] == "required":
                resolve(dependency["project_id"], dependency["version_id"])

    resolve(project)
    files = list(reversed(selected.values()))
    if len({item["filename"].casefold() for item in files}) != len(files):
        raise ValueError("依赖中有重复的文件名。")
    return files


def install(files, directory, report):
    directory = Path(directory)
    if not directory.parent.is_dir() or directory.is_symlink():
        raise ValueError("请选择有效的实例目录。")
    existing = mod_files(directory)
    missing = []
    for item in files:
        name = item["filename"]
        found = existing.get(name.casefold())
        if found and digest(found, "sha512") == item["checksum"]:
            continue
        if found or (directory / name).exists() or (directory / name).is_symlink():
            raise ValueError(f"已存在内容不同的同名文件：{name}")
        missing.append(item)
    for item in missing:
        report("正在安装 " + item["filename"])
        fetch(item["url"], directory / item["filename"], item["checksum"], item["size"], algorithm="sha512",
              replace=False)
    return len(missing)
