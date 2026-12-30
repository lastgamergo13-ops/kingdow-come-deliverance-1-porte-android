package com.nx.android.feature.settings

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import com.nx.android.core.ui.components.ActionRow
import com.nx.android.core.ui.components.ChoiceRow
import com.nx.android.core.ui.components.NoteRow
import com.nx.android.data.PrefsStore
import com.nx.android.data.playback.Experimental

@Composable
fun ExperimentalSection() {
    val context = LocalContext.current
    val prefs = remember { PrefsStore(context) }
    var tick by remember { mutableStateOf(0) }

    NoteRow("Valem para todos os jogos, a partir do próximo início. Em \"Padrão\", nada muda.")
    for (o in Experimental.OPTIONS) {
        val saved = remember(tick) { prefs.str(Experimental.prefKey(o)) }
        val i = o.values.indexOfFirst { it.first == saved }.coerceAtLeast(0)
        fun move(step: Int) {
            val next = o.values[(i + step + o.values.size) % o.values.size].first
            prefs.put(Experimental.prefKey(o), next)
            tick++
        }
        ChoiceRow(title = o.title, value = o.values[i].second, note = o.note, onPrev = { move(-1) }, onNext = { move(1) })
    }
    ActionRow(title = "Restaurar padrões", label = "Restaurar") {
        for (o in Experimental.OPTIONS) prefs.put(Experimental.prefKey(o), "")
        tick++
    }
}
