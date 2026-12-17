package app.blocklink.mobile;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.text.TextUtils;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Consumer;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

final class Storage {
    private static final String[] COLUMNS = {
        Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE
    };

    static final class Entry {
        final Uri uri;
        final String name;
        final boolean directory;
        final long size;

        Entry(Uri uri, Cursor row) {
            this.uri = uri;
            name = row.getString(1);
            directory = Document.MIME_TYPE_DIR.equals(row.getString(2));
            size = row.isNull(3) ? -1 : row.getLong(3);
        }
    }

    private final ContentResolver resolver;
    private final Uri tree;
    private final Uri instance;

    static final class GameInstance {
        final Uri id;
        final String label;
        final Uri uri;
        final GameVersion version;

        GameInstance(Uri id, String label, Uri uri, GameVersion version) {
            this.id = id;
            this.label = label;
            this.uri = uri;
            this.version = version;
        }
    }

    static final class ModScan {
        final List<Room.Mod> missing = new ArrayList<>();
        final List<String> conflicts = new ArrayList<>();
        final List<String> extras = new ArrayList<>();
    }

    Storage(Context context, Uri tree) {
        this(context, tree, null);
    }

    Storage(Context context, Uri tree, Uri instance) {
        resolver = context.getContentResolver();
        this.tree = tree;
        this.instance = instance;
    }

    Entry root() throws Exception {
        Uri document = instance != null ? instance : document(DocumentsContract.getTreeDocumentId(tree));
        try (Cursor row = resolver.query(document, COLUMNS, null, null, null)) {
            if (row == null || !row.moveToFirst()) {
                throw new IOException("无法访问所选文件夹，请重新授权。");
            }
            return new Entry(document, row);
        }
    }

    private Uri document(String id) {
        return DocumentsContract.buildDocumentUriUsingTree(tree, id);
    }

