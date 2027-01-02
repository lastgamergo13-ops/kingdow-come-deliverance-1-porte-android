package com.nx.android.data.playback

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import java.io.File
import java.io.IOException
import java.util.zip.ZipInputStream

/**
 * What the player tunes per game from the library: a performance preset (CryEngine settings written into the
 * game's `user.cfg`) and mods (files that replace the game's own ones through the host's RomFS overlay,
 * `DM_ROMFS_OVERLAY`: the game's original files are never touched). Both apply the next time the game starts.
 */
internal object GameTuning {

    enum class Preset(val id: String) { DEFAULT("default"), LIGHT("light"), PERFORMANCE("performance"), MINIMUM("minimum") }

    private const val BEGIN = "; >>> nx2a-performance (managed by the app)"
    private const val END = "; <<< nx2a-performance"
    private const val PRESET_TAG = "; preset="

    /** The settings each preset adds on top of the port's own `user.cfg` (a later line wins in a CryEngine config) */
    private val CVARS: Map<Preset, List<Pair<String, String>>> = mapOf(
        Preset.LIGHT to listOf(
            "e_ViewDistRatio" to "28", "e_ViewDistRatioDetail" to "18", "e_ViewDistRatioVegetation" to "28",
            "r_TexMaxAnisotropy" to "4", "r_TexturesStreamPoolSize" to "384",
        ),
        Preset.PERFORMANCE to listOf(
            "e_ViewDistRatio" to "22", "e_ViewDistRatioDetail" to "12", "e_ViewDistRatioVegetation" to "20",
            "e_GsmLodsNum" to "2", "e_ShadowsMaxTexRes" to "512",
            "r_TexMaxAnisotropy" to "2", "r_TexturesStreamPoolSize" to "256", "r_ssdo" to "0",
        ),
        Preset.MINIMUM to listOf(
            "e_ViewDistRatio" to "15", "e_ViewDistRatioDetail" to "8", "e_ViewDistRatioVegetation" to "12",
            "e_GsmLodsNum" to "1", "e_ShadowsMaxTexRes" to "256", "e_Shadows" to "0",
            "r_TexMaxAnisotropy" to "1", "r_TexturesStreamPoolSize" to "192", "r_ssdo" to "0",
        ),
    )

    /** The `user.cfg` files of a game: the existing ones, or (none yet) one in the first RomFS folder there is */
    private fun cfgFiles(pack: File, romfsAt: String): List<File> {
        val roots = LinkedHashSet<File>()
        if (romfsAt.isNotEmpty()) roots.add(File(romfsAt))
        roots.add(File(pack, "RomFS"))
        val found = roots.map { File(it, "user.cfg") }.filter { it.isFile }
        if (found.isNotEmpty()) return found
        val dir = roots.firstOrNull { it.isDirectory } ?: return emptyList()
        return listOf(File(dir, "user.cfg"))
    }

    fun preset(pack: File, romfsAt: String): Preset {
        for (cfg in cfgFiles(pack, romfsAt)) {
            if (!cfg.isFile) continue
            val lines = try { cfg.readLines(Charsets.UTF_8) } catch (e: IOException) { continue }
            val tag = lines.firstOrNull { it.startsWith(PRESET_TAG) } ?: continue
            val id = tag.removePrefix(PRESET_TAG).trim()
            return Preset.entries.firstOrNull { it.id == id } ?: Preset.DEFAULT
        }
        return Preset.DEFAULT
    }

    fun applyPreset(pack: File, romfsAt: String, preset: Preset): Result<Unit> = runCatching {
        val files = cfgFiles(pack, romfsAt)
        if (files.isEmpty()) throw IOException("user.cfg")
        for (cfg in files) {
            if (preset == Preset.DEFAULT && !cfg.isFile) continue
            val old = if (cfg.isFile) cfg.readText(Charsets.UTF_8).split('\n').map { it.trimEnd('\r') } else emptyList()
            val kept = ArrayList<String>()
            var inside = false
            for (l in old) {
                if (l == BEGIN) { inside = true; continue }
                if (l == END) { inside = false; continue }
                if (!inside) kept.add(l)
            }
            while (kept.isNotEmpty() && kept.last().isEmpty()) kept.removeAt(kept.lastIndex)
            if (preset != Preset.DEFAULT) {
                kept.add(BEGIN)
                kept.add(PRESET_TAG + preset.id)
                for ((k, v) in CVARS[preset].orEmpty()) kept.add("$k = $v")
                kept.add(END)
            }
            writeAtomic(cfg, kept.joinToString("\n") + "\n")
        }
        // the handheld picture (a lower resolution than the docked one the port starts in) from "Performance" on
        PackEnvStore.setEnvRow(pack, "DM_OPMODE", if (preset == Preset.PERFORMANCE || preset == Preset.MINIMUM) "0" else null)
    }

