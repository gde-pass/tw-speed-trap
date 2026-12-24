package io.github.gdepass.twspeedtrap.service

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VoicePolicyTest {
    @Test
    fun `a camera alert pushes out a section summary`() {
        assertTrue(VoicePolicy.flushes(urgent = true, urgentInFlight = 0))
    }

    @Test
    fun `a second camera waits for the first to be told`() {
        // 171 cameras stand within 70 m of another one for the same traffic;
        // the second alert used to wipe the first, limit included.
        assertFalse(VoicePolicy.flushes(urgent = true, urgentInFlight = 1))
        assertFalse(VoicePolicy.flushes(urgent = true, urgentInFlight = 2))
    }

    @Test
    fun `everything one fix can bring is told`() {
        // Three cameras of one junction and a zone ahead, one after the other.
        for (alreadyInFlight in 1..VoicePolicy.MAX_CAMERAS_PER_FIX) {
            assertFalse("$alreadyInFlight erased", VoicePolicy.flushes(urgent = true, urgentInFlight = alreadyInFlight))
        }
    }

    @Test
    fun `a pile-up starts over with the newest`() {
        assertTrue(VoicePolicy.flushes(urgent = true, urgentInFlight = VoicePolicy.MAX_URGENT_IN_FLIGHT))
    }

    @Test
    fun `nothing else ever interrupts`() {
        for (inFlight in 0..5) assertFalse(VoicePolicy.flushes(urgent = false, urgentInFlight = inFlight))
    }

    @Test
    fun `binding is retried for the whole ride, ever less often`() {
        assertEquals("a dead engine is replaced at once", 0L, VoicePolicy.retryDelayMs(1))
        val delays = (1..50).map(VoicePolicy::retryDelayMs)
        assertEquals(delays.sorted(), delays)
        assertEquals("never slower than once a minute", 60_000L, delays.last())
        assertTrue("a broken engine must not be rebound in a tight loop", delays[1] >= 5_000L)
    }

    @Test
    fun `a slow phone gets more time to bind, within reason`() {
        assertEquals(10_000L, VoicePolicy.bindTimeoutMs(0))
        assertTrue(VoicePolicy.bindTimeoutMs(1) > VoicePolicy.bindTimeoutMs(0))
        assertEquals(40_000L, VoicePolicy.bindTimeoutMs(99))
    }
}