    private Map<String, Entry> entries(Uri folder) throws Exception {
        Map<String, Entry> files = new HashMap<>();
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, DocumentsContract.getDocumentId(folder));
        try (Cursor row = resolver.query(children, COLUMNS, null, null, null)) {
            if (row == null) {
                throw new IOException("无法读取 Mod 目录。");
            }
            while (row.moveToNext()) {
                Entry entry = new Entry(document(row.getString(0)), row);
                String key = Room.key(entry.name);
                if (files.put(key, entry) != null && key.endsWith(".jar")) {
                    throw new IOException("目录中存在仅大小写不同的同名 Mod：" + entry.name);
                }
            }
        }
        return files;
    }

    List<GameInstance> gameInstances() throws Exception {
        Entry chosen = root();
        List<Entry> roots = new ArrayList<>();
        roots.add(chosen);
        Map<String, Entry> nearby = entries(chosen.uri);
        Entry dotMinecraft = nearby.get(".minecraft");
        if (dotMinecraft != null && dotMinecraft.directory) {
            roots.add(dotMinecraft);
        }
        List<GameInstance> found = new ArrayList<>();
        for (Entry base : roots) {
            Map<String, Entry> baseFiles = entries(base.uri);
            Entry standalone = baseFiles.get(Room.key(base.name + ".json"));
            if (standalone != null && !standalone.directory) {
                found.add(new GameInstance(base.uri, base.name + " · 版本目录 · " + modCount(baseFiles) + " 个 Mod",
                    base.uri, readVersion(standalone.uri)));
            }
            Entry versions = baseFiles.get("versions");
            if (versions == null || !versions.directory) {
                continue;
            }
            int sharedCount = modCount(baseFiles);
            for (Entry version : entries(versions.uri).values()) {
                if (!version.directory) {
                    continue;
                }
                Map<String, Entry> files = entries(version.uri);
                Entry metadata = files.get(Room.key(version.name + ".json"));
                if (metadata == null || metadata.directory) {
                    continue;
                }
                boolean isolated = files.containsKey("mods") || files.containsKey("saves") ||
                    files.containsKey("options.txt") || files.containsKey("config") || files.containsKey("logs");
                int count = isolated ? modCount(files) : sharedCount;
                found.add(new GameInstance(version.uri, version.name + (isolated ? " · 版本目录" : " · 共用目录") + " · " + count + " 个 Mod",
                    isolated ? version.uri : base.uri, readVersion(metadata.uri)));
            }
        }
        found.sort(Comparator.comparing(item -> item.label, String.CASE_INSENSITIVE_ORDER));
        return found;
    }

    private GameVersion readVersion(Uri uri) {
        try (InputStream input = resolver.openInputStream(uri); ByteArrayOutputStream data = new ByteArrayOutputStream()) {
            if (input != null) {
                byte[] buffer = new byte[8192];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    if (data.size() + count > 2 * 1024 * 1024) break;
                    data.write(buffer, 0, count);
                }
                if (count == -1) {
                    return GameVersion.from(new JSONObject(new String(data.toByteArray(), StandardCharsets.UTF_8)));
                }
            }
        } catch (IOException | org.json.JSONException ignored) {
            // A damaged version file can still be selected manually.
        }
        return new GameVersion("", "", "");
    }

    private int modCount(Map<String, Entry> folder) throws Exception {
        Entry mods = folder.get("mods");
        if (mods == null || !mods.directory) {
            return 0;
        }
        int count = 0;
        for (Map.Entry<String, Entry> file : entries(mods.uri).entrySet()) {
            if (file.getKey().endsWith(".jar") && !file.getValue().directory) {
                count++;
            }
        }
        return count;
    }

    private Uri modFolder(boolean create) throws Exception {
        Entry folder = root();
        if (folder.name.equalsIgnoreCase("mods")) {
            return folder.uri;
        }
        Entry mods = entries(folder.uri).get("mods");
        if (mods != null && !mods.directory) {
            throw new IOException("所选目录下的 mods 是文件。请选择正确的游戏目录。");
        }
        if (mods != null) {
            return mods.uri;
        }
        if (!create) {
            return null;
        }
        Uri created = DocumentsContract.createDocument(resolver, folder.uri, Document.MIME_TYPE_DIR, "mods");
        if (created == null) {
            throw new IOException("无法创建 mods 文件夹。");
        }
        return created;
    }

    ModScan scan(Room room) throws Exception {
        return compare(room, modFolder(false));
    }

    private ModScan compare(Room room, Uri folder) throws Exception {
        Map<String, Entry> existing = folder == null ? Collections.emptyMap() : entries(folder);
        ModScan result = new ModScan();
        Set<String> expected = new HashSet<>();
        List<Room.Mod> required = room == null ? Collections.emptyList() : room.mods;
        for (Room.Mod mod : required) {
            String key = Room.key(mod.name);
            expected.add(key);
            Entry file = existing.get(key);
            if (file == null) {
                result.missing.add(mod);
            } else if (file.directory || (file.size >= 0 && file.size != mod.size) || !mod.sha.equals(checksum(file.uri))) {
                result.conflicts.add(mod.name);
            }
        }
        for (Map.Entry<String, Entry> item : existing.entrySet()) {
            if (!expected.contains(item.getKey()) && !item.getValue().directory && item.getKey().endsWith(".jar")) {
                result.extras.add(item.getValue().name);
            }
        }
        result.extras.sort(String.CASE_INSENSITIVE_ORDER);
        return result;
    }

    String sync(Context context, Room room, Consumer<String> update) throws Exception {
        if (room.mods.isEmpty()) {
            return "该房间没有共享 Mod。";
        }
        Uri folder = modFolder(true);
        ModScan result = compare(room, folder);
        List<Room.Mod> missing = result.missing;
        List<String> conflicts = result.conflicts;
        List<String> extras = result.extras;
        if (!conflicts.isEmpty()) {
            throw new IOException("同名 Mod 的内容不同。请在启动器中检查，或为房间选一个新实例。\n" +
                                  TextUtils.join("\n", conflicts.subList(0, Math.min(20, conflicts.size()))));
        }

        File staging = new File(context.getCacheDir(), "sync-" + UUID.randomUUID());
        if (!missing.isEmpty()) {
            if (!staging.mkdir()) {
                throw new IOException("无法创建暂存目录。");
            }
            try {
                for (int index = 0; index < missing.size(); index++) {
                    Room.Mod mod = missing.get(index);
                    update.accept("正在下载 " + (index + 1) + "/" + missing.size() + "  " + mod.name);
                    room.download(mod, new File(staging, Integer.toString(index)));
                }
                if (!java.util.Collections.disjoint(entries(folder).keySet(), missingKeys(missing))) {
                    throw new IOException("同步期间出现同名文件，请检查所选目录后重试。");
                }
                for (int index = 0; index < missing.size(); index++) {
                    Room.Mod mod = missing.get(index);
                    update.accept("正在写入 " + (index + 1) + "/" + missing.size() + "  " + mod.name);
                    install(folder, new File(staging, Integer.toString(index)), mod);
                }
            } finally {
                File[] cached = staging.listFiles();
                if (cached != null) {
                    for (File file : cached) {
                        file.delete();
                    }
                }
                staging.delete();
            }
        }
        String status = "同步完成，新增 " + missing.size() + " 个 Mod。";
        if (!extras.isEmpty()) {
            status += "\n已保留 " + extras.size() + " 个本地 Mod。若游戏提示不兼容，请检查：\n" +
                      TextUtils.join("\n", extras.subList(0, Math.min(12, extras.size())));
        }
        return status;
    }

    private static Set<String> missingKeys(List<Room.Mod> missing) {
        Set<String> keys = new HashSet<>();
        for (Room.Mod mod : missing) {
            keys.add(Room.key(mod.name));
        }
        return keys;
    }

    List<String> installedMods() throws Exception {
        return scan(null).extras;
    }

    void deleteMod(String name) throws Exception {
        Uri folder = modFolder(false);
        Entry file = folder == null ? null : entries(folder).get(Room.key(name));
        if (!Room.validName(name) || file == null || file.directory || !file.name.equals(name)) {
            throw new IOException("文件已变化，请重新检查 Mod。");
        }
        if (!DocumentsContract.deleteDocument(resolver, file.uri)) {
            throw new IOException("当前目录无法删除这个文件。");
        }
    }

    void installCatalog(Context context, List<Modrinth.Asset> assets, Consumer<String> update) throws Exception {
        Uri folder = modFolder(true);
        Map<String, Entry> existing = entries(folder);
        List<Modrinth.Asset> missing = new ArrayList<>();
        for (Modrinth.Asset asset : assets) {
            Entry present = existing.get(Room.key(asset.name));
            if (present == null) {
                missing.add(asset);
            } else if (present.directory || !asset.hash.equals(checksum(present.uri, "SHA-512"))) {
                throw new IOException("已存在内容不同的同名文件：" + asset.name);
            }
        }
        if (!missing.isEmpty()) {
            File stage = File.createTempFile("catalog-mod-", ".part", context.getCacheDir());
            try {
                for (Modrinth.Asset asset : missing) {
                    update.accept("正在安装 " + asset.name);
                    Modrinth.download(asset, stage);
                    if (entries(folder).containsKey(Room.key(asset.name))) {
                        throw new IOException("安装时出现同名文件：" + asset.name);
                    }
                    install(folder, stage, asset.name);
                }
            } finally {
                stage.delete();
            }
        }
    }

    private String checksum(Uri file) throws Exception {
        return checksum(file, "SHA-256");
    }

    private String checksum(Uri file, String algorithm) throws Exception {
        try (InputStream stream = resolver.openInputStream(file)) {
            if (stream == null) {
                throw new IOException("无法读取本地 Mod。");
            }
            return Room.sha(stream, algorithm);
        }
    }

    private void install(Uri folder, File source, Room.Mod mod) throws Exception {
        install(folder, source, mod.name);
    }

    private void install(Uri folder, File source, String filename) throws Exception {
        String name = "blocklink-" + UUID.randomUUID() + ".part";
        Uri temporary = DocumentsContract.createDocument(resolver, folder, "application/octet-stream", name);
        if (temporary == null) {
            throw new IOException("无法写入所选目录，可改用压缩包导出。");
        }
        Uri cleanup = temporary;
        try {
            try (InputStream input = new FileInputStream(source); OutputStream output = output(resolver, temporary)) {
                copy(input, output);
            }
            Uri renamed = DocumentsContract.renameDocument(resolver, temporary, filename);
            if (renamed == null) {
                throw new IOException("所选目录不支持更名，可改用压缩包导出。");
            }
            cleanup = renamed;
            try (Cursor row = resolver.query(renamed, COLUMNS, null, null, null)) {
                if (row == null || !row.moveToFirst() || !filename.equals(row.getString(1))) {
                    throw new IOException("写入时出现同名文件：" + filename);
                }
            }
            cleanup = null;
        } finally {
            if (cleanup != null) {
                DocumentsContract.deleteDocument(resolver, cleanup);
            }
        }
    }

    static String export(Context context, Room room, Uri uri, Consumer<String> update) throws Exception {
        ContentResolver resolver = context.getContentResolver();
        File stage = File.createTempFile("blocklink-mod-", ".part", context.getCacheDir());
        try (ZipOutputStream zip = new ZipOutputStream(output(resolver, uri))) {
            zip.setLevel(0);
            int index = 0;
            for (Room.Mod mod : room.mods) {
                update.accept("正在导出 " + (++index) + "/" + room.mods.size() + "  " + mod.name);
                room.download(mod, stage);
                zip.putNextEntry(new ZipEntry("mods/" + mod.name));
                try (InputStream stream = new FileInputStream(stage)) {
                    copy(stream, zip);
                }
                zip.closeEntry();
            }
        } catch (Exception error) {
            try {
                DocumentsContract.deleteDocument(resolver, uri);
            } catch (Exception ignored) {
                // Some document providers lack delete support.
            }
            throw error;
        } finally {
            stage.delete();
        }
        return "已导出 " + room.mods.size() + " 个 Mod。请将压缩包里 mods 文件夹中的 JAR 导入当前游戏实例。";
    }

    static Uri modpack(Context context, Room room, Consumer<String> update) throws Exception {
        JSONObject dependencies = new JSONObject().put("minecraft", room.version);
        String loader = Room.key(room.loader);
        if (!"vanilla".equals(loader)) {
            if ("fabric".equals(loader) || "quilt".equals(loader)) {
                loader += "-loader";
            }
            if (room.loaderVersion.isEmpty()) {
                throw new IOException("房间缺少加载器版本，请让房主重新发布。");
            }
            dependencies.put(loader, room.loaderVersion);
        }
        String identifier = UUID.randomUUID().toString();
        JSONObject manifest = new JSONObject().put("formatVersion", 1).put("game", "minecraft")
            .put("versionId", identifier).put("name", room.name).put("files", new JSONArray())
            .put("dependencies", dependencies);
        File pack = new File(context.getCacheDir(), "BlockLink-" + identifier + ".mrpack");
        File stage = File.createTempFile("blocklink-pack-", ".part", context.getCacheDir());
        try (ZipOutputStream zip = new ZipOutputStream(new FileOutputStream(pack))) {
            zip.setLevel(0);
            zip.putNextEntry(new ZipEntry("modrinth.index.json"));
            zip.write(manifest.toString().getBytes(StandardCharsets.UTF_8));
            zip.closeEntry();
            int index = 0;
            for (Room.Mod mod : room.mods) {
                update.accept("正在准备整合包 " + (++index) + "/" + room.mods.size() + " · " + mod.name);
                room.download(mod, stage);
                zip.putNextEntry(new ZipEntry("overrides/mods/" + mod.name));
                try (InputStream stream = new FileInputStream(stage)) {
                    copy(stream, zip);
                }
                zip.closeEntry();
            }
        } catch (Exception error) {
            pack.delete();
            throw error;
        } finally {
            stage.delete();
        }
        return new Uri.Builder().scheme("content").authority(ModpackProvider.AUTHORITY).appendPath(pack.getName()).build();
    }

    static void saveModpack(Context context, Uri source, Uri target) throws Exception {
        ContentResolver resolver = context.getContentResolver();
        try (InputStream input = resolver.openInputStream(source); OutputStream output = output(resolver, target)) {
            if (input == null) throw new IOException("整合包已失效，请重新生成。");
            copy(input, output);
        }
    }

    private static OutputStream output(ContentResolver resolver, Uri target) throws Exception {
        OutputStream stream = resolver.openOutputStream(target, "wt");
        if (stream == null) {
            throw new IOException("无法打开文件用于写入。");
        }
        return stream;
    }

    private static void copy(InputStream input, OutputStream output) throws IOException {
        byte[] buffer = new byte[65536];
        int count;
        while ((count = input.read(buffer)) != -1) {
            output.write(buffer, 0, count);
        }
    }
}
