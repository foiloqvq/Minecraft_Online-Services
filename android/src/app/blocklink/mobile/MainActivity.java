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
    private static final String DOWNLOADS = "https://github.com/foiloqvq/Minecraft_Online-Services/releases/latest/download/";
    private static final String HOME_SHORTCUT = "open-blocklink";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final List<Button> controls = new ArrayList<>();
    private SharedPreferences preferences;
    private Room room;
    private Uri tree;
    private EditText invite;
    private TextView roomInfo;
    private TextView targetInfo;
    private TextView progress;
    private Button copyServer;
    private Button syncButton;
    private Button zipButton;
    private boolean busy;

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

        LinearLayout connection = card(page);
        label(connection, "加入房间", 18, TEXT, true);
        LinearLayout row = horizontal(connection);
        button(row, "扫描二维码", true, () -> startActivityForResult(new Intent(this, ScannerActivity.class), SCAN));
        button(row, "搜索局域网", false, this::discover);

        invite = new EditText(this);
        invite.setSingleLine(true);
        invite.setTextSize(15);
        invite.setTextColor(TEXT);
        invite.setHintTextColor(MUTED);
        invite.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        invite.setHint("粘贴电脑端的邀请链接");
        invite.setPadding(dp(12), dp(8), dp(12), dp(8));
        invite.setBackground(shape(BACKGROUND));
        invite.setText(preferences.getString("invite", ""));
        LinearLayout.LayoutParams inputParams = new LinearLayout.LayoutParams(-1, dp(46));
        inputParams.topMargin = dp(8);
        connection.addView(invite, inputParams);
        button(connection, "读取邀请", false, () -> load(invite.getText().toString()));
        roomInfo = label(connection, "等待房间邀请", 15, GREEN, false);
        copyServer = button(connection, "复制游戏地址", false, () -> copy(room.address));

        LinearLayout files = card(page);
        label(files, "同步到游戏目录", 18, TEXT, true);
        targetInfo = label(files, "选择启动器中当前实例的游戏目录或 mods 文件夹。", 14, MUTED, false);
        button(files, "选择文件夹", false, this::chooseDirectory);
        syncButton = button(files, "下载并同步缺少的 Mod", true, this::confirmSync);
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

        String saved = preferences.getString("tree", "");
        if (!saved.isEmpty()) {
            tree = Uri.parse(saved);
            targetInfo.setText(preferences.getString("tree_name", "已授权游戏目录"));
        }
        updateButtons();
        page.requestFocus();
    }

    private void openDownload(String asset) {
        Intent browser = new Intent(Intent.ACTION_VIEW, Uri.parse(DOWNLOADS + asset));
        try {
            startActivity(browser);
        } catch (ActivityNotFoundException error) {
            Toast.makeText(this, "请在浏览器打开方块联机的 GitHub 发布页。", Toast.LENGTH_LONG).show();
        }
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
        syncButton.setEnabled(!busy && room != null && tree != null && !room.mods.isEmpty());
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
                });
            }
        });
    }

    private void load(String url) {
        ((InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(invite.getWindowToken(), 0);
        room = null;
        roomInfo.setText("等待读取房间");
        progress.setText("");
        runTask(() -> new Room(url), result -> {
            room = result;
            invite.setText(room.invite.toString());
            preferences.edit().putString("invite", room.invite.toString()).apply();
            roomInfo.setText(room.name + "\nMinecraft " + room.version + " · " + room.loader + " " + room.loaderVersion +
                             "\n" + room.address + "\n" + room.mods.size() + " 个共享 Mod");
        });
    }

    private void discover() {
        progress.setText("正在搜索同一局域网内开放发现的房间…");
        runTask(MainActivity::scanNetwork, rooms -> {
            if (rooms.isEmpty()) {
                progress.setText("未找到房间。确认双方在同一 Wi-Fi，或扫描电脑上的二维码。");
                return;
            }
            progress.setText("找到 " + rooms.size() + " 个房间。");
            List<String> links = new ArrayList<>(rooms.keySet());
            CharSequence[] names = new CharSequence[links.size()];
            for (int index = 0; index < names.length; index++) {
                names[index] = rooms.get(links.get(index)) + " · " + Uri.parse(links.get(index)).getHost();
            }
            new AlertDialog.Builder(this).setTitle("局域网房间").setItems(names, (dialog, index) ->
                load(links.get(index))).setNegativeButton("取消", null).show();
        });
    }

    static Map<String, String> scanNetwork() throws Exception {
        int port = 37654;
        byte[] query = "BlockLink/1 discover".getBytes(StandardCharsets.US_ASCII);
        Map<String, String> rooms = new LinkedHashMap<>();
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
                    if (token.matches("[0-9a-f]{32}") && sharePort >= 1 && sharePort <= 65535) {
                        String hostname = reply.getAddress().getHostAddress();
                        rooms.put("http://" + hostname + ":" + sharePort + "/r/" + token + "/", data.getString("name"));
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

    private void confirmSync() {
        new AlertDialog.Builder(this).setTitle("同步 Mod")
            .setMessage("请确认房主可信，且所选文件夹就是启动器当前使用的游戏实例。")
            .setNegativeButton("取消", null)
            .setPositiveButton("开始同步", (dialog, index) -> {
                Room current = room;
                Storage storage = new Storage(this, tree);
                progress.setText("正在校验本地文件…");
                runTask(() -> storage.sync(this, current, this::report), progress::setText);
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
                targetInfo.setText("已授权 · " + name);
                preferences.edit().putString("tree", selected.toString()).putString("tree_name", targetInfo.getText().toString()).apply();
            });
        } else if (request == ZIP && data.getData() != null && room != null) {
            Uri target = data.getData();
            Room current = room;
            runTask(() -> Storage.export(this, current, target, this::report), progress::setText);
        }
    }

    @Override
    protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }
}
