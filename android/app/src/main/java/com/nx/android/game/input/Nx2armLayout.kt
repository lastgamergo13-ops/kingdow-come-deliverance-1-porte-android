package com.nx.android.game.input

/** Layout padrão do nx2arm (nxnative/dm/android/overlay_default.tsv): âncora, x, y, largura, altura em alturas da janela */
internal object Nx2armLayout {
    private val PHONE = mapOf(
        "stick_l" to floatArrayOf(0f, 0.3155f, 0.6359f, 0.3883f, 0.3883f),
        "stick_r" to floatArrayOf(1f, -0.7282f, 0.7816f, 0.3398f, 0.3398f),
        "dpad" to floatArrayOf(0f, 0.7087f, 0.7913f, 0.3544f, 0.3544f),
        "a" to floatArrayOf(1f, -0.2209f, 0.6505f, 0.1456f, 0.1456f),
        "b" to floatArrayOf(1f, -0.3519f, 0.7816f, 0.1456f, 0.1456f),
        "x" to floatArrayOf(1f, -0.3519f, 0.5194f, 0.1456f, 0.1456f),
        "y" to floatArrayOf(1f, -0.4830f, 0.6505f, 0.1456f, 0.1456f),
        "l" to floatArrayOf(0f, 0.4223f, 0.3131f, 0.2621f, 0.1214f),
        "zl" to floatArrayOf(0f, 0.1553f, 0.3131f, 0.2330f, 0.1214f),
        "r" to floatArrayOf(1f, -0.4223f, 0.3131f, 0.2621f, 0.1214f),
        "zr" to floatArrayOf(1f, -0.1553f, 0.3131f, 0.2330f, 0.1214f),
        "minus" to floatArrayOf(0f, 0.7330f, 0.0728f, 0.0971f, 0.0971f),
        "plus" to floatArrayOf(1f, -0.7330f, 0.0728f, 0.0971f, 0.0971f),
        "ls" to floatArrayOf(0f, 0.6117f, 0.4854f, 0.1068f, 0.1068f),
        "rs" to floatArrayOf(1f, -0.6117f, 0.4854f, 0.1068f, 0.1068f),
        "menu" to floatArrayOf(0.5f, -0.0012f, 0.0485f, 0.1553f, 0.0874f),
    )
    private val TABLET = mapOf(
        "stick_l" to floatArrayOf(0f, 0.2105f, 0.5789f, 0.2421f, 0.2421f),
        "stick_r" to floatArrayOf(1f, -0.4342f, 0.7632f, 0.2211f, 0.2211f),
        "dpad" to floatArrayOf(0f, 0.4342f, 0.7632f, 0.2263f, 0.2263f),
        "a" to floatArrayOf(1f, -0.1421f, 0.5658f, 0.0895f, 0.0895f),
        "b" to floatArrayOf(1f, -0.2237f, 0.6474f, 0.0895f, 0.0895f),
        "x" to floatArrayOf(1f, -0.2237f, 0.4842f, 0.0895f, 0.0895f),
        "y" to floatArrayOf(1f, -0.3053f, 0.5658f, 0.0895f, 0.0895f),
        "l" to floatArrayOf(0f, 0.2737f, 0.3658f, 0.1684f, 0.0737f),
        "zl" to floatArrayOf(0f, 0.1053f, 0.3658f, 0.1474f, 0.0737f),
        "r" to floatArrayOf(1f, -0.2737f, 0.3658f, 0.1684f, 0.0737f),
        "zr" to floatArrayOf(1f, -0.1053f, 0.3658f, 0.1474f, 0.0737f),
        "minus" to floatArrayOf(0f, 0.0842f, 0.2632f, 0.0632f, 0.0632f),
        "plus" to floatArrayOf(1f, -0.0842f, 0.2632f, 0.0632f, 0.0632f),
        "ls" to floatArrayOf(0f, 0.3974f, 0.5079f, 0.0684f, 0.0684f),
        "rs" to floatArrayOf(1f, -0.3974f, 0.5079f, 0.0684f, 0.0684f),
        "menu" to floatArrayOf(0.5f, 0.0000f, 0.0368f, 0.1000f, 0.0579f),
    )

    fun apply(l: PadLayout): PadLayout {
        val aspect = l.w / l.h
        val table = if (aspect >= 1.9f) PHONE else TABLET
        return l.copy(controls = l.controls.map { c ->
            val v = table[c.name.lowercase()] ?: return@map c
            val hw = v[3] / 2f * l.scale
            val hh = v[4] / 2f * l.scale
            c.copy(cx = v[0] * aspect + v[1], cy = v[2], hw = hw, hh = hh, r = minOf(hw, hh), s = 1f, hidden = false)
        })
    }
}
