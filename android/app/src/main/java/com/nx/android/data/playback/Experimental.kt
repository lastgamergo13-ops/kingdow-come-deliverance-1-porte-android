package com.nx.android.data.playback

import com.nx.android.data.PrefsStore
import java.io.File

/**
 * Opções experimentais universais (menu Sistema). Valem para qualquer jogo e não tocam nos ajustes por jogo.
 * O valor anterior de cada linha do env.txt fica em experimental.bak e volta no próximo início.
 */
internal object Experimental {
    class Option(val key: String, val title: String, val note: String, val values: List<Pair<String, String>>)

    private val ON_OFF = listOf("" to "Padrão", "1" to "Ligado", "0" to "Desligado")

    val OPTIONS = listOf(
        Option("DM_RENDER_SCALE", "Escala de renderização", "Menor: mais leve e menos nítido",
            listOf("" to "Padrão", "0.85" to "85%", "0.75" to "75%", "0.5" to "50%")),
        Option("DM_VK_SR", "Super resolução", "Amplia a imagem com mais nitidez (SGSR)", listOf("" to "Desligada", "1" to "Ligada")),
        Option("DM_VK_SR_SHARP", "Nitidez da super resolução", "Só com a super resolução ligada",
            listOf("" to "50%", "0" to "0%", "25" to "25%", "75" to "75%", "100" to "100%")),
        Option("DM_VK_OCCLUSION", "Consultas de oclusão", "Deixa o jogo descartar o que está escondido; se falhar a imagem, desligue",
            listOf("" to "Desligadas", "1" to "Ligadas")),
        Option("DM_MENU_AUTOHIDE", "Esconder botão de menu", "Some após 4 s sem toque e continua no mesmo lugar",
            listOf("" to "Desligado", "1" to "Ligado")),
        Option("DM_GPU_TURBO", "GPU sempre no máximo", "Desligar reduz calor e bateria; compare o FPS",
            listOf("" to "Padrão", "0" to "Desligado")),
        Option("DM_VK_ASYNC_PIPE", "Shaders assíncronos", "Menos engasgos; pode falhar a imagem por instantes", ON_OFF),
        Option("DM_VK_MT_REPLAY", "Renderizar em outra thread", "Teste de desempenho", ON_OFF),
        Option("DM_VK_NOCULL", "Descarte de faces", "Diagnóstico gráfico", listOf("" to "Padrão", "1" to "Desligado")),
        Option("DM_VK_PRETRANSFORM", "Pré-rotação da tela", "Diagnóstico gráfico", listOf("" to "Padrão", "0" to "Desligado")),
        Option("DM_VK_NAN_SANITIZE", "Filtro de NaN/Inf", "Diagnóstico gráfico", ON_OFF),
        Option("DM_VK_ZEROCOPY_LAZY", "Economia de RAM: reservar sob demanda", "Só prende memória gráfica quando a GPU usar; pode engasgar",
            listOf("" to "Padrão", "2" to "Ligado")),
        Option("DM_VK_ZC_CHUNK_MB", "Economia de RAM: blocos menores", "Use junto da opção acima; se a imagem falhar, volte ao padrão",
            listOf("" to "Padrão", "64" to "64 MB")),
        Option("DM_VK_MEMLOG", "Registro de memória", "Tempo de jogo e uso de RAM no log a cada 5 s", listOf("" to "Ligado", "0" to "Desligado")),
        Option("DM_VK_NOPREWARM", "Preparo antecipado de shaders", "Desligar pode poupar RAM, com mais engasgos", listOf("" to "Ligado", "1" to "Desligado")),
    )

    fun prefKey(o: Option) = "exp_" + o.key

    private fun current(pack: File, key: String): String? =
        runCatching { File(pack, "env.txt").readLines().firstOrNull { it.startsWith("$key=") }?.substringAfter('=') }.getOrNull()

    /** Desfaz o que a execução anterior escreveu; chamar antes dos padrões do jogo */
    fun restore(pack: File) {
        val bak = File(pack, "experimental.bak")
        if (!bak.isFile || !File(pack, "env.txt").isFile) return
        for (l in bak.readLines()) {
            if (l.isBlank()) continue
            PackEnvStore.setEnvRow(pack, l.substringBefore('='), if ('=' in l) l.substringAfter('=') else null)
        }
        bak.delete()
    }

    /** Aplica as escolhas do jogador; chamar depois dos padrões do jogo */
    fun apply(prefs: PrefsStore, pack: File) {
        if (!File(pack, "env.txt").isFile) return
        val chosen = OPTIONS.mapNotNull { o ->
            val v = prefs.str(prefKey(o))
            if (v.isEmpty()) null else o.key to v
        }
        if (chosen.isEmpty()) return
        File(pack, "experimental.bak").writeText(chosen.joinToString("\n") { (k, _) -> current(pack, k)?.let { "$k=$it" } ?: k })
        for ((k, v) in chosen) PackEnvStore.setEnvRow(pack, k, v)
    }
}
