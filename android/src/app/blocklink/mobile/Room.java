package app.blocklink.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.ByteArrayOutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

final class Room {
    static final long MAX_FILE = 4L * 1024 * 1024 * 1024;
    static final Pattern RESERVED = Pattern.compile("(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\\.|$)");
    final URI invite;
    final String name;
    final String version;
    final String loader;
    final String loaderVersion;
    final String address;
    final List<Mod> mods = new ArrayList<>();

    static final class Mod {
        final String name;
        final long size;
        final String sha;

        Mod(JSONObject object) throws Exception {
            name = object.getString("name");
            size = object.getLong("size");
            sha = object.getString("sha256");
            if (!validName(name) || size < 0 || size > MAX_FILE || !sha.matches("[0-9a-f]{64}")) {
                throw new IOException("房间清单中有无效 Mod。");
            }
        }
    }

    static URI invite(String value) throws Exception {
        URI uri = new URI(value.trim());
        if (!"http".equals(uri.getScheme()) || uri.getHost() == null || uri.getUserInfo() != null ||
            uri.getPort() < 1 || uri.getPort() > 65535 || uri.getRawQuery() != null || uri.getRawFragment() != null ||
            !uri.getRawPath().matches("/r/[0-9a-f]{32}/?")) {
            throw new IOException("请输入方块联机生成的完整邀请链接。");
        }
        return uri.getRawPath().endsWith("/") ? uri : new URI(uri.toString() + "/");
    }

    Room(String url) throws Exception {
        invite = invite(url);
        JSONObject data = readJson(invite.resolve("manifest"));
        int port = data.getInt("gamePort");
        if (data.getInt("protocol") != 1 || port < 1 || port > 65535) {
            throw new IOException("无法识别房间资料。");
        }
        String host = invite.getHost();
        address = host + ":" + port;
        name = field(data, "name");
        version = field(data, "version");
        loader = field(data, "loader");
        loaderVersion = field(data, "loaderVersion");
        JSONArray list = data.getJSONArray("mods");
        if (list.length() > 5000) {
            throw new IOException("房间的 Mod 数量超过上限。");
        }
        Set<String> names = new HashSet<>();
        for (int index = 0; index < list.length(); index++) {
            Mod mod = new Mod(list.getJSONObject(index));
            if (!names.add(key(mod.name))) {
                throw new IOException("房间清单里有重复的 Mod 文件名。");
            }
            mods.add(mod);
        }
    }

    private static String field(JSONObject data, String key) throws Exception {
        String text = data.getString(key);
        if (text.length() > 120) {
            throw new IOException("房间资料超出长度限制。");
        }
        return text;
    }

    static String key(String value) {
        return value.toLowerCase(Locale.ROOT);
    }

    static boolean validName(String name) {
        if (name.length() < 5 || name.length() > 180 || !key(name).endsWith(".jar") ||
            name.startsWith(" ") || name.startsWith(".") || RESERVED.matcher(name).find()) {
            return false;
        }
        for (int i = 0; i < name.length(); i++) {
            char c = name.charAt(i);
            if (c < 32 || "<>:\"/\\|?*".indexOf(c) >= 0) {
                return false;
            }
        }
        return true;
    }

    private static HttpURLConnection connect(URI uri) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) uri.toURL().openConnection(Proxy.NO_PROXY);
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(12000);
        connection.setReadTimeout(35000);
        connection.setRequestProperty("User-Agent", "BlockLink/1.0 Android");
        try {
            int status = connection.getResponseCode();
            if (status != 200) {
                throw new IOException(status == 409 ? "房主更新了 Mod，请让房主重新发布邀请。" : "邀请不可用（HTTP " + status + "）。");
            }
            return connection;
        } catch (Exception error) {
            connection.disconnect();
            throw error;
        }
    }

    private static JSONObject readJson(URI uri) throws Exception {
        HttpURLConnection connection = connect(uri);
        try (InputStream stream = connection.getInputStream(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = stream.read(buffer)) != -1) {
                if (bytes.size() + count > 4 * 1024 * 1024) {
                    throw new IOException("房间清单过大。");
                }
                bytes.write(buffer, 0, count);
            }
            return new JSONObject(new String(bytes.toByteArray(), StandardCharsets.UTF_8));
        } finally {
            connection.disconnect();
        }
    }

    void download(Mod mod, File target) throws Exception {
        String encoded = URLEncoder.encode(mod.name, "UTF-8").replace("+", "%20");
        HttpURLConnection connection = connect(invite.resolve("mod/" + encoded));
        try (InputStream stream = connection.getInputStream(); FileOutputStream output = new FileOutputStream(target)) {
            MessageDigest checksum = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[65536];
            long total = 0;
            int count;
            while ((count = stream.read(buffer)) != -1) {
                total += count;
                if (total > mod.size) {
                    throw new IOException("文件大小异常：" + mod.name);
                }
                checksum.update(buffer, 0, count);
                output.write(buffer, 0, count);
            }
            if (total != mod.size || !mod.sha.equals(hex(checksum.digest()))) {
                throw new IOException("文件校验失败：" + mod.name);
            }
        } finally {
            connection.disconnect();
        }
    }

    static String sha(InputStream stream) throws Exception {
        return sha(stream, "SHA-256");
    }

    static String sha(InputStream stream, String algorithm) throws Exception {
        MessageDigest checksum = MessageDigest.getInstance(algorithm);
        byte[] buffer = new byte[65536];
        int count;
        while ((count = stream.read(buffer)) != -1) {
            checksum.update(buffer, 0, count);
        }
        return hex(checksum.digest());
    }

    private static String hex(byte[] value) {
        StringBuilder text = new StringBuilder(value.length * 2);
        char[] digits = "0123456789abcdef".toCharArray();
        for (byte part : value) {
            text.append(digits[(part & 0xff) >>> 4]).append(digits[part & 0x0f]);
        }
        return text.toString();
    }
}
