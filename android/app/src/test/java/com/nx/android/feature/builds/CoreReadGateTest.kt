package com.nx.android.feature.builds

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 轻量重读的门：同一构建核心不重复 inspect（首轮与选择器重跑共用），换了核心才读；
 * 换目标文件（reset）后必读。重读本身不改核心，所以不会循环。
 */
class CoreReadGateTest {

    @Test
    fun `a fresh gate is due for anything, main included`() {
        val gate = CoreReadGate()
        assertTrue(gate.due(""))
    }

    @Test
    fun `the same core twice is not read twice`() {
        val gate = CoreReadGate()
        assertTrue(gate.due("edge"))
        assertFalse(gate.due("edge"))
        assertFalse(gate.due("edge"))
    }

    @Test
    fun `a changed core is due, and back again is due too`() {
        val gate = CoreReadGate()
        assertTrue(gate.due(""))
        assertTrue(gate.due("edge"))              // main → edge:重读
        assertTrue(gate.due("0100AAAA00000000--community"))   // edge → 社区配置:重读
        assertTrue(gate.due(""))                  // 配置被删回落 main:同样重读
        assertFalse(gate.due(""))                 // 又是同一个:不读
    }

    @Test
    fun `a reset gate is due again for the same core`() {
        val gate = CoreReadGate()
        assertTrue(gate.due("edge"))
        assertFalse(gate.due("edge"))
        gate.reset()   // 换了目标文件:同一核心也要重读
        assertTrue(gate.due("edge"))
    }
}
