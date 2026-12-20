package com.nx.android.domain

import com.nx.android.data.Configs
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/**
 * The community packages, pure JVM: the index's parsing, the list's TTL, and the package's red
 * lines (the same rules as the repository gate) plus the landing.
 * Packages are made on the spot with ZipOutputStream.
 */
class CommunityPackagesTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private val tid = "01002EF01A316000"

    // ---- helpers ----

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    /** A manifest with every field the app reads */
    private fun manifestJson(
        files: Map<String, String>,
        schema: String = "nx2a.config.v2",
        game: String = tid,
    ): String {
        val entries = JSONObject()
        for ((rel, body) in files) entries.put(rel, sha256(body))
        return JSONObject()
            .put("schema", schema)
            .put("game", game)
            .put("title", "Brotato fixed")
            .put("description", "black screen fixed")
            .put("name_en", "Brotato")
            .put("name_zh", "土豆兄弟")
            .put("base_code_version", "0.4.1@7f7871ab")
            .put("verification", "verified")
            .put("provenance", JSONObject().put("kind", "ai-fix").put("detail", "AI fix session 2026-12-03"))
            .put("files", entries)
            .put("base_refs", JSONObject())
            .toString()
    }

    /** A package zip: the given entries (path -> bytes); the manifest goes in unless said otherwise */
    private fun aPackage(
        files: Map<String, ByteArray>,
        manifest: String?,
        extraEntries: Map<String, ByteArray> = emptyMap(),
    ): File {
        val zip = File(tmp.root, "pkg-${System.nanoTime()}.zip")
        ZipOutputStream(zip.outputStream()).use { zf ->
            if (manifest != null) {
                zf.putNextEntry(ZipEntry("manifest.json"))
                zf.write(manifest.toByteArray())
                zf.closeEntry()
            }
            for ((rel, bytes) in files + extraEntries) {
                zf.putNextEntry(ZipEntry(rel))
                zf.write(bytes)
                zf.closeEntry()
            }
        }
        return zip
    }

    private fun textPackage(
        files: Map<String, String> = mapOf("profile/$tid/game.tsv" to "g\n"),
        manifest: String? = null,
        extraEntries: Map<String, ByteArray> = emptyMap(),
    ): File {
        val man = manifest ?: manifestJson(files.mapValues { it.value })
        return aPackage(files.mapValues { it.value.toByteArray() }, man, extraEntries)
    }

    private fun staging(): File = File(tmp.root, "staging-${System.nanoTime()}")

    private fun ok(zip: File): CommunityPackages.Manifest =
        (CommunityPackages.inspect(zip, staging()) as CommunityPackages.Check.Ok).manifest

    private fun rejected(zip: File): String =
        (CommunityPackages.inspect(zip, staging()) as CommunityPackages.Check.Rejected).reason

    // ---- the index ----

    @Test
    fun `parseIndex reads a full record`() {
        val json = """[{
            "tid": "$tid", "name_en": "Brotato", "name_zh": "土豆兄弟",
            "description": "black screen fixed",
            "source": {"kind": "pr", "label": "PR #411", "url": "https://example.test/411"},
            "version": "0.4.1@7f7871ab", "status": "verified",
            "profile": 8, "overlay": 10,
            "download": "https://example.test/$tid.zip", "issue": "https://example.test/q=$tid"
        }]"""
        val games = CommunityPackages.parseIndex(json)!!
        assertEquals(1, games.size)
        val g = games[0]
        assertEquals(tid, g.tid)
        assertEquals("Brotato", g.nameEn)
        assertEquals("土豆兄弟", g.nameZh)
        assertEquals("black screen fixed", g.description)
        assertEquals("pr", g.source.kind)
        assertEquals("PR #411", g.source.label)
        assertEquals("0.4.1@7f7871ab", g.version)
        assertEquals(CommunityPackages.STATUS_VERIFIED, g.status)
        assertEquals(8, g.profile)
        assertEquals(10, g.overlay)
        assertEquals("https://example.test/$tid.zip", g.download)
    }

    @Test
    fun `parseIndex tolerates missing fields and skips records without a tid`() {
        val json = """[
            {"tid": "$tid"},
            {"name_en": "No tid here"},
            {"tid": "not-a-tid"},
            42
        ]"""
        val games = CommunityPackages.parseIndex(json)!!
        assertEquals(1, games.size)
        val g = games[0]
        assertEquals("", g.nameEn)
        assertEquals("", g.version)
        assertEquals(CommunityPackages.STATUS_PENDING, g.status)
        assertEquals(0, g.profile)
        assertEquals("", g.source.kind)
    }

    @Test
    fun `parseIndex reads an unknown status as pending`() {
        val json = """[{"tid": "$tid", "status": "play-verified"}]"""
        assertEquals(CommunityPackages.STATUS_PENDING, CommunityPackages.parseIndex(json)!![0].status)
    }

    @Test
    fun `parseIndex refuses text that is not the index`() {
        assertNull(CommunityPackages.parseIndex("{ not json"))
        assertNull(CommunityPackages.parseIndex("{\"tid\": \"x\"}"))   // an object, not the array
    }

    @Test
    fun `a game name falls back to the other language and then the tid`() {
        val g = CommunityPackages.Game(
            tid = tid, nameEn = "Brotato", nameZh = "", description = "",
            source = CommunityPackages.Source("", "", ""), version = "",
            status = CommunityPackages.STATUS_PENDING, profile = 0, overlay = 0,
            download = "", issue = "",
        )
        assertEquals("Brotato", g.name(zh = true))
        assertEquals("Brotato", g.name(zh = false))
        val noName = g.copy(nameEn = "")
        assertEquals(tid, noName.name(zh = false))
    }

    // ---- the TTL and the download chain ----

    @Test
    fun `the list is fresh inside the TTL only`() {
        val now = 1_000_000_000L
        assertTrue(CommunityPackages.isFresh(now - CommunityPackages.TTL_MS + 1, now))
        assertFalse(CommunityPackages.isFresh(now - CommunityPackages.TTL_MS - 1, now))
        assertFalse(CommunityPackages.isFresh(0, now))            // never fetched
        assertTrue(CommunityPackages.isFresh(now + 60_000, now))  // clock skew reads as fresh
    }

    @Test
    fun `the direct url comes first and the proxies after it`() {
        val urls = CommunityPackages.downloadUrls("https://example.test/pkg.zip")
        assertEquals("https://example.test/pkg.zip", urls.first())
        assertEquals(1 + CommunityPackages.PROXY_PREFIXES.size, urls.size)
        assertTrue(urls.drop(1).all { it.endsWith("https://example.test/pkg.zip") })
    }

    // ---- the download routes ----

    @Test
    fun `the picker offers auto, the direct link and every proxy`() {
        val routes = CommunityPackages.routes("https://github.com/x/pkg.zip")
        assertEquals(2 + CommunityPackages.PROXIES.size, routes.size)
        assertEquals(CommunityPackages.AUTO_ROUTE_ID, routes.first().id)
        // 自动 = 整条回退链;直连与每条代理各只有自己的一条 URL
        assertEquals(CommunityPackages.downloadUrls("https://github.com/x/pkg.zip"), routes.first().urls)
        val direct = routes.first { it.id == CommunityPackages.DIRECT_ROUTE_ID }
        assertEquals(listOf("https://github.com/x/pkg.zip"), direct.urls)
        assertEquals("github.com", direct.host)
        val proxies = routes.drop(2)
        assertEquals(CommunityPackages.PROXIES.map { it.first }, proxies.map { it.id })
        for ((route, proxy) in proxies.zip(CommunityPackages.PROXIES)) {
            assertEquals(listOf(proxy.second + "https://github.com/x/pkg.zip"), route.urls)
            assertEquals(proxy.second.removePrefix("https://").substringBefore('/'), route.host)
        }
    }

    @Test
    fun `the default route is the saved one, or auto when it is unknown`() {
        val routes = CommunityPackages.routes("https://github.com/x/pkg.zip")
        assertEquals("LLKK", CommunityPackages.defaultRoute(routes, "LLKK").id)
        assertEquals(CommunityPackages.DIRECT_ROUTE_ID,
            CommunityPackages.defaultRoute(routes, CommunityPackages.DIRECT_ROUTE_ID).id)
        // 没存过(空串)或存了一条已经不存在的线:回自动
        assertEquals(CommunityPackages.AUTO_ROUTE_ID, CommunityPackages.defaultRoute(routes, "").id)
        assertEquals(CommunityPackages.AUTO_ROUTE_ID, CommunityPackages.defaultRoute(routes, "gone-proxy").id)
    }

    // ---- the package's red lines ----

    @Test
    fun `a sound package passes with its manifest read`() {
        val man = ok(textPackage())
        assertEquals(tid, man.game)
        assertEquals("Brotato fixed", man.title)
        assertEquals("black screen fixed", man.description)
        assertEquals("Brotato", man.nameEn)
        assertEquals("土豆兄弟", man.nameZh)
        assertEquals("0.4.1@7f7871ab", man.base)
        assertEquals("verified", man.verification)
        assertEquals("ai-fix", man.provenanceKind)
        assertEquals("AI fix session 2026-12-03", man.provenanceDetail)
        assertEquals(setOf("profile/$tid/game.tsv"), man.files.keys)
    }

    @Test
    fun `text that is not a zip is refused`() {
        val zip = File(tmp.root, "not.zip").apply { writeText("hello") }
        assertEquals("not_a_zip", rejected(zip))
    }

    @Test
    fun `a package without a manifest is refused`() {
        val zip = aPackage(mapOf("profile/$tid/game.tsv" to "g\n".toByteArray()), manifest = null)
        assertEquals("no_manifest", rejected(zip))
    }

    @Test
    fun `a v1 manifest is refused (the site publishes v2 only)`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        assertEquals("bad_schema", rejected(textPackage(files, manifestJson(files, schema = "nx2a.config.v1"))))
    }

    @Test
    fun `a package without a legal title id is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        assertEquals("bad_tid", rejected(textPackage(files, manifestJson(files, game = "XYZ"))))
    }

    @Test
    fun `an empty config is refused`() {
        assertEquals("empty_files", rejected(textPackage(emptyMap(), manifestJson(emptyMap()))))
    }

    @Test
    fun `a path escaping the package is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files, extraEntries = mapOf("../evil.txt" to "x".toByteArray()))
        assertEquals("path_escape:../evil.txt", rejected(zip))
    }

    @Test
    fun `an absolute path in the package is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files, extraEntries = mapOf("/abs.txt" to "x".toByteArray()))
        assertEquals("path_escape:/abs.txt", rejected(zip))
    }

    @Test
    fun `keys are refused wherever they ride`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files, extraEntries = mapOf("profile/$tid/prod.keys" to "k".toByteArray()))
        assertTrue(rejected(zip).startsWith("forbidden_name:"))
        val zip2 = textPackage(files, extraEntries = mapOf("overlay/nxnative/backup.keys" to "k".toByteArray()))
        assertTrue(rejected(zip2).startsWith("forbidden_name:"))
    }

    @Test
    fun `a game file by extension is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files, extraEntries = mapOf("profile/$tid/update.nsp" to "x".toByteArray()))
        assertTrue(rejected(zip).startsWith("game_file:"))
    }

    @Test
    fun `a game file by content is refused even under an innocent name`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val nsp = "PFS0".toByteArray() + ByteArray(64)
        // 没列进清单也拒：内容嗅探对包里的每个条目生效
        val zip = textPackage(files, extraEntries = mapOf("profile/$tid/notes.tsv" to nsp))
        assertTrue(rejected(zip).startsWith("game_file:"))
    }

    @Test
    fun `a game file listed in the manifest is refused by content`() {
        val nsp = "PFS0".toByteArray() + ByteArray(64)
        val entries = JSONObject().put("profile/$tid/notes.tsv", sha256(nsp))
        val manual = JSONObject()
            .put("schema", "nx2a.config.v2").put("game", tid)
            .put("files", entries).put("base_refs", JSONObject()).toString()
        assertTrue(rejected(aPackage(mapOf("profile/$tid/notes.tsv" to nsp), manual)).startsWith("game_file:"))
    }

    @Test
    fun `a digest that does not match is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val man = manifestJson(files).replace(sha256("g\n"), sha256("tampered\n"))
        assertTrue(rejected(textPackage(files, man)).startsWith("digest_mismatch:"))
    }

    @Test
    fun `a listed file missing from the package is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n", "profile/$tid/shader_map.tsv" to "s\n")
        // 清单列了两个文件，包里只装一个
        val zip = aPackage(
            mapOf("profile/$tid/game.tsv" to "g\n".toByteArray()),
            manifestJson(files),
        )
        assertTrue(rejected(zip).startsWith("missing_file:"))
    }

    @Test
    fun `content outside profile and overlay is refused`() {
        val files = mapOf("porter/pipeline.py" to "# patched\n")
        assertTrue(rejected(textPackage(files, manifestJson(files))).startsWith("bad_file_key:"))
    }

    @Test
    fun `spec md listed in manifest files is accepted`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n", "spec.md" to "# spec\n")
        assertTrue("spec.md" in ok(textPackage(files, manifestJson(files))).files)
    }

    @Test
    fun `an overlay outside the engine and the porter is refused`() {
        val files = mapOf("overlay/tools/secret.py" to "# x\n")
        assertTrue(rejected(textPackage(files, manifestJson(files))).startsWith("bad_overlay_target:"))
    }

    @Test
    fun `a declared size over the cap is refused before anything lands`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files)
        val check = CommunityPackages.inspect(zip, staging(), maxBytes = 4)
        assertEquals("too_big", (check as CommunityPackages.Check.Rejected).reason)
    }

    @Test
    fun `nothing lands outside the staging folder`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files, extraEntries = mapOf("sub/../../escape.txt" to "x".toByteArray()))
        val staging = staging()
        val check = CommunityPackages.inspect(zip, staging)
        assertTrue(check is CommunityPackages.Check.Rejected)
        assertFalse(File(staging.parentFile, "escape.txt").exists())
    }

    // ---- landing ----

    @Test
    fun `a checked package lands as tid--community with its spec and manifest`() {
        val files = mapOf(
            "profile/$tid/game.tsv" to "g\n",
            "overlay/nxnative/dm/android/gfx.c" to "int gfx;\n",
        )
        val zip = textPackage(files, extraEntries = mapOf("spec.md" to "# notes\n".toByteArray()))
        val staging = staging()
        val man = (CommunityPackages.inspect(zip, staging) as CommunityPackages.Check.Ok).manifest
        val configs = File(tmp.root, "configs")
        val folder = CommunityPackages.land(staging, man, configs)

        assertEquals("$tid--community", folder.name)
        assertEquals("g\n", File(folder, "profile/$tid/game.tsv").readText())
        assertEquals("int gfx;\n", File(folder, "overlay/nxnative/dm/android/gfx.c").readText())
        assertEquals("# notes\n", File(folder, "spec.md").readText())
        // 落地清单原样保留（provenance、verification 都在），app 的读法直接认
        val entry = Configs.list(configs, tid).single()
        assertEquals("Brotato fixed", entry.title)
        assertEquals("0.4.1@7f7871ab", entry.base)
    }

    @Test
    fun `landing over an existing folder is refused`() {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val zip = textPackage(files)
        val staging = staging()
        val man = (CommunityPackages.inspect(zip, staging) as CommunityPackages.Check.Ok).manifest
        val configs = File(tmp.root, "configs")
        CommunityPackages.land(staging, man, configs)
        val zip2 = textPackage(files)
        val staging2 = staging()
        val man2 = (CommunityPackages.inspect(zip2, staging2) as CommunityPackages.Check.Ok).manifest
        assertTrue(runCatching { CommunityPackages.land(staging2, man2, configs) }.isFailure)
    }

    @Test
    fun `the digest matches what Configs computes for the landed folder`() {
        val files = mapOf(
            "profile/$tid/game.tsv" to "g\n",
            "overlay/porter/pipeline.py" to "# patched\n",
        )
        val zip = textPackage(files)
        val staging = staging()
        val man = (CommunityPackages.inspect(zip, staging) as CommunityPackages.Check.Ok).manifest
        val configs = File(tmp.root, "configs")
        CommunityPackages.land(staging, man, configs)

        val landed = Configs.list(configs, tid).single()
        assertEquals(CommunityPackages.digestOf(man.files), landed.digest)
        assertTrue(landed.porter)   // overlay/porter/ 的标记也读得出来
    }

    @Test
    fun `folderFor names the community slot`() {
        val configs = File(tmp.root, "configs")
        assertEquals(File(configs, "$tid--community"), CommunityPackages.folderFor(configs, tid))
        assertEquals(File(configs, "$tid--community"), CommunityPackages.folderFor(configs, tid.lowercase()))
    }
}
