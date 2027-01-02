package com.nx.android.feature.gamedetail

import com.nx.android.core.ui.components.QuietButton
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.nx.android.R
import com.nx.android.core.ui.LocalAppLocale
import com.nx.android.data.AppLocale
import com.nx.android.data.playback.GameTuning
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

private data class PresetRow(val preset: GameTuning.Preset, val label: Int, val note: Int)

private val PRESET_ROWS = listOf(
    PresetRow(GameTuning.Preset.DEFAULT, R.string.tune_preset_default, R.string.tune_preset_default_note),
    PresetRow(GameTuning.Preset.LIGHT, R.string.tune_preset_light, R.string.tune_preset_light_note),
    PresetRow(GameTuning.Preset.PERFORMANCE, R.string.tune_preset_performance, R.string.tune_preset_performance_note),
    PresetRow(GameTuning.Preset.MINIMUM, R.string.tune_preset_minimum, R.string.tune_preset_minimum_note),
)

private fun modErrorText(locale: AppLocale, e: Throwable): String = when (e) {
    is GameTuning.ModError -> when (e.code) {
        "empty" -> locale.str(R.string.tune_mod_bad_zip)
        "unsafe" -> locale.str(R.string.tune_mod_unsafe, e.arg)
        "too_big" -> locale.str(R.string.tune_mod_too_big)
        "open" -> locale.str(R.string.tune_mod_open)
        else -> e.code
    }
    else -> e.message ?: e.javaClass.simpleName
}

private fun presetErrorText(locale: AppLocale, e: Throwable): String =
    if (e.message == "user.cfg") locale.str(R.string.tune_no_cfg) else e.message ?: e.javaClass.simpleName

/**
 * The game's mods and performance: a preset for the game's settings and the mods installed from a zip (a
 * translation is a mod). Everything takes effect the next time the game starts.
 */
@Composable
internal fun GameTuningDialog(pack: File, romfsAt: String, titleId: String?, onDismiss: () -> Unit) {
    // os presets são do motor do Kingdom Come: só aparecem nele
    val isKcd = titleId?.uppercase() in setOf("010021601C496000", "0100650018FE0000")
    val locale = LocalAppLocale.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var tick by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    val preset = remember(tick) { GameTuning.preset(pack, romfsAt) }
    val mods = remember(tick) { GameTuning.mods(pack) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            busy = true
            message = null
            scope.launch {
                val r = withContext(Dispatchers.IO) { GameTuning.installMod(context, pack, uri) }
                busy = false
                tick++
                message = r.fold(
                    onSuccess = { locale.str(R.string.tune_mod_installed, it.first, it.second) },
                    onFailure = { locale.str(R.string.tune_mod_failed, modErrorText(locale, it)) },
                )
            }
        }
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(locale.str(R.string.tune_menu)) },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (isKcd) {
                    Text(locale.str(R.string.tune_perf_title), style = MaterialTheme.typography.titleSmall)
                    Text(
                        locale.str(R.string.tune_perf_hint),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    for (row in PRESET_ROWS) {
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .clickable(enabled = !busy) {
                                    scope.launch {
                                        val r = withContext(Dispatchers.IO) { GameTuning.applyPreset(pack, romfsAt, row.preset) }
                                        tick++
                                        message = r.fold(
                                            onSuccess = { locale.str(R.string.tune_preset_applied) },
                                            onFailure = { locale.str(R.string.tune_preset_failed, presetErrorText(locale, it)) },
                                        )
                                    }
                                }
                                .padding(vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(selected = preset == row.preset, onClick = null)
                            Spacer(Modifier.width(8.dp))
                            Column {
                                Text(locale.str(row.label), style = MaterialTheme.typography.bodyMedium)
                                Text(
                                    locale.str(row.note),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                    }

                    Spacer(Modifier.padding(top = 8.dp))
                }

                if (isKcd) {
                    val fixOn = remember(tick) { GameTuning.ghostFix(pack, romfsAt) }
                    TextButton(enabled = !busy, onClick = {
                        GameTuning.setGhostFix(pack, romfsAt, !fixOn).onFailure { message = it.message }
                        tick++
                    }) { Text(if (fixOn) "Correção de rastros e sombras: LIGADA" else "Correção de rastros e sombras: desligada") }
                }

                if (isKcd) {
                    val ramOn = remember(tick) { GameTuning.ramExtra(pack, romfsAt) }
                    TextButton(enabled = !busy, onClick = {
                        GameTuning.setRamExtra(pack, romfsAt, !ramOn).onFailure { message = it.message }
                        tick++
                    }) { Text(if (ramOn) "Economia extra de RAM: LIGADA" else "Economia extra de RAM: desligada") }
                }

                Text(locale.str(R.string.tune_mods_title), style = MaterialTheme.typography.titleSmall)
                Text(
                    locale.str(R.string.tune_mods_hint),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (mods.isEmpty()) {
                    Text(locale.str(R.string.tune_mods_empty), style = MaterialTheme.typography.bodyMedium)
                }
                for (m in mods) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(m.name, style = MaterialTheme.typography.bodyMedium)
                            Text(
                                "${m.sizeBytes / 1048576} MB",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        Switch(
                            checked = m.enabled,
                            onCheckedChange = { on ->
                                scope.launch {
                                    withContext(Dispatchers.IO) { GameTuning.setEnabled(pack, m.name, on) }
                                    tick++
                                }
                            },
                        )
                        TextButton(
                            enabled = !busy,
                            onClick = {
                                scope.launch {
                                    withContext(Dispatchers.IO) { GameTuning.remove(pack, m.name) }
                                    tick++
                                    message = locale.str(R.string.tune_mod_removed)
                                }
                            },
                        ) { Text(locale.str(R.string.tune_mod_remove)) }
                    }
                }
                TextButton(enabled = !busy, onClick = { picker.launch(arrayOf("*/*")) }) {
                    Text(locale.str(if (busy) R.string.tune_mod_installing else R.string.tune_mod_install))
                }
                message?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            }
        },
        confirmButton = {
            TextButton(enabled = !busy, onClick = onDismiss) { Text(locale.str(R.string.common_close)) }
        },
    )
}

/** Botões de mods na página do jogo, logo abaixo dos saves: instalar direto ou abrir a lista */
@Composable
internal fun ModButtons(pack: File, onToast: (String) -> Unit, onManage: () -> Unit) {
    val locale = LocalAppLocale.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            busy = true
            scope.launch {
                val r = withContext(Dispatchers.IO) { GameTuning.installMod(context, pack, uri) }
                busy = false
                onToast(r.fold(
                    onSuccess = { locale.str(R.string.tune_mod_installed, it.first, it.second) },
                    onFailure = { locale.str(R.string.tune_mod_failed, modErrorText(locale, it)) },
                ))
            }
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
        QuietButton(locale.str(if (busy) R.string.tune_mod_installing else R.string.tune_mod_install),
            onClick = { picker.launch(arrayOf("*/*")) }, modifier = Modifier.weight(1f), enabled = !busy)
        QuietButton(locale.str(R.string.tune_mods_title), onClick = onManage, modifier = Modifier.weight(1f), enabled = !busy)
    }
}
