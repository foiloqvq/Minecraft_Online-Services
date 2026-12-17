package app.blocklink.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class ModManagerActivity extends Activity {
    private static final int DIRECTORY = 15;
    private static final String[] LOADERS = {"Fabric", "Forge", "NeoForge", "Quilt"};
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final List<Button> buttons = new ArrayList<>();
    private SharedPreferences preferences;
    private Uri tree;
    private Uri instance;
    private TextView localStatus;
    private TextView searchStatus;
    private TextView target;
    private EditText game;
    private EditText query;
    private Spinner loader;
    private Button viewInstalled;
    private Button chooseVersion;
    private boolean busy;
    private List<String> installed = new ArrayList<>();
    private List<Storage.GameInstance> instances = new ArrayList<>();

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(MainActivity.BACKGROUND);
        getWindow().setNavigationBarColor(MainActivity.BACKGROUND);
        preferences = getSharedPreferences("blocklink", MODE_PRIVATE);
        String saved = preferences.getString("tree", "");
        String chosen = preferences.getString("instance", "");
        tree = saved.isEmpty() ? null : Uri.parse(saved);
        instance = chosen.isEmpty() ? null : Uri.parse(chosen);

        ScrollView scroller = new ScrollView(this);
        scroller.setBackgroundColor(MainActivity.BACKGROUND);
        LinearLayout page = column();
        page.setPadding(dp(18), dp(14), dp(18), dp(24));
        page.setFocusableInTouchMode(true);
        scroller.addView(page);
        setContentView(scroller);

        label(page, "Mod 管理", 28, MainActivity.TEXT);
        LinearLayout local = card(page);
        label(local, "已安装的 Mod", 19, MainActivity.TEXT);
        target = label(local, preferences.getString("tree_name", "先授权当前游戏实例的目录"), 14, MainActivity.MUTED);
        button(local, "选择游戏目录", this::chooseDirectory);
        chooseVersion = button(local, "选择游戏版本", this::chooseInstance);
        localStatus = label(local, "", 15, MainActivity.GREEN);
        viewInstalled = button(local, "查看与删除 Mod", this::showInstalled);
        button(local, "重新检查 Mod", this::refresh);

        LinearLayout online = card(page);
        label(online, "搜索 Modrinth", 19, MainActivity.TEXT);
        label(online, "Minecraft 版本", 13, MainActivity.MUTED);
        game = entry(online, "例如 1.21.1");
        game.setText(getIntent().getStringExtra("version"));
        label(online, "加载器", 13, MainActivity.MUTED);
        loader = new Spinner(this, Spinner.MODE_DROPDOWN);
        loader.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, LOADERS));
        online.addView(loader, new LinearLayout.LayoutParams(-1, dp(46)));
        String roomLoader = getIntent().getStringExtra("loader");
        for (int index = 0; index < LOADERS.length; index++) {
            if (LOADERS[index].equalsIgnoreCase(roomLoader)) {
                loader.setSelection(index);
            }
        }
        query = entry(online, "例如 Sodium 或 JEI");
        button(online, "搜索兼容的 Mod", this::search);
        searchStatus = label(online, "", 14, MainActivity.GREEN);
        applyFilters(target.getText().toString());
        page.requestFocus();
        refresh();
    }

    private LinearLayout column() {
        LinearLayout result = new LinearLayout(this);
        result.setOrientation(LinearLayout.VERTICAL);
        return result;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout view = column();
        view.setPadding(dp(12), dp(10), dp(12), dp(10));
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(MainActivity.PANEL);
        shape.setCornerRadius(dp(10));
        view.setBackground(shape);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(12);
        parent.addView(view, params);
        return view;
    }

    private TextView label(LinearLayout parent, String text, int size, int color) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setPadding(0, dp(3), 0, dp(3));
        parent.addView(view, new LinearLayout.LayoutParams(-1, -2));
        return view;
    }

    private EditText entry(LinearLayout parent, String hint) {
        EditText view = new EditText(this);
        view.setSingleLine(true);
        view.setTextSize(15);
        view.setHint(hint);
        parent.addView(view, new LinearLayout.LayoutParams(-1, dp(46)));
        return view;
    }

    private Button button(LinearLayout parent, String text, Runnable click) {
        Button view = new Button(this);
        view.setText(text);
        view.setAllCaps(false);
        view.setOnClickListener(ignored -> click.run());
        parent.addView(view, new LinearLayout.LayoutParams(-1, -2));
        buttons.add(view);
        return view;
    }

    private void update() {
        for (Button button : buttons) button.setEnabled(!busy);
        viewInstalled.setEnabled(!busy && !installed.isEmpty());
        chooseVersion.setEnabled(!busy && !instances.isEmpty());
    }

    private interface Action<T> {
        T run() throws Exception;
    }

    private <T> void task(Action<T> work, Consumer<T> done, TextView status) {
        if (busy) return;
        busy = true;
        update();
        worker.execute(() -> {
            try {
                T result = work.run();
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    busy = false;
                    done.accept(result);
                    update();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    busy = false;
                    status.setText(error.getMessage() == null ? "操作未完成，请重试。" : error.getMessage());
                    update();
                });
            }
        });
    }

    private void refresh() {
        if (tree == null) {
            localStatus.setText("选择游戏目录后检查 Mod。");
            update();
            return;
        }
        localStatus.setText("正在检查本地 Mod…");
        Storage storage = new Storage(this, tree, instance);
        Storage root = new Storage(this, tree);
        installed = new ArrayList<>();
        task(() -> root.gameInstances(), result -> {
            instances = result;
            chooseVersion.setText("选择游戏版本 · " + instances.size());
            task(storage::installedMods, mods -> {
                installed = mods;
                localStatus.setText("检测到 " + installed.size() + " 个启用的 Mod。");
            }, localStatus);
        }, localStatus);
    }

    private void chooseDirectory() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        picker.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION |
            Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(picker, DIRECTORY);
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != DIRECTORY || result != RESULT_OK || data == null || data.getData() == null) return;
        Uri selected = data.getData();
        int permissions = data.getFlags() & (Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        task(() -> {
            getContentResolver().takePersistableUriPermission(selected, permissions);
            return new Storage(this, selected).root().name;
        }, name -> {
            tree = selected;
            instance = null;
            target.setText("已授权 · " + name);
            preferences.edit().putString("tree", tree.toString()).remove("instance").remove("instance_id")
                .putString("tree_name", target.getText().toString()).apply();
            applyFilters(name);
            refresh();
        }, localStatus);
    }

    private void chooseInstance() {
        CharSequence[] labels = new CharSequence[instances.size()];
        for (int i = 0; i < labels.length; i++) labels[i] = instances.get(i).label;
        new AlertDialog.Builder(this).setTitle("选择游戏版本").setItems(labels, (dialog, index) -> {
            Storage.GameInstance chosen = instances.get(index);
            instance = chosen.uri;
            target.setText("当前实例 · " + chosen.label);
            preferences.edit().putString("instance", instance.toString()).putString("instance_id", chosen.id.toString())
                .putString("tree_name", target.getText().toString()).apply();
            applyFilters(chosen.label);
            if (chosen.version.known()) {
                game.setText(chosen.version.minecraft);
                for (int i = 0; i < LOADERS.length; i++) {
                    if (LOADERS[i].equals(chosen.version.loader)) loader.setSelection(i);
                }
            }
            refresh();
        }).setNegativeButton("取消", null).show();
    }

    private void applyFilters(String name) {
        Matcher version = Pattern.compile("\\b(?:1|26)\\.\\d+(?:\\.\\d+)?\\b").matcher(name);
        if (version.find()) game.setText(version.group());
        for (String candidate : new String[]{"NeoForge", "Fabric", "Forge", "Quilt"}) {
            if (Room.key(name).contains(Room.key(candidate))) {
                for (int i = 0; i < LOADERS.length; i++) {
                    if (candidate.equals(LOADERS[i])) loader.setSelection(i);
                }
                break;
            }
        }
    }

    private void showInstalled() {
        new AlertDialog.Builder(this).setTitle("已安装的 Mod")
            .setItems(installed.toArray(new CharSequence[0]), (dialog, index) -> {
                String name = installed.get(index);
                new AlertDialog.Builder(this).setTitle("删除 Mod").setMessage("从当前游戏实例删除 " + name + "？")
                    .setNegativeButton("取消", null)
                    .setPositiveButton("删除", (confirmation, action) -> task(() -> {
                        new Storage(this, tree, instance).deleteMod(name);
                        return name;
                    }, ignored -> refresh(), localStatus)).show();
            }).setNegativeButton("关闭", null).show();
    }

    private void search() {
        String version = game.getText().toString().trim();
        String selectedLoader = loader.getSelectedItem().toString();
        String words = query.getText().toString().trim();
        if (version.isEmpty()) {
            game.setError("请填写 Minecraft 游戏版本");
            return;
        }
        searchStatus.setText("正在搜索 Modrinth…");
        task(() -> Modrinth.search(words, version, selectedLoader), hits -> {
            if (hits.length() == 0) {
                searchStatus.setText("没有找到兼容的 Mod。");
                return;
            }
            searchStatus.setText("找到 " + hits.length() + " 个结果。");
            CharSequence[] names = new CharSequence[hits.length()];
            for (int i = 0; i < names.length; i++) {
                JSONObject hit = hits.optJSONObject(i);
                names[i] = hit.optString("title") + " · " + hit.optString("author");
            }
            new AlertDialog.Builder(this).setTitle("兼容的 Mod").setItems(names, (d, index) ->
                confirmInstall(hits, index, version, selectedLoader)).setNegativeButton("关闭", null).show();
        }, searchStatus);
    }

    private void confirmInstall(JSONArray hits, int index, String version, String selectedLoader) {
        if (tree == null) {
            searchStatus.setText("安装前请先为当前游戏实例授权目录。");
            return;
        }
        JSONObject hit = hits.optJSONObject(index);
        new AlertDialog.Builder(this).setTitle("安装 " + hit.optString("title"))
            .setMessage(target.getText() + "\nMinecraft " + version + " / " + selectedLoader + "\n会同时安装必需依赖。")
            .setNegativeButton("取消", null)
            .setPositiveButton("安装", (dialog, item) -> {
                searchStatus.setText("正在查找文件和必需依赖…");
                Storage storage = new Storage(this, tree, instance);
                task(() -> {
                    List<Modrinth.Asset> assets = Modrinth.plan(hit.optString("project_id"), version, selectedLoader);
                    storage.installCatalog(this, assets, text -> runOnUiThread(() -> searchStatus.setText(text)));
                    return assets.size();
                }, ignored -> {
                    searchStatus.setText("安装完成。");
                    refresh();
                }, searchStatus);
            }).show();
    }

    @Override
    protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }
}
