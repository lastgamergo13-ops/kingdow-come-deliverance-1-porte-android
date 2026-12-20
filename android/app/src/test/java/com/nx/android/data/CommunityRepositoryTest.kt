package com.nx.android.data

import com.nx.android.domain.CommunityPackages
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/**
 * The community repository with fake network: the cache's TTL, the offline fallback, the download's
 * proxy chain, and the import's outcomes (parked / same / conflict / rejected).
 */
class CommunityRepositoryTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private val tid = "01002EF01A316000"

    private var now = 1_000_000_000L
    private val fetchedUrls = mutableListOf<String>()

    private fun dirs() = Triple(
        File(tmp.root, "cache"),
        File(tmp.root, "configs"),
        File(tmp.root, "work"),
    )

    private fun autoRoute(game: CommunityPackages.Game) = CommunityPackages.routes(game.download).first()

    private fun aGame(tid: String = this.tid, download: String = "https://direct.test/$tid.zip") =
        CommunityPackages.Game(
            tid = tid, nameEn = "Brotato", nameZh = "土豆兄弟", description = "",
            source = CommunityPackages.Source("user", "", ""), version = "0.4.1@7f7871ab",
            status = CommunityPackages.STATUS_VERIFIED, profile = 1, overlay = 1,
            download = download, issue = "",
        )

    private fun indexJson(games: List<CommunityPackages.Game> = listOf(aGame())): String {
        val array = org.json.JSONArray()
        for (g in games) {
            array.put(JSONObject()
                .put("tid", g.tid).put("name_en", g.nameEn).put("name_zh", g.nameZh)
                .put("description", g.description)
                .put("source", JSONObject().put("kind", g.source.kind).put("label", g.source.label).put("url", g.source.url))
                .put("version", g.version).put("status", g.status)
                .put("profile", g.profile).put("overlay", g.overlay)
                .put("download", g.download).put("issue", g.issue))
        }
        return array.toString()
    }

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    /** A sound package for the fake downloader to hand over */
    private fun aPackage(): ByteArray {
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val entries = JSONObject()
        for ((rel, body) in files) entries.put(rel, sha256(body))
        val man = JSONObject()
            .put("schema", "nx2a.config.v2").put("game", tid)
            .put("title", "Brotato fixed").put("description", "")
            .put("files", entries).put("base_refs", JSONObject())
        val out = java.io.ByteArrayOutputStream()
        ZipOutputStream(out).use { zf ->
            zf.putNextEntry(ZipEntry("manifest.json")); zf.write(man.toString().toByteArray()); zf.closeEntry()
            for ((rel, body) in files) {
                zf.putNextEntry(ZipEntry(rel)); zf.write(body.toByteArray()); zf.closeEntry()
            }
        }
        return out.toByteArray()
    }

    /** A repository whose network is the given behaviour; downloads answer with a sound package */
    private fun repository(
        fetchText: (String) -> String?,
        fetchFile: (String, File, (Float) -> Unit, () -> Boolean) -> Result<File> = { _, dest, _, _ ->
            dest.parentFile?.mkdirs()
            dest.writeBytes(aPackage())
            Result.success(dest)
        },
    ): CommunityRepository {
        val (cache, configs, work) = dirs()
        return CommunityRepository(cache, configs, work, fetchText, fetchFile) { now }
    }

    // ---- the list's cache and TTL ----

    @Test
    fun `a fresh cache serves without touching the network`() {
        val repo = repository(fetchText = { indexJson() })
        assertTrue(repo.readIndex(refresh = false).isSuccess)
        val offNetwork = repository(fetchText = { throw AssertionError("the network was touched") })
        val result = offNetwork.readIndex(refresh = false)
        assertTrue(result.isSuccess)
        assertFalse(result.getOrThrow().stale)
        assertEquals(1, result.getOrThrow().games.size)
    }

    @Test
    fun `a stale cache is refetched and the cache rewritten`() {
        val repo = repository(fetchText = { indexJson() })
        assertTrue(repo.readIndex(refresh = false).isSuccess)
        now += CommunityPackages.TTL_MS + 1
        var asked = 0
        val refetching = repository(fetchText = { asked++; indexJson(listOf(aGame(), aGame("0100AAAA00000000"))) })
        val result = refetching.readIndex(refresh = false)
        assertEquals(1, asked)
        assertEquals(2, result.getOrThrow().games.size)
        assertFalse(result.getOrThrow().stale)
    }

    @Test
    fun `an explicit refresh refetches even inside the TTL`() {
        var asked = 0
        val repo = repository(fetchText = { asked++; indexJson() })
        assertTrue(repo.readIndex(refresh = false).isSuccess)
        assertTrue(repo.readIndex(refresh = true).isSuccess)
        assertEquals(2, asked)
    }

    @Test
    fun `the network away falls back to the cache however old it is`() {
        val repo = repository(fetchText = { indexJson() })
        assertTrue(repo.readIndex(refresh = false).isSuccess)
        now += CommunityPackages.TTL_MS * 30
        val offline = repository(fetchText = { null })
        val result = offline.readIndex(refresh = false)
        assertTrue(result.isSuccess)
        assertTrue(result.getOrThrow().stale)
        assertEquals(1, result.getOrThrow().games.size)
    }

    @Test
    fun `no cache and no network is a failure`() {
        val offline = repository(fetchText = { null })
        assertTrue(offline.readIndex(refresh = false).isFailure)
    }

    @Test
    fun `a broken answer does not poison the cache`() {
        val repo = repository(fetchText = { indexJson() })
        assertTrue(repo.readIndex(refresh = false).isSuccess)
        now += CommunityPackages.TTL_MS + 1
        val broken = repository(fetchText = { "{ not json" })
        val result = broken.readIndex(refresh = false)
        assertTrue(result.isSuccess)          // 旧缓存接着用
        assertTrue(result.getOrThrow().stale)
    }

    // ---- the download chain ----

    @Test
    fun `a failing direct url falls to the proxies`() {
        val (cache, configs, work) = dirs()
        val repo = CommunityRepository(cache, configs, work,
            fetchText = { null },
            fetchFile = { url, dest, _, _ ->
                fetchedUrls += url
                if (fetchedUrls.size == 1) Result.failure(IOException("HTTP 403"))
                else {
                    dest.parentFile?.mkdirs(); dest.writeBytes(aPackage()); Result.success(dest)
                }
            }) { now }
        val result = aGame().let { repo.download(it, autoRoute(it), {}, { false }) }
        assertTrue(result.isSuccess)
        assertEquals("https://direct.test/$tid.zip", fetchedUrls.first())
        assertEquals("https://ghproxy.com/https://direct.test/$tid.zip", fetchedUrls[1])
        assertTrue(result.getOrThrow().isFile)
    }

    @Test
    fun `a cancelled download stops the chain at once`() {
        val (cache, configs, work) = dirs()
        val repo = CommunityRepository(cache, configs, work,
            fetchText = { null },
            fetchFile = { url, _, _, _ ->
                fetchedUrls += url
                Result.failure(IOException("cancelled"))
            }) { now }
        // 第一次尝试后被取消：不再试代理
        val result = aGame().let { repo.download(it, autoRoute(it), {}, { fetchedUrls.isNotEmpty() }) }
        assertTrue(result.isFailure)
        assertEquals(1, fetchedUrls.size)
    }

    @Test
    fun `a download cancelled before it starts makes no request at all`() {
        val (cache, configs, work) = dirs()
        val repo = CommunityRepository(cache, configs, work,
            fetchText = { null },
            fetchFile = { url, _, _, _ ->
                fetchedUrls += url
                Result.failure(IOException("cancelled"))
            }) { now }
        assertTrue(aGame().let { repo.download(it, autoRoute(it), {}, { true }) }.isFailure)
        assertTrue(fetchedUrls.isEmpty())
    }

    @Test
    fun `a picked route is the only url tried - no fallback`() {
        val (cache, configs, work) = dirs()
        val repo = CommunityRepository(cache, configs, work,
            fetchText = { null },
            fetchFile = { url, _, _, _ ->
                fetchedUrls += url
                Result.failure(IOException("HTTP 403"))
            }) { now }
        val game = aGame()
        val direct = CommunityPackages.routes(game.download).first { it.id == CommunityPackages.DIRECT_ROUTE_ID }
        val result = repo.download(game, direct, {}, { false })
        assertTrue(result.isFailure)
        // 选了具体线路就只走它:失败即答案,不自动换线(玩家自己再选)
        assertEquals(listOf("https://direct.test/$tid.zip"), fetchedUrls)
    }

    @Test
    fun `a picked proxy route goes to that proxy only`() {
        val (cache, configs, work) = dirs()
        val repo = CommunityRepository(cache, configs, work,
            fetchText = { null },
            fetchFile = { url, dest, _, _ ->
                fetchedUrls += url
                dest.parentFile?.mkdirs(); dest.writeBytes(aPackage()); Result.success(dest)
            }) { now }
        val game = aGame()
        val llkk = CommunityPackages.routes(game.download).first { it.id == "LLKK" }
        val result = repo.download(game, llkk, {}, { false })
        assertTrue(result.isSuccess)
        assertEquals(listOf("https://gh.llkk.cc/https://direct.test/$tid.zip"), fetchedUrls)
    }

    // ---- the import ----

    @Test
    fun `a sound package parks as the community config`() {
        val repo = repository(fetchText = { null })
        val (cache, configs, work) = dirs()
        aGame().let { repo.download(it, autoRoute(it), {}, { false }) }
        val outcome = repo.import(tid, replace = false)
        assertTrue(outcome is CommunityRepository.Imported.Parked)
        assertEquals("$tid--community", (outcome as CommunityRepository.Imported.Parked).folder)
        assertTrue(File(configs, "$tid--community/manifest.json").isFile)
        assertTrue(tid in repo.installedTids())
        // 暂存清干净了
        assertFalse(File(work, "$tid.zip").exists())
    }

    @Test
    fun `the same content twice is a same, not a second folder`() {
        val repo = repository(fetchText = { null })
        aGame().let { repo.download(it, autoRoute(it), {}, { false }) }
        assertTrue(repo.import(tid, replace = false) is CommunityRepository.Imported.Parked)
        aGame().let { repo.download(it, autoRoute(it), {}, { false }) }
        val outcome = repo.import(tid, replace = false)
        assertTrue(outcome is CommunityRepository.Imported.Same)
        assertEquals(1, Configs.list(dirs().second, tid).size)
    }

    @Test
    fun `a taken slot is a conflict until the player says replace`() {
        val repo = repository(fetchText = { null })
        aGame().let { repo.download(it, autoRoute(it), {}, { false }) }
        assertTrue(repo.import(tid, replace = false) is CommunityRepository.Imported.Parked)
        val configs = dirs().second
        val work = dirs().third
        // 第二份内容不同（修的档案不一样）：同槽 → conflict；说替换才落
        val files = mapOf("profile/$tid/game.tsv" to "g2\n")
        val entries = JSONObject()
        for ((rel, body) in files) entries.put(rel, sha256(body))
        val man = JSONObject()
            .put("schema", "nx2a.config.v2").put("game", tid)
            .put("title", "Brotato fixed again").put("description", "")
            .put("files", entries).put("base_refs", JSONObject())
        val other = java.io.ByteArrayOutputStream()
        ZipOutputStream(other).use { zf ->
            zf.putNextEntry(ZipEntry("manifest.json")); zf.write(man.toString().toByteArray()); zf.closeEntry()
            for ((rel, body) in files) {
                zf.putNextEntry(ZipEntry(rel)); zf.write(body.toByteArray()); zf.closeEntry()
            }
        }
        File(work, "$tid.zip").apply { parentFile?.mkdirs(); writeBytes(other.toByteArray()) }
        val conflict = repo.import(tid, replace = false)
        assertTrue(conflict is CommunityRepository.Imported.Conflict)
        // 取消：旧配置原样
        assertEquals("Brotato fixed", Configs.list(configs, tid).single().title)
        File(work, "$tid.zip").apply { parentFile?.mkdirs(); writeBytes(other.toByteArray()) }
        val replaced = repo.import(tid, replace = true)
        assertTrue(replaced is CommunityRepository.Imported.Parked)
        assertEquals("Brotato fixed again", Configs.list(configs, tid).single().title)
        assertEquals(1, Configs.list(configs, tid).size)
    }

    @Test
    fun `a package hitting a red line is rejected and nothing lands`() {
        val (cache, configs, work) = dirs()
        work.mkdirs()
        // 带密钥的包
        val files = mapOf("profile/$tid/game.tsv" to "g\n")
        val entries = JSONObject()
        for ((rel, body) in files) entries.put(rel, sha256(body))
        val man = JSONObject()
            .put("schema", "nx2a.config.v2").put("game", tid)
            .put("files", entries).put("base_refs", JSONObject())
        File(work, "$tid.zip").let { zip ->
            ZipOutputStream(zip.outputStream()).use { zf ->
                zf.putNextEntry(ZipEntry("manifest.json")); zf.write(man.toString().toByteArray()); zf.closeEntry()
                for ((rel, body) in files) {
                    zf.putNextEntry(ZipEntry(rel)); zf.write(body.toByteArray()); zf.closeEntry()
                }
                zf.putNextEntry(ZipEntry("profile/$tid/prod.keys")); zf.write("k".toByteArray()); zf.closeEntry()
            }
        }
        val repo = repository(fetchText = { null })
        val outcome = repo.import(tid, replace = false)
        assertTrue(outcome is CommunityRepository.Imported.Rejected)
        assertTrue((outcome as CommunityRepository.Imported.Rejected).reason.startsWith("forbidden_name:"))
        assertTrue(Configs.list(configs, tid).isEmpty())
        assertFalse(File(work, "$tid.zip").exists())   // 拒了的包也清走
    }
}
