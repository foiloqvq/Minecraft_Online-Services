# 方块联机

方块联机让运行 Minecraft Java 版的 Windows 电脑和 Android 手机加入同一个服务器。Windows 端可开服、生成邀请以及同步 Mod，Android 端可扫码、发现房间和同步 Mod。游戏仍由 PCL、Zalith Launcher 2 或 Fold Craft Launcher（FCL）启动。

开发者 · **大肥龙**

## 快速下载

**[↓ 下载 Windows 版（EXE）](https://github.com/foiloqvq/Minecraft_Online-Services/releases/latest/download/BlockLink.exe)**　**[↓ 下载 Android 版（APK）](https://github.com/foiloqvq/Minecraft_Online-Services/releases/latest/download/BlockLink-Android.apk)**

[网页版](https://foiloqvq.github.io/Minecraft_Online-Services/)提供下载和房间邀请入口。[版本记录](https://github.com/foiloqvq/Minecraft_Online-Services/releases)可查看历次发布。

Windows 版可从「快速下载」页添加桌面快捷方式。Android 安装后，应用列表里会显示方块联机图标。在支持固定快捷方式的手机上，也可以在应用内点「添加到手机桌面」。

## 同一个 Wi-Fi 或局域网

1. **房主**下载并双击 `BlockLink.exe`。填写和大家客户端一致的 Minecraft 版本与加载器。首次建议用默认的 **Minecraft 1.21.1 + Fabric**，并在启动器中安装房间最终显示的 Fabric Loader 版本。
2. 有 Mod 时先选「导入一套 Mod」，选择现有游戏目录或它的 `mods` 文件夹。已有专用服务器时，可用「导入客户端 Mod」添加要分享的文件，再用「共享已有服务器」发布邀请。服务器和客户端的 Mod 有区别时，分别使用「服务器 Mod 文件夹」和「共享 Mod 文件夹」核对。Fabric 安装包里声明为仅客户端或仅服务器的 Mod 会按声明放入对应目录。其他加载器的 Mod 请按各自要求放置。
3. 选「阅读协议」，同意 Minecraft EULA 后点「一键开服」。首次开服会联网下载服务端和所需 Java。看到房间已开放后，就可以分享二维码或邀请链接。如果 Windows 弹出防火墙提示，在受信任的家庭网络上允许方块联机和 Java 访问专用网络。
4. **手机玩家**安装 `BlockLink-Android.apk`（Android 7.0 或更新版本）。也可以用系统相机扫描电脑上的二维码，打开邀请网页下载 APK。安装后打开方块联机，点「扫描二维码」或粘贴邀请。房主勾选了「允许局域网搜索并获得邀请」时，也可点「搜索局域网」。
5. 在手机端看清游戏与加载器版本，再到 Zalith Launcher 2 或 FCL 安装同版本实例。返回方块联机点「选择文件夹」授权启动器的 `.minecraft` 目录，在「游戏版本」列表选择实例，也可以直接选择实例或其 `mods` 文件夹。Windows 在「加入房间」页自动查找版本，可以通过「添加启动器目录」补充 PCL 的位置。选择游戏版本即可查看已安装的 Mod，读取房主邀请后会自动对照房间清单，再点同步下载缺少的文件。
6. 复制**游戏地址**，在 Java 版「多人游戏 → 直接连接」中粘贴。房主也需要从 PCL 进入多人游戏，可以使用 `127.0.0.1:25565`（修改过游戏端口时填相应值）。有 Mod 时，房主自己的 PCL 实例也需要安装客户端 Mod。

## 游戏目录及连接

- Android 可能会隐藏启动器位于 `Android/data` 下的私有游戏目录。若系统文件选择器无法授权，使用「导出 Mod 压缩包」，再通过启动器提供的目录管理方式导入 ZIP 里 `mods` 下的 JAR。同步会校验文件的 SHA-256，已有且一致的文件直接跳过，有冲突时会列出文件。
- Windows 版「开房 → 连接设置」可以调整端口、服务器内存和邀请链接使用的电脑 IP。
- 默认连接方式是同一局域网。异地使用时，需要电脑和手机都已接入可以互访的虚拟局域网，并在电脑端「邀请使用的电脑 IP」填房主的虚拟网 IP。把生成的邀请链接或二维码发给玩家，局域网自动搜索可能不会经由虚拟网络转发。
- 如果局域网发现失败，先用扫码或邀请链接。手机应能访问房主选择的电脑 IP。用第三方服务器时，此工具发布的游戏地址使用同一个房主 IP，因此游戏服务器也应运行在房主电脑上，或由房主电脑转发游戏端口。
- Windows 的「加入房间」页和打开的 Android 应用会自动刷新同网房间。游戏版本列表会显示各版本的 Mod 数量，按启动器的版本隔离设置选择；需要时可直接指定该实例的游戏目录。
- 开房页勾选「在 Minecraft 和方块联机中广播房间」后，支持局域网组播的网络可在 Minecraft 多人游戏列表中看到房间，也可以继续用游戏地址直接连接。
- 「导入一套 Mod」在开服前向服务器和客户端共享目录导入文件。只需分享客户端文件时，可用「导入并分享 Mod」，开服后也能操作。手动复制到「共享 Mod 文件夹」后，点「发布共享清单」，好友重新读取原邀请即可看到变化。服务器加载的 Mod 需要重启服务器才能生效。

## 启动游戏与管理 Mod

- Android 可从「打开 Java 启动器」进入已安装的 Zalith Launcher 2 或 FCL，同时复制房间的游戏地址。启动 Java 后，在「多人游戏 → 直接连接」粘贴地址。
- 手机读到房间后，可以授权已有游戏实例并直接同步缺少的 Mod，也可以选「把房间整合包导入启动器」。整合包包含 Minecraft 版本、加载器版本和房主共享的 Mod。按启动器界面确认导入，再启动创建的游戏实例。
- Windows 和 Android 读取邀请后，会根据版本文件匹配 Minecraft、加载器及其版本。唯一匹配会自动选中，多份匹配时可从版本列表选择。电脑可用「添加启动器目录」补充 PCL 目录，手机需先授权启动器的 `.minecraft` 目录。找不到匹配时，可在 PCL 安装房间版本，或在手机导入房间整合包。
- Windows 和 Android 都有「Mod 管理」。选择实例后可以查看、删除单个本地 Mod，也可以用 Minecraft 版本、加载器和关键词从 Modrinth 搜索并安装。安装会下载目录里缺少的文件及 Modrinth 标记的必需依赖。
- Minecraft 自带的多人游戏登录验证默认开启。只接受可信房主提供的 Mod，并确认房主拥有共享这些 Mod 的授权。服务器世界、日志和下载缓存存放在 `%LOCALAPPDATA%\BlockLink`。
- 可一键部署原版、Fabric、1.17 及以上 Forge，以及支持的 1.x NeoForge 版本。较早的 Forge 或其它部署方式可以先自行启动，再发布匹配的共享目录与地址。外部仓库需要网络可达。

## 从源码打包

使用 Windows x64、Python 3.10 及以上、带 Tk 的 Python 和 JDK 11。运行 `python -m pip install -r requirements.txt pyinstaller`，然后运行 `build.ps1`。脚本下载所需 Android 工具和 ZXing，生成 APK 与 Windows EXE。APK 的签名密钥保存在本机 `%LOCALAPPDATA%\BlockLinkBuildSigning`，后续升级需使用同一密钥。
