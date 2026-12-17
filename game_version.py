from dataclasses import dataclass


@dataclass(frozen=True)
class GameVersion:
    minecraft: str
    loader: str
    build: str

    @property
    def known(self):
        return bool(self.minecraft and self.loader and (self.build or self.loader == "Vanilla"))

    def matches(self, room):
        return (self.known and self.minecraft == room["version"] and self.loader.casefold() == room["loader"].casefold()
                and (self.loader == "Vanilla" or self.build == room["loaderVersion"]))


def read_game_version(metadata):
    minecraft = metadata.get("inheritsFrom") or ""
    loader = build = ""
    for library in metadata.get("libraries", []):
        coordinate = library.get("name", "").split(":", 3)
        if len(coordinate) < 3:
            continue
        group, artifact, version = coordinate[:3]
        if (group, artifact) == ("net.fabricmc", "fabric-loader"):
            loader, build = "Fabric", version
        elif (group, artifact) == ("org.quiltmc", "quilt-loader"):
            loader, build = "Quilt", version
        elif (group, artifact) == ("net.neoforged", "neoforge"):
            loader, build = "NeoForge", version
        elif group == "net.minecraftforge" and artifact in ("forge", "fmlloader") and loader in ("", "Forge"):
            loader = "Forge"
            base, separator, suffix = version.partition("-")
            if separator:
                minecraft, build = minecraft or base, suffix
        elif (group, artifact) == ("net.fabricmc", "intermediary"):
            minecraft = minecraft or version

    arguments = metadata.get("arguments", {}).get("game", [])
    flags = {key: value for key, value in zip(arguments, arguments[1:]) if isinstance(key, str) and isinstance(value, str)}
    minecraft = flags.get("--fml.mcVersion", minecraft)
    if "--fml.neoForgeVersion" in flags:
        loader, build = "NeoForge", flags["--fml.neoForgeVersion"]
    elif "--fml.forgeVersion" in flags and loader != "NeoForge":
        loader, build = "Forge", flags["--fml.forgeVersion"]
    if not loader and metadata.get("mainClass") == "net.minecraft.client.main.Main":
        loader, minecraft = "Vanilla", minecraft or metadata.get("id", "")
    return GameVersion(minecraft, loader, build)
