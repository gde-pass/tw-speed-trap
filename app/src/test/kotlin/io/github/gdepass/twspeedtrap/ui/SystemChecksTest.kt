package io.github.gdepass.twspeedtrap.ui

import android.Manifest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SystemChecksTest {
    private val allSet =
        SystemChecks(
            fineGranted = true,
            coarseGranted = true,
            backgroundGranted = true,
            notificationsGranted = true,
            batteryExempt = true,
            locationEnabled = true,
        )

    @Test
    fun `nothing missing shows no card`() {
        assertNull(allSet.nextCard(emptySet()))
    }

    @Test
    fun `location comes before everything`() {
        val fresh = SystemChecks(false, false, false, false, false, false)
        assertEquals(SetupCard.LOCATION, fresh.nextCard(emptySet()))
        assertEquals(SetupCard.LOCATION_OFF, allSet.copy(locationEnabled = false).nextCard(emptySet()))
    }

    @Test
    fun `a refused optional permission makes way for the battery exemption`() {
        val checks = allSet.copy(backgroundGranted = false, batteryExempt = false)
        assertEquals(SetupCard.BACKGROUND, checks.nextCard(emptySet()))
        val refused = setOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
        assertEquals(SetupCard.BATTERY, checks.nextCard(refused))
        // and is offered again once nothing else is left
        assertEquals(SetupCard.BACKGROUND, checks.copy(batteryExempt = true).nextCard(refused))
    }
}