    private fun writeAtomic(file: File, body: String) {
        val tmp = File(file.parentFile, "${file.name}.new")
        tmp.writeText(body, Charsets.UTF_8)
        if (!tmp.renameTo(file)) {
            file.writeText(body, Charsets.UTF_8)
            tmp.delete()
        }
    }

    // ---- rastros e sombras (teste)

    private const val FIX_BEGIN = "; >>> nx2a-ghost-fix"
    private const val FIX_END = "; <<< nx2a-ghost-fix"

    fun ghostFix(pack: File, romfsAt: String): Boolean =
        cfgFiles(pack, romfsAt).any { it.isFile && FIX_BEGIN in it.readText(Charsets.UTF_8) }

    /** Desliga a suavização temporal, o desfoque de movimento e o SSDO no user.cfg do Kingdom Come */
    fun setGhostFix(pack: File, romfsAt: String, on: Boolean): Result<Unit> = runCatching {
        val files = cfgFiles(pack, romfsAt)
        if (files.isEmpty()) throw IOException("user.cfg")
        for (cfg in files) {
            var inside = false
            val kept = ArrayList<String>()
            if (cfg.isFile) for (l in cfg.readText(Charsets.UTF_8).split('\n').map { it.trimEnd('\r') }) {
                if (l == FIX_BEGIN) { inside = true; continue }
                if (l == FIX_END) { inside = false; continue }
                if (!inside) kept.add(l)
            }
            while (kept.isNotEmpty() && kept.last().isEmpty()) kept.removeAt(kept.lastIndex)
            if (on) kept.addAll(listOf(FIX_BEGIN, "r_AntialiasingMode = 1", "r_MotionBlur = 0", "r_ssdo = 0", FIX_END))
            writeAtomic(cfg, kept.joinToString("\n") + "\n")
        }
    }

    // ---- economia extra de RAM (teste): o jogo carrega menos coisas

    private const val RAM_BEGIN = "; >>> nx2a-ram-extra"
    private const val RAM_END = "; <<< nx2a-ram-extra"

    fun ramExtra(pack: File, romfsAt: String): Boolean =
        cfgFiles(pack, romfsAt).any { it.isFile && RAM_BEGIN in it.readText(Charsets.UTF_8) }

    /** Vale por cima do preset: o bloco fica no fim do user.cfg, e a última linha é a que conta */
    fun setRamExtra(pack: File, romfsAt: String, on: Boolean): Result<Unit> = runCatching {
        val files = cfgFiles(pack, romfsAt)
        if (files.isEmpty()) throw IOException("user.cfg")
        for (cfg in files) {
            var inside = false
            val kept = ArrayList<String>()
            if (cfg.isFile) for (l in cfg.readText(Charsets.UTF_8).split('\n').map { it.trimEnd('\r') }) {
                if (l == RAM_BEGIN) { inside = true; continue }
                if (l == RAM_END) { inside = false; continue }
                if (!inside) kept.add(l)
            }
            while (kept.isNotEmpty() && kept.last().isEmpty()) kept.removeAt(kept.lastIndex)
            if (on) kept.addAll(listOf(RAM_BEGIN, "e_ViewDistRatio = 10", "e_ViewDistRatioDetail = 5",
                "e_ViewDistRatioVegetation = 8", "e_ProcVegetation = 0", "e_Decals = 0", "r_TexturesStreamPoolSize = 128", RAM_END))
            writeAtomic(cfg, kept.joinToString("\n") + "\n")
        }
    }

    // ---- mods

    private const val MODS_DIR = "romfs_mods"
    private const val OFF_MARK = ".off"
    private const val MAX_BYTES = 3L shl 30
    private val ROOT_DIRS = setOf("data", "engine", "localization", "libs", "mods", "config")

    data class Mod(val name: String, val enabled: Boolean, val sizeBytes: Long)

    /** An install that could not be done: [code] says why (empty, unsafe, too_big, open) */
    class ModError(val code: String, val arg: String = "") : Exception(code)

    fun mods(pack: File): List<Mod> =
        File(pack, MODS_DIR).listFiles()
            ?.filter { it.isDirectory && !it.name.startsWith(".") }
            ?.sortedBy { it.name.lowercase() }
            ?.map { dir -> Mod(dir.name, !File(dir, OFF_MARK).exists(), dir.walkTopDown().filter { it.isFile }.sumOf { it.length() }) }
            .orEmpty()

    fun setEnabled(pack: File, name: String, enabled: Boolean) {
        val mark = File(File(File(pack, MODS_DIR), name), OFF_MARK)
        if (enabled) mark.delete() else runCatching { mark.writeText("") }
        applyOverlay(pack)
    }

    fun remove(pack: File, name: String) {
        File(File(pack, MODS_DIR), name).deleteRecursively()
        applyOverlay(pack)
    }

