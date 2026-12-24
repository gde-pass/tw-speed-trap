package io.github.gdepass.twspeedtrap.service

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceBacklogTest {
    private val backlog = VoiceBacklog()

    private fun camera(
        text: String = "camera",
        sinceMs: Long = 0L,
    ) = VoiceBacklog.Item(text, chime = true, urgent = true, sinceMs = sinceMs)

    private fun summary(sinceMs: Long = 0L) =
        VoiceBacklog.Item("average", chime = false, urgent = false, sinceMs = sinceMs)

    @Test
    fun `an alert is chimed for once, however often binding fails`() {
        // A phone without any voice engine retries every minute for the whole
        // ride; the one alert it could not speak must not chime each time.
        backlog.add(camera())
        assertTrue(backlog.takeUnchimed(nowMs = 10))
        for (retry in 1..60) assertFalse("retry $retry", backlog.takeUnchimed(nowMs = 10 + retry * 60_000L))
    }

    @Test
    fun `no chime for a camera already behind`() {
        backlog.add(camera())
        assertFalse(backlog.takeUnchimed(nowMs = VoicePolicy.STALE_AFTER_MS + 1))
        assertTrue("and nothing left to say about it", backlog.isEmpty)
    }

    @Test
    fun `the next camera chimes again, a summary never does`() {
        backlog.add(camera("first"))
        assertTrue(backlog.takeUnchimed(nowMs = 0))
        backlog.add(summary(sinceMs = 1_000))
        assertFalse(backlog.takeUnchimed(nowMs = 1_000))
        backlog.add(camera("second", sinceMs = 2_000))
        assertTrue(backlog.takeUnchimed(nowMs = 2_000))
    }

    @Test
    fun `what is still fresh is told in order once the voice is back`() {
        backlog.add(camera("behind by now"))
        backlog.add(camera("ahead", sinceMs = 5_000))
        backlog.add(summary(sinceMs = 6_000))
        assertEquals(
            listOf("ahead", "average"),
            backlog.drain(nowMs = VoicePolicy.STALE_AFTER_MS + 1_000).map { it.text },
        )
        assertTrue(backlog.isEmpty)
    }

    @Test
    fun `an engine that refuses every sentence cannot keep an alert alive`() {
        backlog.add(camera())
        var told = 0
        for (nowMs in 0L..60_000L step 5_000L) {
            // Bound again, refused again: the same item goes back.
            backlog.drain(nowMs).forEach {
                told++
                backlog.add(it)
            }
        }
        assertEquals("tries at 0, 5 and 10 s, then the camera is behind", 3, told)
        assertTrue(backlog.isEmpty)
    }
}
