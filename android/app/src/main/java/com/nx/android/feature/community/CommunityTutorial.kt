package com.nx.android.feature.community

import androidx.annotation.StringRes
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import android.content.Intent
import android.net.Uri
import com.nx.android.R
import com.nx.android.core.ui.theme.NxPalette

/**
 * The community tutorial: one full-screen dialog that says how the configs are used, imported,
 * exported and shared.
 *
 * The content is data (the sections below) so the structure is testable on the JVM; every sentence
 * describes something the code actually does (the community page, Configs, ConfigImporter, the
 * build-cores page, the publish site's contribution flow). A link opens the browser, the same way
 * the pages have always opened the publish site.
 */

/** One tappable link at a chapter's end (the publish site, the repository) */
data class TutorialLink(@StringRes val label: Int, val url: String)

/** One chapter: a title and its paragraphs (string resources), plus the links it ends with */
enum class TutorialSection(
    @StringRes val title: Int,
    val paragraphs: List<Int>,
    val links: List<TutorialLink> = emptyList(),
) {
    USE(
        R.string.tutorial_use_title,
        listOf(R.string.tutorial_use_p1, R.string.tutorial_use_p2, R.string.tutorial_use_p3),
    ),
    IMPORT(
        R.string.tutorial_import_title,
        listOf(R.string.tutorial_import_p1, R.string.tutorial_import_p2, R.string.tutorial_import_p3),
    ),
    EXPORT(
        R.string.tutorial_export_title,
        listOf(R.string.tutorial_export_p1, R.string.tutorial_export_p2),
    ),
    UPLOAD(
        R.string.tutorial_upload_title,
        listOf(R.string.tutorial_upload_p1, R.string.tutorial_upload_p2, R.string.tutorial_upload_p3),
        links = listOf(
            TutorialLink(R.string.tutorial_link_site, "https://zfitness.github.io/nx2a-config-packages/"),
            TutorialLink(R.string.tutorial_link_repo, "https://github.com/zFitness/nx2a-config-packages"),
        ),
    ),
}

/** Where the tutorial was opened from: it decides which chapter the dialog scrolls to */
enum class TutorialAnchor(val section: TutorialSection) {
    /** The community page's own "?" button: the whole tutorial, from the top */
    TOP(TutorialSection.USE),

    /** A card's "About AI fixes": the sharing chapter carries the ai-fix story */
    AI_FIX(TutorialSection.UPLOAD),

    /** A card's "Share your fix" */
    UPLOAD(TutorialSection.UPLOAD),

    /** Settings → Build cores' quiet link */
    SETTINGS(TutorialSection.USE),
}

/**
 * The tutorial, full-screen over whatever opened it (the community tab or the settings page).
 * [anchor] picks the chapter it opens at.
 */
@Composable
fun CommunityTutorialDialog(anchor: TutorialAnchor, onClose: () -> Unit) {
    val context = LocalContext.current
    Dialog(
        onDismissRequest = onClose,
        // 全屏:平台默认宽度会把窗口钳窄,这里要的是盖住整页
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(Modifier.fillMaxSize(), color = NxPalette.Background) {
            Column(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 14.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        stringResource(R.string.tutorial_title),
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = onClose) {
                        Icon(
                            Icons.Filled.Close,
                            stringResource(R.string.tutorial_close),
                            Modifier.size(20.dp),
                            tint = MaterialTheme.colorScheme.onBackground,
                        )
                    }
                }
                val listState = rememberLazyListState()
                LaunchedEffect(anchor) { listState.scrollToItem(anchor.section.ordinal) }
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(18.dp),
                ) {
                    items(TutorialSection.entries, key = { it.name }) { section ->
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(
                                stringResource(section.title),
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold,
                                color = NxPalette.Cream,
                            )
                            for (paragraph in section.paragraphs) {
                                Text(
                                    stringResource(paragraph),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    lineHeight = 20.sp,
                                )
                            }
                            for (link in section.links) {
                                Text(
                                    stringResource(link.label),
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.primary,
                                    fontWeight = FontWeight.Medium,
                                    modifier = Modifier
                                        .clickable {
                                            runCatching {
                                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link.url)))
                                            }
                                        }
                                        .padding(vertical = 4.dp),
                                )
                            }
                        }
                    }
                    item { Spacer(Modifier.height(8.dp)) }
                }
            }
        }
    }
}
