package app.blocklink.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

final class GameVersion {
    final String minecraft;
    final String loader;
    final String build;

    GameVersion(String minecraft, String loader, String build) {
        this.minecraft = minecraft;
        this.loader = loader;
        this.build = build;
    }

    static GameVersion from(JSONObject metadata) {
        String minecraft = metadata.optString("inheritsFrom", "");
        String loader = "";
        String build = "";
        JSONArray libraries = metadata.optJSONArray("libraries");
        if (libraries != null) {
            for (int index = 0; index < libraries.length(); index++) {
                JSONObject library = libraries.optJSONObject(index);
                if (library == null) continue;
                String[] coordinate = library.optString("name").split(":", 4);
                if (coordinate.length < 3) continue;
                String kind = coordinate[0] + ":" + coordinate[1];
                switch (kind) {
                    case "net.fabricmc:fabric-loader":
                        loader = "Fabric";
                        build = coordinate[2];
                        break;
                    case "org.quiltmc:quilt-loader":
                        loader = "Quilt";
                        build = coordinate[2];
                        break;
                    case "net.minecraftforge:forge":
                    case "net.minecraftforge:fmlloader":
                        if (!loader.isEmpty() && !loader.equals("Forge")) break;
                        loader = "Forge";
                        int separator = coordinate[2].indexOf('-');
                        if (separator > 0) {
                            if (minecraft.isEmpty()) minecraft = coordinate[2].substring(0, separator);
                            build = coordinate[2].substring(separator + 1);
                        }
                        break;
                    case "net.neoforged:neoforge":
                        loader = "NeoForge";
                        build = coordinate[2];
                        break;
                    case "net.fabricmc:intermediary":
                        if (minecraft.isEmpty()) minecraft = coordinate[2];
                        break;
                    default:
                        break;
                }
            }
        }
        JSONObject arguments = metadata.optJSONObject("arguments");
        JSONArray game = arguments == null ? null : arguments.optJSONArray("game");
        if (game != null) {
            for (int index = 0; index + 1 < game.length(); index++) {
                String argument = game.optString(index);
                if ("--fml.mcVersion".equals(argument)) minecraft = game.optString(index + 1);
                if ("--fml.neoForgeVersion".equals(argument)) {
                    loader = "NeoForge";
                    build = game.optString(index + 1);
                } else if ("--fml.forgeVersion".equals(argument) && !"NeoForge".equals(loader)) {
                    loader = "Forge";
                    build = game.optString(index + 1);
                }
            }
        }
        if (loader.isEmpty() && "net.minecraft.client.main.Main".equals(metadata.optString("mainClass"))) {
            loader = "Vanilla";
            if (minecraft.isEmpty()) minecraft = metadata.optString("id", "");
        }
        return new GameVersion(minecraft, loader, build);
    }

    boolean known() {
        return !minecraft.isEmpty() && !loader.isEmpty() && ("Vanilla".equals(loader) || !build.isEmpty());
    }

    boolean matches(Room room) {
        return matches(room.version, room.loader, room.loaderVersion);
    }

    boolean matches(String game, String type, String version) {
        return known() && minecraft.equals(game) && loader.equalsIgnoreCase(type) &&
            ("Vanilla".equals(loader) || build.equals(version));
    }
}
