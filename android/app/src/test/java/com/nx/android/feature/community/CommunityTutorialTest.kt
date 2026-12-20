package com.nx.android.feature.community

import com.nx.android.R
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The tutorial's content is data: the chapters' order, their titles and paragraphs, the links, and
 * which chapter each entry point opens at. The words themselves live in the string resources.
 */
class CommunityTutorialTest {

    @Test
    fun `the chapters are use, import, export, upload - in that order`() {
        assertEquals(
            listOf(
                TutorialSection.USE,
                TutorialSection.IMPORT,
                TutorialSection.EXPORT,
                TutorialSection.UPLOAD,
            ),
            TutorialSection.entries.toList(),
        )
    }

    @Test
    fun `every chapter has a title and at least one paragraph`() {
        for (section in TutorialSection.entries) {
            assertTrue("$section title", section.title != 0)
            assertTrue("$section paragraphs", section.paragraphs.isNotEmpty())
            assertTrue("$section paragraphs are resources", section.paragraphs.all { it != 0 })
        }
    }

    @Test
    fun `only the sharing chapter carries links, and they point at the site and the repository`() {
        for (section in TutorialSection.entries) {
            if (section != TutorialSection.UPLOAD) {
                assertTrue("$section links", section.links.isEmpty())
            }
        }
        val urls = TutorialSection.UPLOAD.links.map { it.url }
        assertEquals(
            listOf(
                "https://zfitness.github.io/nx2a-config-packages/",
                "https://github.com/zFitness/nx2a-config-packages",
            ),
            urls,
        )
        assertTrue(TutorialSection.UPLOAD.links.all { it.label != 0 })
    }

    @Test
    fun `the chapter titles and paragraphs are distinct resources`() {
        val all = TutorialSection.entries.flatMap { listOf(it.title) + it.paragraphs }
        assertEquals(all.size, all.toSet().size)
    }

    @Test
    fun `every entry point opens at a chapter`() {
        for (anchor in TutorialAnchor.entries) {
            assertTrue(anchor.section in TutorialSection.entries)
        }
    }

    @Test
    fun `the page top and the settings link open at the first chapter`() {
        assertEquals(TutorialSection.USE, TutorialAnchor.TOP.section)
        assertEquals(TutorialSection.USE, TutorialAnchor.SETTINGS.section)
    }

    @Test
    fun `the cards' entries open at the sharing chapter`() {
        assertEquals(TutorialSection.UPLOAD, TutorialAnchor.AI_FIX.section)
        assertEquals(TutorialSection.UPLOAD, TutorialAnchor.UPLOAD.section)
    }

    @Test
    fun `the sharing chapter's paragraphs tell the ai-fix story`() {
        // AI_FIX 锚到 UPLOAD 章:ai-fix 的说明必须真的在这一章里
        assertTrue(R.string.tutorial_upload_p1 in TutorialSection.UPLOAD.paragraphs)
    }
}
