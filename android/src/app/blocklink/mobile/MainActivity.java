package app.blocklink.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.Icon;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class MainActivity extends Activity {
    static final int BACKGROUND = Color.rgb(17, 30, 42);
    static final int PANEL = Color.rgb(28, 45, 59);
    static final int TEXT = Color.rgb(237, 245, 242);
    static final int MUTED = Color.rgb(170, 191, 200);
    static final int GREEN = Color.rgb(168, 236, 192);
    private static final int SCAN = 11;
    private static final int DIRECTORY = 12;
    private static final int ZIP = 13;
    private static final int SAVE_PACK = 14;
    private static final String DOWNLOADS = "https://github.com/foiloqvq/Minecraft_Online-Services/releases/latest/download/";
    private static final String HOME_SHORTCUT = "open-blocklink";
    private static final String[] LAUNCHER_PACKAGES = {
        "com.movtery.zalithlauncher.v2", "com.movtery.zalithlauncher", "com.tungsten.fcl"
    };
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final ExecutorService discoveryWorker = Executors.newSingleThreadExecutor();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable discoveryTick = this::discover;
    private final List<Button> controls = new ArrayList<>();
    private SharedPreferences preferences;
    private Room room;
    private Uri pendingPack;
    private Uri tree;
    private Uri instance;
    private Uri instanceId;
    private boolean versionReady;
    private boolean checkingVersion;
    private EditText invite;
    private TextView roomInfo;
    private TextView targetInfo;
    private TextView progress;
    private TextView modStatus;
    private TextView versionStatus;
    private Button nearbyButton;
    private Button instanceButton;
    private Button modDetails;
    private Button copyServer;
    private Button syncButton;
    private Button zipButton;
    private Button importButton;
    private boolean busy;
    private boolean foreground;
    private boolean discovering;
    private int modScanGeneration;
    private Storage.ModScan modScan;
    private Map<String, String> nearbyRooms = new LinkedHashMap<>();
    private List<Storage.GameInstance> instances = new ArrayList<>();

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        preferences = getSharedPreferences("blocklink", MODE_PRIVATE);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BACKGROUND);
        LinearLayout page = column();
        page.setPadding(dp(20), dp(20), dp(20), dp(24));
        page.setFocusableInTouchMode(true);
        scroll.addView(page);
        setContentView(scroll);

        label(page, "方块联机", 30, TEXT, true);
        label(page, "Minecraft Java · Android 同步助手", 14, MUTED, false);
        button(page, "Mod 管理", true, this::openModManager);

        LinearLayout connection = card(page);
        label(connection, "加入房间", 18, TEXT, true);
        LinearLayout row = horizontal(connection);
        button(row, "扫描二维码", true, () -> startActivityForResult(new Intent(this, ScannerActivity.class), SCAN));
        nearbyButton = button(row, "附近房间", false, this::showNearbyRooms);

        label(connection, "房间邀请链接", 13, MUTED, false);
        invite = new EditText(this);
        invite.setSingleLine(true);
        invite.setTextSize(15);
        invite.setTextColor(TEXT);
        invite.setHintTextColor(MUTED);
        invite.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        invite.setHint("例如 http://192.168.1.20:37655/r/…");
        invite.setPadding(dp(12), dp(8), dp(12), dp(8));
        invite.setBackground(shape(BACKGROUND));
        invite.setText(preferences.getString("invite", ""));
        LinearLayout.LayoutParams inputParams = new LinearLayout.LayoutParams(-1, dp(46));
        inputParams.topMargin = dp(8);
        connection.addView(invite, inputParams);
        button(connection, "读取邀请", false, () -> load(invite.getText().toString()));
        roomInfo = label(connection, "扫码、选择附近房间或粘贴房主邀请。", 14, MUTED, false);
        copyServer = button(connection, "复制游戏地址", false, () -> copy(room.address));
        button(connection, "打开 Java 启动器", true, () -> chooseLauncher(null));

        LinearLayout files = card(page);
        label(files, "同步到游戏目录", 18, TEXT, true);
        targetInfo = label(files, "选择启动器的 .minecraft 目录，或当前版本的 mods 文件夹。", 14, MUTED, false);
        versionStatus = label(files, "", 14, GREEN, false);
        LinearLayout locations = horizontal(files);
        button(locations, "选择文件夹", false, this::chooseDirectory);
        instanceButton = button(locations, "游戏版本", false, this::chooseInstance);
        modStatus = label(files, "选好版本即可扫描 Mod，例如 Fabric 1.21.1。", 14, GREEN, false);
        LinearLayout scan = horizontal(files);
        modDetails = button(scan, "检查 Mod 清单", true, this::showModDetails);
        button(scan, "重扫版本与 Mod", false, () -> {
            refreshInstanceAndMods();
        });
        syncButton = button(files, "下载并同步缺少的 Mod", true, this::confirmSync);
        importButton = button(files, "把房间整合包导入启动器", false, this::confirmImport);
        zipButton = button(files, "导出 Mod 压缩包", false, this::confirmZip);
        label(files, "如果系统无法打开启动器目录，可先导出压缩包，再用启动器支持的文件管理方式导入。", 13, MUTED, false);
        progress = label(page, "", 15, GREEN, false);

        LinearLayout downloads = card(page);
        label(downloads, "快速下载", 18, TEXT, true);
        LinearLayout downloadRow = horizontal(downloads);
        button(downloadRow, "下载 Windows 版", false, () -> openDownload("BlockLink.exe"));
        button(downloadRow, "下载 Android 版", false, () -> openDownload("BlockLink-Android.apk"));
        button(downloads, "添加到手机桌面", false, this::pinHomeShortcut);
        label(page, "开发者 · 大肥龙", 13, MUTED, false);

        updateButtons();
        page.requestFocus();
    }

    @Override
    protected void onResume() {
        super.onResume();
        String saved = preferences.getString("tree", "");
        String selected = preferences.getString("instance", "");
        tree = saved.isEmpty() ? null : Uri.parse(saved);
        instance = selected.isEmpty() ? null : Uri.parse(selected);
        String identifier = preferences.getString("instance_id", "");
        instanceId = identifier.isEmpty() ? null : Uri.parse(identifier);
        if (tree != null) {
            targetInfo.setText(preferences.getString("tree_name", "已授权游戏目录"));
        }
        foreground = true;
        discover();
        refreshInstanceAndMods();
    }

    @Override
    protected void onPause() {
        foreground = false;
        handler.removeCallbacks(discoveryTick);
        super.onPause();
    }

    private void openDownload(String asset) {
        Intent browser = new Intent(Intent.ACTION_VIEW, Uri.parse(DOWNLOADS + asset));
        try {
            startActivity(browser);
        } catch (ActivityNotFoundException error) {
            Toast.makeText(this, "请在浏览器打开方块联机的 GitHub 发布页。", Toast.LENGTH_LONG).show();
        }
    }

    private void openModManager() {
        Intent intent = new Intent(this, ModManagerActivity.class);
        if (room != null) {
            intent.putExtra("version", room.version).putExtra("loader", room.loader);
        }
        startActivity(intent);
    }

    private void chooseLauncher(Uri pack) {
        List<Intent> launchers = new ArrayList<>();
        List<String> labels = new ArrayList<>();
        for (String name : LAUNCHER_PACKAGES) {
            Intent launch;
            if (pack == null) {
                launch = getPackageManager().getLaunchIntentForPackage(name);
            } else {
                launch = new Intent(Intent.ACTION_VIEW).setPackage(name)
                    .setDataAndType(pack, "application/octet-stream")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                launch.setClipData(ClipData.newRawUri("BlockLink", pack));
                if (launch.resolveActivity(getPackageManager()) == null) launch = null;
            }
            if (launch != null) {
                launchers.add(launch);
                labels.add(name.endsWith(".fcl") ? "Fold Craft Launcher" :
                    (name.endsWith(".v2") ? "Zalith Launcher 2" : "Zalith Launcher"));
            }
        }
        if (launchers.isEmpty() && pack == null) {
            Toast.makeText(this, "请先安装支持的 Zalith Launcher 2 或 FCL。", Toast.LENGTH_LONG).show();
            return;
        }
        AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle(pack == null ? "打开 Java 启动器" : "导入到启动器")
            .setItems(labels.toArray(new CharSequence[0]), (picker, index) -> {
                try {
                    if (room != null) copy(room.address);
                    startActivity(launchers.get(index));
                } catch (ActivityNotFoundException error) {
                    Toast.makeText(this, "启动器暂时无法打开。", Toast.LENGTH_SHORT).show();
                }
            }).setNegativeButton("取消", null);
        if (pack != null) {
            if (launchers.isEmpty()) dialog.setMessage("可保存整合包，再从启动器内选择导入。");
            dialog.setNeutralButton("保存 .mrpack", (dismissed, index) -> {
                pendingPack = pack;
                Intent save = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE, "BlockLink.mrpack");
                startActivityForResult(save, SAVE_PACK);
            });
        }
        dialog.show();
    }

    private void confirmImport() {
        Room current = room;
        if (current == null) return;
        new AlertDialog.Builder(this).setTitle("导入房间整合包")
            .setMessage("将房间的游戏版本、加载器和 Mod 交给手机启动器。请确认房主可信。")
            .setNegativeButton("取消", null)
            .setPositiveButton("准备整合包", (dialog, index) -> {
                progress.setText("正在准备房间整合包…");
                runTask(() -> Storage.modpack(this, current, this::report), pack -> {
                    progress.setText("整合包已生成，请选择启动器导入。");
                    chooseLauncher(pack);
                });
            }).show();
    }

    private void pinHomeShortcut() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ShortcutManager shortcuts = getSystemService(ShortcutManager.class);
            if (shortcuts != null && shortcuts.isRequestPinShortcutSupported()) {
                for (ShortcutInfo shortcut : shortcuts.getPinnedShortcuts()) {
                    if (HOME_SHORTCUT.equals(shortcut.getId())) {
                        Toast.makeText(this, "手机桌面已有方块联机快捷方式。", Toast.LENGTH_SHORT).show();
                        return;
                    }
                }
                Intent launch = new Intent(this, MainActivity.class).setAction(Intent.ACTION_VIEW);
                ShortcutInfo shortcut = new ShortcutInfo.Builder(this, HOME_SHORTCUT)
                    .setShortLabel("方块联机")
                    .setIcon(Icon.createWithResource(this, getApplicationInfo().icon))
                    .setIntent(launch)
                    .build();
                if (shortcuts.requestPinShortcut(shortcut, null)) {
                    return;
                }
            }
        }
        Toast.makeText(this, "可在应用列表长按「方块联机」，查看是否能添加到桌面。", Toast.LENGTH_LONG).show();
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private LinearLayout horizontal(LinearLayout parent) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        parent.addView(row, new LinearLayout.LayoutParams(-1, -2));
        return row;
    }

    private LinearLayout card(LinearLayout page) {
        LinearLayout card = column();
        card.setPadding(dp(14), dp(12), dp(14), dp(14));
        card.setBackground(shape(PANEL));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(14);
        page.addView(card, params);
        return card;
    }

    private GradientDrawable shape(int color) {
        GradientDrawable background = new GradientDrawable();
        background.setColor(color);
        background.setCornerRadius(dp(10));
        return background;
    }

    private TextView label(LinearLayout host, String text, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setPadding(0, dp(2), 0, dp(3));
        if (bold) {
            view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        }
        host.addView(view, new LinearLayout.LayoutParams(-1, -2));
        return view;
    }

    private Button button(LinearLayout parent, String text, boolean primary, Runnable action) {
        Button view = new Button(this);
        view.setText(text);
        view.setTextSize(14);
        view.setAllCaps(false);
        int[][] states = {{-android.R.attr.state_enabled}, {}};
        view.setTextColor(new ColorStateList(states, new int[]{MUTED, primary ? BACKGROUND : TEXT}));
        view.setBackgroundTintList(new ColorStateList(states,
            new int[]{Color.rgb(38, 55, 69), primary ? GREEN : Color.rgb(51, 73, 89)}));
        view.setMinHeight(dp(44));
        view.setOnClickListener(ignored -> action.run());
        boolean horizontal = parent.getOrientation() == LinearLayout.HORIZONTAL;
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(horizontal ? 0 : -1, -2, horizontal ? 1 : 0);
        if (horizontal && parent.getChildCount() > 0) {
            params.leftMargin = dp(8);
        }
        parent.addView(view, params);
        controls.add(view);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void updateButtons() {
        for (Button view : controls) {
            view.setEnabled(!busy);
        }
        copyServer.setEnabled(!busy && room != null);
        zipButton.setEnabled(!busy && room != null && !room.mods.isEmpty());
        importButton.setEnabled(!busy && room != null);
        instanceButton.setEnabled(!busy && !instances.isEmpty());
        modDetails.setEnabled(!busy && modScan != null);
        syncButton.setEnabled(!busy && room != null && versionReady && modScan != null &&
                              !modScan.missing.isEmpty() && modScan.conflicts.isEmpty());
    }

    private interface Task<T> {
        T execute() throws Exception;
    }

    private <T> void runTask(Task<T> task, Consumer<T> done) {
        if (busy) {
            return;
        }
        busy = true;
        updateButtons();
        worker.execute(() -> {
            try {
                T result = task.execute();
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    busy = false;
                    done.accept(result);
                    updateButtons();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    busy = false;
                    updateButtons();
                    String message = error.getLocalizedMessage();
                    progress.setText(message == null ? "操作未完成，请重新确认连接和文件夹。" : message);
                    new AlertDialog.Builder(this).setTitle("操作未完成").setMessage(progress.getText())
                        .setPositiveButton("好", null).show();
                    refreshModScan();
                });
            }
        });
    }

    private void load(String url) {
        ((InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(invite.getWindowToken(), 0);
        room = null;
        modScan = null;
        modScanGeneration++;
        modStatus.setText("正在读取房间的 Mod 清单…");
        roomInfo.setText("正在读取房间邀请…");
        progress.setText("");
        runTask(() -> new Room(url), result -> {
            room = result;
            invite.setText(room.invite.toString());
            preferences.edit().putString("invite", room.invite.toString()).apply();
            roomInfo.setText(room.name + "\nMinecraft " + room.version + " · " + room.loader + " " + room.loaderVersion +
                             "\n" + room.address + "\n" + room.mods.size() + " 个共享 Mod");
            roomInfo.setTextColor(GREEN);
            refreshInstanceAndMods();
        });
    }

    private void discover() {
        handler.removeCallbacks(discoveryTick);
        if (!foreground || discovering) {
            return;
        }
        discovering = true;
        if (nearbyRooms.isEmpty()) {
            nearbyButton.setText("扫描附近房间…");
        }
        discoveryWorker.execute(() -> {
            Map<String, String> found;
            try {
                found = scanNetwork();
            } catch (Exception error) {
                found = new LinkedHashMap<>();
            }
            Map<String, String> result = found;
            runOnUiThread(() -> {
                discovering = false;
                if (foreground && !isDestroyed()) {
                    nearbyRooms = result;
                    nearbyButton.setText("附近房间 · " + result.size());
                    handler.postDelayed(discoveryTick, 5500);
                }
            });
        });
    }

    private void showNearbyRooms() {
        if (nearbyRooms.isEmpty()) {
            discover();
            Toast.makeText(this, "正在自动搜索。请确认房主开启局域网发现。", Toast.LENGTH_SHORT).show();
            return;
        }
        List<String> links = new ArrayList<>(nearbyRooms.keySet());
        CharSequence[] names = new CharSequence[links.size()];
        for (int index = 0; index < names.length; index++) {
            String link = links.get(index);
            Uri uri = Uri.parse(link);
            names[index] = nearbyRooms.get(link) + " · " + uri.getHost() + ":" + uri.getPort();
        }
        new AlertDialog.Builder(this).setTitle("附近的房间").setItems(names, (dialog, index) ->
            load(links.get(index))).setNegativeButton("取消", null).show();
    }

    static Map<String, String> scanNetwork() throws Exception {
        int port = 37654;
        byte[] query = "BlockLink/1 discover".getBytes(StandardCharsets.US_ASCII);
        Map<String, String> rooms = new LinkedHashMap<>();
        Set<String> seen = new LinkedHashSet<>();
        Set<InetAddress> destinations = new LinkedHashSet<>();
        destinations.add(InetAddress.getByName("255.255.255.255"));
        Enumeration<NetworkInterface> interfaces = NetworkInterface.getNetworkInterfaces();
        while (interfaces != null && interfaces.hasMoreElements()) {
            for (InterfaceAddress address : interfaces.nextElement().getInterfaceAddresses()) {
                if (address.getBroadcast() != null) {
                    destinations.add(address.getBroadcast());
                }
            }
        }
        try (DatagramSocket socket = new DatagramSocket()) {
            socket.setBroadcast(true);
            socket.setSoTimeout(230);
            for (InetAddress address : destinations) {
                try {
                    socket.send(new DatagramPacket(query, query.length, address, port));
                } catch (Exception ignored) {
                    // An interface can disappear during the scan.
                }
            }
            long deadline = android.os.SystemClock.elapsedRealtime() + 1900;
            byte[] bytes = new byte[2048];
            while (android.os.SystemClock.elapsedRealtime() < deadline) {
                DatagramPacket reply = new DatagramPacket(bytes, bytes.length);
                try {
                    socket.receive(reply);
                    JSONObject data = new JSONObject(new String(bytes, 0, reply.getLength(), StandardCharsets.UTF_8));
                    if (!"BlockLink/1".equals(data.getString("service"))) {
                        continue;
                    }
                    String token = data.getString("token");
                    int sharePort = data.getInt("port");
                    String name = data.getString("name");
                    if (token.matches("[0-9a-f]{32}") && sharePort >= 1 && sharePort <= 65535 && seen.add(token)) {
                        String hostname = reply.getAddress().getHostAddress();
                        rooms.put("http://" + hostname + ":" + sharePort + "/r/" + token + "/",
                                  name.substring(0, Math.min(100, name.length())));
                    }
                } catch (SocketTimeoutException ignored) {
                    // Keep receiving until the scan deadline.
                } catch (org.json.JSONException ignored) {
                    // Ignore replies from unrelated UDP services.
                }
            }
        }
        return rooms;
    }

    private void chooseDirectory() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION |
                        Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
        startActivityForResult(intent, DIRECTORY);
    }

    private void refreshInstanceAndMods() {
        Uri current = tree;
        if (current == null) {
            versionReady = false;
            versionStatus.setText(room == null ? "" : "授权 .minecraft 目录后，自动查找房间版本。");
            refreshModScan();
            return;
        }
        versionReady = false;
        checkingVersion = true;
        if (room != null) {
            versionStatus.setText("正在识别房间对应的本地版本…");
        }
        updateButtons();
        worker.execute(() -> {
            try {
                List<Storage.GameInstance> result = new Storage(this, current).gameInstances();
                runOnUiThread(() -> {
                    if (!isDestroyed() && current.equals(tree)) {
                        instances = result;
                        instanceButton.setText("游戏版本 · " + result.size());
                        checkingVersion = false;
                        matchRoomVersion();
                    }
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && current.equals(tree)) {
                        instances = new ArrayList<>();
                        instanceButton.setText("游戏版本");
                        checkingVersion = false;
                        versionStatus.setText("无法读取版本资料，请重新授权游戏目录。");
                        updateButtons();
                    }
                });
            }
        });
    }

    private void matchRoomVersion() {
        List<Storage.GameInstance> matches = new ArrayList<>();
        if (room == null) {
            versionStatus.setText("");
            if (instance == null && instances.size() == 1) {
                selectInstance(instances.get(0));
            } else {
                refreshModScan();
            }
            return;
        }
        for (Storage.GameInstance candidate : instances) {
            if (candidate.version.matches(room)) {
                if (candidate.id.equals(instanceId)) {
                    selectInstance(candidate);
                    return;
                }
                matches.add(candidate);
            }
        }
        if (matches.size() == 1) {
            selectInstance(matches.get(0));
            return;
        }
        if (matches.size() > 1) {
            versionStatus.setText("找到 " + matches.size() + " 个匹配实例，请从「游戏版本」选择。");
        } else if (instances.isEmpty()) {
            versionStatus.setText("当前目录无法识别版本。授权 .minecraft 目录，或导入房间整合包。");
            // An explicitly authorized mods folder remains usable.
            versionReady = instance == null;
        } else {
            versionStatus.setText("未找到匹配版本。可导入房间整合包，或手动核对「游戏版本」。");
        }
        refreshModScan();
    }

    private void chooseInstance() {
        List<Storage.GameInstance> choices = instances;
        CharSequence[] names = new CharSequence[choices.size()];
        for (int index = 0; index < choices.size(); index++) {
            names[index] = choices.get(index).label;
        }
        new AlertDialog.Builder(this).setTitle("已安装的游戏版本")
            .setItems(names, (dialog, index) -> selectInstance(choices.get(index)))
            .setNegativeButton("取消", null).show();
    }

    private void selectInstance(Storage.GameInstance chosen) {
        instance = chosen.uri;
        instanceId = chosen.id;
        targetInfo.setText("当前实例 · " + chosen.label.substring(0, chosen.label.lastIndexOf(" · ")));
        preferences.edit().putString("instance", instance.toString()).putString("instance_id", instanceId.toString())
            .putString("tree_name", targetInfo.getText().toString()).apply();
        versionReady = room != null && (chosen.version.matches(room) || !chosen.version.known());
        if (room != null) {
            versionStatus.setText(!chosen.version.known() ? "此实例的版本无法核实，请按启动器中的版本确认。" :
                (versionReady ? "版本已匹配 · Minecraft " + room.version + " / " + room.loader + " " + room.loaderVersion :
                    "所选实例与房间版本不同，请切换实例或导入整合包。"));
        }
        refreshModScan();
    }

    private void refreshModScan() {
        if (busy || checkingVersion) {
            return;
        }
        int generation = ++modScanGeneration;
        modScan = null;
        updateButtons();
        if (tree == null) {
            modStatus.setText("选好版本即可扫描 Mod，例如 Fabric 1.21.1。");
            return;
        }
        modStatus.setText("正在扫描本地 Mod…");
        Room current = room;
        Storage storage = new Storage(this, tree, instance);
        worker.execute(() -> {
            try {
                Storage.ModScan result = storage.scan(current);
                runOnUiThread(() -> {
                    if (!isDestroyed() && generation == modScanGeneration) {
                        modScan = result;
                        modStatus.setText(current == null ? "当前版本已安装 " + result.extras.size() + " 个 Mod。" :
                            "已匹配 " + (current.mods.size() - result.missing.size() - result.conflicts.size()) +
                            " · 缺少 " + result.missing.size() + " · 冲突 " + result.conflicts.size() +
                            " · 额外 " + result.extras.size());
                        updateButtons();
                    }
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && generation == modScanGeneration) {
                        modStatus.setText("无法扫描 Mod，请重新选择游戏目录。");
                    }
                });
            }
        });
    }

    private void showModDetails() {
        if (modScan == null) {
            return;
        }
        List<String> lines = new ArrayList<>();
        for (Room.Mod mod : modScan.missing) {
            lines.add("缺少 · " + mod.name);
        }
        for (String name : modScan.conflicts) {
            lines.add("同名冲突 · " + name);
        }
        if (room != null) {
            Set<String> unmatched = new LinkedHashSet<>(modScan.conflicts);
            for (Room.Mod mod : modScan.missing) {
                unmatched.add(mod.name);
            }
            for (Room.Mod mod : room.mods) {
                if (!unmatched.contains(mod.name)) {
                    lines.add("已匹配 · " + mod.name);
                }
            }
        }
        for (String name : modScan.extras) {
            lines.add((room == null ? "已安装 · " : "额外 · ") + name);
        }
        AlertDialog.Builder details = new AlertDialog.Builder(this).setTitle("Mod 扫描详情");
        if (lines.isEmpty()) {
            details.setMessage(room == null ? "当前目录没有安装 Mod。" : "当前目录中的 Mod 与房间清单一致。");
        } else {
            details.setItems(lines.toArray(new CharSequence[0]), null);
        }
        details.setPositiveButton("关闭", null).show();
    }

    private void confirmSync() {
        if (!versionReady || checkingVersion || room == null) return;
        new AlertDialog.Builder(this).setTitle("同步 Mod")
            .setMessage("请确认房主可信，且所选文件夹就是启动器当前使用的游戏实例。")
            .setNegativeButton("取消", null)
            .setPositiveButton("开始同步", (dialog, index) -> {
                Room current = room;
                Storage storage = new Storage(this, tree, instance);
                progress.setText("正在校验本地文件…");
                runTask(() -> storage.sync(this, current, this::report), status -> {
                    progress.setText(status);
                    refreshInstanceAndMods();
                });
            }).show();
    }

    private void confirmZip() {
        new AlertDialog.Builder(this).setTitle("导出 Mod")
            .setMessage("确认房主可信后，选择保存压缩包的位置。")
            .setNegativeButton("取消", null)
            .setPositiveButton("选择位置", (dialog, index) -> {
                Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("application/zip");
                intent.putExtra(Intent.EXTRA_TITLE, "BlockLink-mods.zip");
                startActivityForResult(intent, ZIP);
            }).show();
    }

    private void report(String text) {
        runOnUiThread(() -> progress.setText(text));
    }

    private void copy(String value) {
        ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
        clipboard.setPrimaryClip(ClipData.newPlainText("Minecraft", value));
        Toast.makeText(this, "游戏地址已复制", Toast.LENGTH_SHORT).show();
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == SAVE_PACK) {
            Uri source = pendingPack;
            pendingPack = null;
            if (result == RESULT_OK && source != null && data != null && data.getData() != null) {
                runTask(() -> {
                    Storage.saveModpack(this, source, data.getData());
                    return "整合包已保存。可以从启动器的导入页面选取。";
                }, progress::setText);
            }
            return;
        }
        if (result != RESULT_OK || data == null) {
            return;
        }
        if (request == SCAN) {
            String value = data.getStringExtra("invite");
            if (value != null) {
                invite.setText(value);
                load(value);
            }
        } else if (request == DIRECTORY && data.getData() != null) {
            Uri selected = data.getData();
            int flags = data.getFlags() & (Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            runTask(() -> {
                if ((flags & Intent.FLAG_GRANT_WRITE_URI_PERMISSION) == 0) {
                    throw new java.io.IOException("所选文件夹没有写入权限。");
                }
                String name = new Storage(this, selected).root().name;
                getContentResolver().takePersistableUriPermission(selected, flags);
                return name;
            }, name -> {
                tree = selected;
                instance = null;
                instanceId = null;
                instances = new ArrayList<>();
                instanceButton.setText("游戏版本");
                targetInfo.setText("已授权 · " + name);
                preferences.edit().putString("tree", selected.toString()).remove("instance").remove("instance_id")
                    .putString("tree_name", targetInfo.getText().toString()).apply();
                refreshInstanceAndMods();
            });
        } else if (request == ZIP && data.getData() != null && room != null) {
            Uri target = data.getData();
            Room current = room;
            runTask(() -> Storage.export(this, current, target, this::report), progress::setText);
        }
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(discoveryTick);
        discoveryWorker.shutdown();
        worker.shutdown();
        super.onDestroy();
    }
}