    /** The host reads the enabled mods' folders, in this order, before the game's own files (a row of env.txt) */
    private fun applyOverlay(pack: File) {
        val roots = mods(pack).filter { it.enabled }.map { File(File(pack, MODS_DIR), it.name).absolutePath }
        PackEnvStore.setEnvRow(pack, "DM_ROMFS_OVERLAY", roots.takeIf { it.isNotEmpty() }?.joinToString(":"))
    }

    private fun cleanName(raw: String): String? {
        val parts = raw.replace('\\', '/').split('/').filter { it.isNotEmpty() && it != "." }
        if (parts.any { it == ".." }) return null
        return parts.joinToString("/")
    }

    /**
     * Installs a mod from a zip: the files keep their folders (the game's own layout: `Localization/...`,
     * `Mods/<name>/...`). One top folder around everything is dropped, and a mod that has a `mod.manifest` at
     * its top goes under `Mods/<name>/`, where the game's engine looks for mods. Returns the name and the
     * number of files.
     */
    fun installMod(context: Context, pack: File, uri: Uri): Result<Pair<String, Int>> = runCatching {
        val resolver = context.contentResolver
        val display = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) c.getString(0) else null
        } ?: "mod"
        val base = display.substringBeforeLast('.').replace(Regex("[^A-Za-z0-9._-]+"), "_")
            .trim('_', '.').ifEmpty { "mod" }.take(48)

        // first pass: the names, to find the layout
        val names = ArrayList<String>()
        (resolver.openInputStream(uri) ?: throw ModError("open")).use { raw ->
            ZipInputStream(raw.buffered()).use { zin ->
                while (true) {
                    val e = zin.nextEntry ?: break
                    val n = cleanName(e.name) ?: throw ModError("unsafe", e.name)
                    if (!e.isDirectory && n.isNotEmpty()) names.add(n)
                    zin.closeEntry()
                }
            }
        }
        if (names.isEmpty()) throw ModError("empty")
        val tops = names.map { it.substringBefore('/', "") }.toSet()
        val single = tops.size == 1 && tops.first().isNotEmpty() && tops.first().lowercase() !in ROOT_DIRS && names.all { it.contains('/') }
        // mods no formato de emulador (Eden, Strato, Atmosphere) guardam os arquivos dentro de uma pasta romfs/:
        // só o que está dentro dela substitui arquivos do jogo
        val romfs = Regex("(^|/)romfs/", RegexOption.IGNORE_CASE)
        val emulator = names.any { romfs.containsMatchIn(it) }
        val strip = if (single && !emulator) tops.first() + "/" else ""
        fun relative(n: String): String =
            if (!emulator) n.removePrefix(strip) else romfs.find(n)?.let { n.substring(it.range.last + 1) } ?: ""
        val hasManifest = names.any { relative(it) == "mod.manifest" }

        val modsRoot = File(pack, MODS_DIR)
        modsRoot.mkdirs()
        var name = base
        var suffix = 2
        while (File(modsRoot, name).exists()) { name = "$base-$suffix"; suffix++ }
        val prefix = if (hasManifest) "Mods/$name/" else ""
        val tmp = File(modsRoot, ".tmp-" + System.currentTimeMillis())

        var total = 0L
        var count = 0
        try {
            (resolver.openInputStream(uri) ?: throw ModError("open")).use { raw ->
                ZipInputStream(raw.buffered()).use { zin ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val e = zin.nextEntry ?: break
                        if (e.isDirectory) { zin.closeEntry(); continue }
                        val clean = cleanName(e.name) ?: throw ModError("unsafe", e.name)
                        val rel = relative(clean)
                        if (rel.isEmpty()) { zin.closeEntry(); continue }
                        val out = File(tmp, prefix + rel)
                        if (!out.canonicalPath.startsWith(tmp.canonicalPath + File.separator)) throw ModError("unsafe", e.name)
                        out.parentFile?.mkdirs()
                        out.outputStream().buffered().use { o ->
                            while (true) {
                                val k = zin.read(buf)
                                if (k < 0) break
                                total += k
                                if (total > MAX_BYTES) throw ModError("too_big")
                                o.write(buf, 0, k)
                            }
                        }
                        count++
                        zin.closeEntry()
                    }
                }
            }
            // o jogo procura a pasta de idiomas com o nome exato e o armazenamento do app diferencia maiúsculas:
            // deixa a pasta com os dois nomes
            for ((from, to) in listOf("localization" to "Localization", "Localization" to "localization")) {
                val src = File(tmp, from)
                val dst = File(tmp, to)
                if (src.isDirectory && !dst.exists()) { src.copyRecursively(dst); break }
            }
            if (!tmp.renameTo(File(modsRoot, name))) throw IOException("rename")
        } catch (e: Throwable) {
            tmp.deleteRecursively()
            throw e
        }
        applyOverlay(pack)
        name to count
    }
}
