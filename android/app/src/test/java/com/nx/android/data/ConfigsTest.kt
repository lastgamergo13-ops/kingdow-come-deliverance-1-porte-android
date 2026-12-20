package com.nx.android.data

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.security.MessageDigest

/**
 * 构建配置的 App 侧读法（纯 JVM）：列出、包记录、漂移、删除。
 * 配置文件夹在临时目录里现做，清单的算法与 porter 的 config_store 对齐（同一套 sha256 口径）。
 */
class ConfigsTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private val tid = "0100AAAA00000000"

    // ---- 工具：现做一个配置文件夹 ----

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    private fun configsDir(): File = File(tmp.root, "configs").apply { mkdirs() }

    private fun aConfig(label: String, title: String, files: Map<String, String>,
                        baseRefs: Map<String, String> = emptyMap(), base: String = ""): File {
        val folder = File(configsDir(), "$tid--$label")
        val entries = JSONObject()
        for ((rel, body) in files) {
            val f = File(folder, rel)
            f.parentFile?.mkdirs()
            f.writeText(body)
            entries.put(rel, sha256(body))
        }
        val refs = JSONObject()
        for ((path, digest) in baseRefs) refs.put(path, digest)
        val man = JSONObject()
            .put("schema", "nx2a.config.v1")
            .put("game", tid)
            .put("title", title)
            .put("description", "")
            .put("files", entries)
            .put("base_refs", refs)
        if (base.isNotEmpty()) man.put("base_code_version", base)
        File(folder, "manifest.json").writeText(man.toString())
        return folder
    }

    private fun aPack(builtFrom: JSONObject?): File {
        val pack = tmp.newFolder("pack")
        val man = JSONObject().put("title_id", tid)
        if (builtFrom != null) man.put("built_from", builtFrom)
        File(pack, "nx2a-data.json").writeText(man.toString())
        return pack
    }

    // ---- 列出 ----

    @Test
    fun `list returns the game's configs newest first with titles`() {
        val configs = configsDir()
        aConfig("20261120-090000", "旧的那版", mapOf("profile/$tid/game.tsv" to "a\n"))
        aConfig("20261201-153000", "攻关 2026-12-01", mapOf("profile/$tid/game.tsv" to "b\n"))
        File(configs, "0100BBBB00000000--20261202-000000").mkdirs()   // 别的游戏：不出现

        val found = Configs.list(configs, tid)
        assertEquals(listOf("攻关 2026-12-01", "旧的那版"), found.map { it.title })
        assertTrue(found.all { it.digest.isNotEmpty() })
    }

    @Test
    fun `list skips folders without a readable manifest`() {
        val configs = configsDir()
        File(configs, "$tid--broken").mkdirs()
        assertTrue(Configs.list(configs, tid).isEmpty())
    }

    @Test
    fun `list reads the adapted app version`() {
        val folder = aConfig("20260101-120000", "older", mapOf("profile/game.tsv" to "g\n"), base = "0.4.1@99c66f25")
        aConfig("20260102-120000", "newer", mapOf("profile/game.tsv" to "g\n"))
        val entries = Configs.list(configsDir(), tid)
        assertEquals("0.4.1@99c66f25", entries.first { it.name == folder.name }.base)
        assertEquals("", entries.first { it.name != folder.name }.base)
    }

    @Test
    fun `listAll returns every game's configs with game names`() {
        aConfig("20260101-120000", "older", mapOf("profile/game.tsv" to "g\n"), base = "0.4.1@99c66f25")
        // 另一个游戏的配置（name_zh 进 gameName）
        val other = "0100BBBB00000000"
        val folder = File(configsDir(), "$other--20260102-120000")
        folder.mkdirs()
        File(folder, "manifest.json").writeText(JSONObject()
            .put("schema", "nx2a.config.v2").put("game", other)
            .put("title", "t").put("name_zh", "别的游戏").put("name_en", "Other Game")
            .put("files", JSONObject()).put("base_refs", JSONObject()).toString())
        val all = Configs.listAll(configsDir())
        assertEquals(2, all.size)
        val mine = all.first { it.game == tid }
        assertEquals(tid, mine.game)
        assertEquals("", mine.gameName)   // 老清单没有双名
        assertEquals("别的游戏", all.first { it.game == other }.gameName)
    }

    @Test
    fun `fitsApp only flags a known mismatch`() {
        assertTrue(Configs.fitsApp("0.4.1@99c66f25", "0.4.1-alpha03"))
        assertTrue(Configs.fitsApp("0.4.1@99c66f25", "0.4.1"))
        assertFalse(Configs.fitsApp("0.4.1@99c66f25", "0.4.2-alpha01"))
        // 没标 base 或拿不到 app 版本：不妄断，不提示
        assertTrue(Configs.fitsApp("", "0.4.2-alpha01"))
        assertTrue(Configs.fitsApp("0.4.1@99c66f25", ""))
    }

    @Test
    fun `a config patching the porter is flagged`() {
        val configs = configsDir()
        aConfig("20261201-153000", "纯引擎", mapOf("overlay/nxnative/dm/android/gfx.c" to "x\n"))
        aConfig("20261202-101010", "改了移植器", mapOf("overlay/porter/pipeline.py" to "# patched\n"))
        val found = Configs.list(configs, tid)
        assertEquals(listOf("改了移植器", "纯引擎"), found.map { it.title })
        assertTrue(found[0].porter)
        assertFalse(found[1].porter)
    }

    // ---- 全局配置（configs/edge）----

    /** 现做一个全局配置文件夹（死绑 "edge" 这个名字，没有 <tid>-- 前缀） */
    private fun anEdgeConfig(files: Map<String, String>, base: String = ""): File {
        val folder = File(configsDir(), "edge")
        val entries = JSONObject()
        for ((rel, body) in files) {
            val f = File(folder, rel)
            f.parentFile?.mkdirs()
            f.writeText(body)
            entries.put(rel, sha256(body))
        }
        val man = JSONObject()
            .put("schema", "nx2a.config.v2")
            .put("title", "全局修复")
            .put("description", "all games")
            .put("files", entries)
            .put("base_refs", JSONObject())
        if (base.isNotEmpty()) man.put("base_code_version", base)
        File(folder, "manifest.json").writeText(man.toString())
        return folder
    }

    @Test
    fun `edgeConfig reads the edge folder's manifest`() {
        anEdgeConfig(mapOf("overlay/porter/pipeline.py" to "# patched\n"), base = "0.4.1@99c66f25")

        val entry = Configs.edgeConfig(configsDir())!!
        assertEquals("edge", entry.name)
        assertEquals("全局修复", entry.title)
        assertEquals("all games", entry.description)
        assertEquals("0.4.1@99c66f25", entry.base)
        assertTrue(entry.porter)
        assertTrue(entry.digest.isNotEmpty())
    }

    @Test
    fun `edgeConfig stays out of the per-game and the manage-page listings`() {
        anEdgeConfig(mapOf("profile/game.tsv" to "g\n"))
        aConfig("20261201-153000", "本游戏的", mapOf("profile/$tid/game.tsv" to "a\n"))

        assertEquals(listOf("本游戏的"), Configs.list(configsDir(), tid).map { it.title })
        assertEquals(listOf("本游戏的"), Configs.listAll(configsDir()).map { it.title })
    }

    @Test
    fun `edgeConfig is null without the folder or with a broken manifest`() {
        val configs = configsDir()
        assertNull(Configs.edgeConfig(configs))
        File(configs, "edge").mkdirs()   // 文件夹在、清单不在
        assertNull(Configs.edgeConfig(configs))
        File(configs, "edge/manifest.json")
            .writeText(JSONObject().put("schema", "nx2a.other.v9").toString())
        assertNull(Configs.edgeConfig(configs))   // schema 不认识
    }

    // ---- seed（assets → configs/edge）：首启、升级覆盖、缺失重 seed ----

    /** 一份 assets 侧的 edge 配置：路径 → 内容（含清单） */
    private fun edgeAssets(files: Map<String, String>): Pair<List<String>, (String) -> ByteArray?> {
        val entries = JSONObject()
        for ((rel, body) in files) if (rel != "manifest.json") entries.put(rel, sha256(body))
        val man = JSONObject()
            .put("schema", "nx2a.config.v2").put("title", "edge")
            .put("files", entries).put("base_refs", JSONObject())
        val all = files + ("manifest.json" to man.toString())
        return all.keys.toList() to { rel -> all[rel]?.toByteArray() }
    }

    @Test
    fun `seedEdge copies the shipped config when the device has none`() {
        val (names, read) = edgeAssets(mapOf(
            "overlay/nxnative/dm/android/gfx.c" to "int gfx; // edge\n",
            "overlay/porter/pipeline.py" to "# edge\n"))

        val outcome = Configs.seedEdge(configsDir(), names, read)

        val entry = Configs.edgeConfig(configsDir())!!
        assertEquals("edge", entry.title)
        assertTrue(entry.porter)
        val copied = File(configsDir(), "edge/overlay/nxnative/dm/android/gfx.c")
        assertEquals("int gfx; // edge\n", copied.readText())
        // 落盘的指纹随结果带出（调用方记进 prefs 的 edge_seeded）
        assertEquals(Configs.SeedOutcome.Seeded(entry.digest), outcome)
    }

    @Test
    fun `seedEdge keeps the same version untouched`() {
        val (names, read) = edgeAssets(mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // edge\n"))
        val first = Configs.seedEdge(configsDir(), names, read) as Configs.SeedOutcome.Seeded

        // 同版再 seed：不动（一次清单读的廉价路径），prefs 记的与清单的指纹一致
        assertEquals(Configs.SeedOutcome.Kept, Configs.seedEdge(configsDir(), names, read))
        assertEquals(first.digest, Configs.edgeConfig(configsDir())!!.digest)
    }

    @Test
    fun `seedEdge overwrites a local config whose digest differs`() {
        anEdgeConfig(mapOf(
            "overlay/nxnative/dm/android/gfx.c" to "int gfx; // 旧版\n",
            "overlay/old.c" to "int old;\n"))
        val (names, read) = edgeAssets(mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // shipped\n"))

        // 升级覆盖：edge 是发版物，指纹不同就整份换掉，无需询问
        val outcome = Configs.seedEdge(configsDir(), names, read)
        assertTrue(outcome is Configs.SeedOutcome.Seeded)
        assertEquals("int gfx; // shipped\n",
            File(configsDir(), "edge/overlay/nxnative/dm/android/gfx.c").readText())
        // 旧目录整份清掉再落盘，旧版独有的文件不留
        assertFalse(File(configsDir(), "edge/overlay/old.c").exists())
        assertEquals(Configs.edgeConfig(configsDir())!!.digest, (outcome as Configs.SeedOutcome.Seeded).digest)
    }

    @Test
    fun `seedEdge seeds again after the folder is gone`() {
        val configs = configsDir()
        val (names, read) = edgeAssets(mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // edge\n"))
        Configs.seedEdge(configs, names, read)
        Configs.delete(File(configs, "edge"))

        // edge 不可删除；文件夹没了（如清数据）就当缺失重新 seed
        val outcome = Configs.seedEdge(configs, names, read)
        assertTrue(outcome is Configs.SeedOutcome.Seeded)
        assertEquals("int gfx; // edge\n", File(configs, "edge/overlay/nxnative/dm/android/gfx.c").readText())
    }

    @Test
    fun `seedEdge treats a broken local manifest as absent and seeds over it`() {
        val configs = configsDir()
        File(configs, "edge/overlay").mkdirs()
        File(configs, "edge/manifest.json").writeText("{ not json")
        File(configs, "edge/overlay/leftover.c").writeText("int leftover;\n")
        val (names, read) = edgeAssets(mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // edge\n"))

        assertTrue(Configs.seedEdge(configs, names, read) is Configs.SeedOutcome.Seeded)
        // 半成品被清掉，新的一份读得出来
        assertFalse(File(configs, "edge/overlay/leftover.c").exists())
        assertEquals("edge", Configs.edgeConfig(configs)?.title)
    }

    @Test
    fun `seedEdge refuses a broken shipped manifest and writes nothing`() {
        val configs = configsDir()
        // assets 侧清单坏了：不把坏配置拷出去
        assertEquals(Configs.SeedOutcome.None,
            Configs.seedEdge(configs, listOf("manifest.json"), read = { "{ broken".toByteArray() }))
        // schema 不认识：同上
        val badSchema = JSONObject().put("schema", "nx2a.other.v9").toString()
        assertEquals(Configs.SeedOutcome.None,
            Configs.seedEdge(configs, listOf("manifest.json"), read = { badSchema.toByteArray() }))
        // assets 里根本没有 edge 配置（没有清单）：安静过去
        assertEquals(Configs.SeedOutcome.None, Configs.seedEdge(configs, emptyList(), read = { null }))
        assertFalse(File(configs, "edge").exists())
    }

    @Test
    fun `seedEdge never writes outside the edge folder`() {
        val (names, read) = edgeAssets(mapOf(
            "overlay/nxnative/ok.c" to "int ok;\n",
            "../escape.c" to "int evil;\n",
            "/abs.c" to "int evil;\n"))

        assertTrue(Configs.seedEdge(configsDir(), names, read) is Configs.SeedOutcome.Seeded)
        assertFalse(File(configsDir(), "escape.c").exists())
        assertFalse(File(configsDir().parentFile, "escape.c").exists())
        assertTrue(File(configsDir(), "edge/overlay/nxnative/ok.c").isFile)
    }

    // ---- 包记录 ----

    @Test
    fun `builtFrom reads the pack's record`() {
        val pack = aPack(JSONObject()
            .put("kind", "config").put("folder", "$tid--20261201-153000").put("title", "攻关"))
        val built = Configs.builtFrom(pack)
        assertEquals("config", built.kind)
        assertEquals("$tid--20261201-153000", built.folder)
        assertEquals("攻关", built.title)
    }

    @Test
    fun `builtFrom of an old pack is empty`() {
        assertEquals("", Configs.builtFrom(aPack(null)).kind)
    }

    // ---- 漂移 ----

    @Test
    fun `drift flags an overlay file the code update touched`() {
        val tool = tmp.newFolder("tool")
        File(tool, "nxnative/dm/android").mkdirs()
        File(tool, "nxnative/dm/android/gfx.c").writeText("int gfx; // v2\n")
        val config = aConfig("20261201-153000", "攻关",
            mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // fixed\n"),
            baseRefs = mapOf("nxnative/dm/android/gfx.c" to sha256("int gfx; // v1\n")))

        assertEquals(listOf("nxnative/dm/android/gfx.c"), Configs.drift(config, tool))
    }

    @Test
    fun `no drift when the tool file still matches the base ref`() {
        val tool = tmp.newFolder("tool")
        File(tool, "nxnative/dm/android").mkdirs()
        File(tool, "nxnative/dm/android/gfx.c").writeText("int gfx; // v1\n")
        val config = aConfig("20261201-153000", "攻关",
            mapOf("overlay/nxnative/dm/android/gfx.c" to "int gfx; // fixed\n"),
            baseRefs = mapOf("nxnative/dm/android/gfx.c" to sha256("int gfx; // v1\n")))

        assertTrue(Configs.drift(config, tool).isEmpty())
    }

    @Test
    fun `a profile-only config never drifts`() {
        val tool = tmp.newFolder("tool")
        val config = aConfig("20261201-153000", "攻关", mapOf("profile/$tid/game.tsv" to "a\n"))
        assertTrue(Configs.drift(config, tool).isEmpty())
    }

    @Test
    fun `an overlay-added file drifts only when the tree gains the same path`() {
        val tool = tmp.newFolder("tool")
        File(tool, "nxnative/dm/android").mkdirs()
        // v1 清单：空串基线 = absent（overlay 新增，树里本来没有）
        val config = aConfig("20261201-153000", "攻关",
            mapOf("overlay/nxnative/dm/android/brand_new.c" to "int added;\n"),
            baseRefs = mapOf("nxnative/dm/android/brand_new.c" to ""))

        // 树仍没有它：合法新增，不算漂移
        assertTrue(Configs.drift(config, tool).isEmpty())
        // 树凭空长出同路径文件：新增开始遮挡真实树文件，算漂移
        File(tool, "nxnative/dm/android/brand_new.c").writeText("int added_upstream;\n")
        assertEquals(listOf("nxnative/dm/android/brand_new.c"), Configs.drift(config, tool))
    }

    // ---- 删除 ----

    @Test
    fun `delete removes only that folder`() {
        val configs = configsDir()
        val keep = aConfig("20261120-090000", "留着", mapOf("profile/$tid/game.tsv" to "a\n"))
        val gone = aConfig("20261201-153000", "删掉", mapOf("profile/$tid/game.tsv" to "b\n"))

        assertTrue(Configs.delete(gone))
        assertFalse(gone.exists())
        assertTrue(keep.isDirectory)
        assertEquals(listOf("留着"), Configs.list(configs, tid).map { it.title })
    }
}
