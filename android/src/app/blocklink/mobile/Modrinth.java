package app.blocklink.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

final class Modrinth {
    private static final String API = "https://api.modrinth.com/v2/";

    static final class Asset {
        final String name;
        final URI url;
        final String hash;
        final long size;

        Asset(JSONObject file) throws Exception {
            name = file.getString("filename");
            url = new URI(file.getString("url"));
            hash = file.getJSONObject("hashes").getString("sha512");
            size = file.getLong("size");
            if (!Room.validName(name) || !"https".equals(url.getScheme()) || !"cdn.modrinth.com".equals(url.getRawAuthority()) ||
                !hash.matches("[a-f0-9]{128}") || size < 0 || size > Room.MAX_FILE) {
                throw new IOException("Modrinth 返回了无效的文件资料。");
            }
        }
    }

    private static HttpURLConnection connect(URI url) throws Exception {
        HttpURLConnection http = (HttpURLConnection) url.toURL().openConnection();
        http.setRequestProperty("User-Agent", "foiloqvq/BlockLink/1.4.0");
        http.setConnectTimeout(15000);
        http.setReadTimeout(35000);
        http.setInstanceFollowRedirects(false);
        if (http.getResponseCode() != 200) {
            int status = http.getResponseCode();
            http.disconnect();
            throw new IOException("Modrinth 请求失败（HTTP " + status + "）。");
        }
        return http;
    }

    private static String get(String path) throws Exception {
        HttpURLConnection http = connect(new URI(API + path));
        try (InputStream stream = http.getInputStream(); ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = stream.read(buffer)) != -1) {
                if (output.size() + count > 10 * 1024 * 1024) {
                    throw new IOException("Modrinth 返回结果过大。");
                }
                output.write(buffer, 0, count);
            }
            return new String(output.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            http.disconnect();
        }
    }

    static JSONArray search(String text, String game, String loader) throws Exception {
        JSONArray facets = new JSONArray();
        facets.put(new JSONArray().put("project_type:mod"));
        facets.put(new JSONArray().put("versions:" + game));
        facets.put(new JSONArray().put("categories:" + Room.key(loader)));
        return new JSONObject(get("search?limit=30&query=" + encode(text) + "&facets=" + encode(facets.toString())))
            .getJSONArray("hits");
    }

    static List<Asset> plan(String project, String game, String loader) throws Exception {
        Map<String, JSONObject> versions = new LinkedHashMap<>();
        resolve(project, null, game, Room.key(loader), versions, new HashSet<>());
        List<Asset> output = new ArrayList<>();
        Set<String> filenames = new HashSet<>();
        for (JSONObject version : versions.values()) {
            JSONArray files = version.getJSONArray("files");
            JSONObject chosen = null;
            for (int index = 0; index < files.length(); index++) {
                JSONObject file = files.getJSONObject(index);
                if (Room.validName(file.getString("filename")) && (chosen == null || file.optBoolean("primary"))) {
                    chosen = file;
                }
            }
            if (chosen == null) {
                throw new IOException("找不到可安装的 JAR：" + version.getString("name"));
            }
            Asset asset = new Asset(chosen);
            if (!filenames.add(Room.key(asset.name))) {
                throw new IOException("依赖中有重复的文件名。");
            }
            output.add(asset);
        }
        Collections.reverse(output);
        return output;
    }

    private static void resolve(String project, String versionId, String game, String loader,
                                Map<String, JSONObject> versions, Set<String> visited) throws Exception {
        String key = versionId == null ? project : versionId;
        if (key == null || !key.matches("[a-zA-Z0-9]{1,40}")) {
            throw new IOException("Modrinth 返回了无效的依赖标识。");
        }
        if (!visited.add(key)) {
            return;
        }
        if (visited.size() > 60) {
            throw new IOException("必需依赖数量过多。");
        }
        JSONObject version;
        if (versionId != null) {
            version = new JSONObject(get("version/" + versionId));
        } else {
            JSONArray matches = new JSONArray(get("project/" + project + "/version?game_versions=" +
                encode(new JSONArray().put(game).toString()) + "&loaders=" + encode(new JSONArray().put(loader).toString())));
            if (matches.length() == 0) {
                throw new IOException("找不到兼容的 Mod 或依赖：" + project);
            }
            version = matches.getJSONObject(0);
            for (int i = 0; i < matches.length(); i++) {
                if ("release".equals(matches.getJSONObject(i).getString("version_type"))) {
                    version = matches.getJSONObject(i);
                    break;
                }
            }
        }
        if (!contains(version.getJSONArray("game_versions"), game) || !contains(version.getJSONArray("loaders"), loader)) {
            throw new IOException("依赖与游戏版本或加载器不兼容：" + version.getString("name"));
        }
        String id = version.getString("project_id");
        JSONObject previous = versions.get(id);
        if (previous != null) {
            if (!previous.getString("id").equals(version.getString("id"))) {
                throw new IOException("同一个 Mod 被要求安装不同版本。");
            }
            return;
        }
        versions.put(id, version);
        JSONArray dependencies = version.getJSONArray("dependencies");
        for (int index = 0; index < dependencies.length(); index++) {
            JSONObject dependency = dependencies.getJSONObject(index);
            if ("required".equals(dependency.getString("dependency_type"))) {
                resolve(nullable(dependency, "project_id"), nullable(dependency, "version_id"), game, loader, versions, visited);
            }
        }
    }

    private static String nullable(JSONObject object, String key) {
        return object.isNull(key) ? null : object.optString(key, null);
    }

    private static boolean contains(JSONArray values, String target) throws Exception {
        for (int index = 0; index < values.length(); index++) {
            if (target.equals(values.getString(index))) {
                return true;
            }
        }
        return false;
    }

    private static String encode(String text) throws Exception {
        return URLEncoder.encode(text, "UTF-8");
    }

    static void download(Asset asset, File destination) throws Exception {
        HttpURLConnection http = connect(asset.url);
        try (InputStream stream = http.getInputStream(); FileOutputStream output = new FileOutputStream(destination)) {
            byte[] block = new byte[65536];
            int count;
            long bytes = 0;
            while ((count = stream.read(block)) != -1) {
                bytes += count;
                if (bytes > asset.size) {
                    throw new IOException("Mod 文件大小异常：" + asset.name);
                }
                output.write(block, 0, count);
            }
            if (bytes != asset.size) {
                throw new IOException("Mod 下载不完整：" + asset.name);
            }
        } finally {
            http.disconnect();
        }
        try (InputStream input = new FileInputStream(destination)) {
            if (!asset.hash.equals(Room.sha(input, "SHA-512"))) {
                throw new IOException("Mod 校验失败：" + asset.name);
            }
        }
    }
}
