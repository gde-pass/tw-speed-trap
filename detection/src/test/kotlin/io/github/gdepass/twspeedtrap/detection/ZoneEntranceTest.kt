package io.github.gdepass.twspeedtrap.detection

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** What happens within a few seconds of the entry gantry of a straight 2 km northbound zone (limit 50). */
class ZoneEntranceTest {
    private val zoneM = 2000.0

    private fun gantry(
        role: String,
        northM: Double,
        eastM: Double = 0.0,
        bearing: Double = 0.0,
    ) = Camera(
        id = "sec-z-$role",
        lat = lat(northM),
        lon = lon(eastM),
        type = CameraType.SECTION,
        speedLimitKmh = 50,
        bearingDeg = bearing,
        city = "臺中市",
        description = "測試",
        sectionId = "z",
        sectionRole = role,
    )

    private fun lat(northM: Double) = 24.1 + northM / 110_540.0

    private fun lon(eastM: Double) = 120.65 + eastM / 101_600.0

    /** Rides one second at a time and collects what the tracker says. */
    private inner class Ride(
        entry: Camera = gantry("start", 0.0),
        private val speedless: Boolean = false,
    ) {
        val tracker = AverageSpeedTracker(listOf(entry, gantry("end", zoneM)), mapOf("z" to Section("z", 50, zoneM)))
        val events = mutableListOf<AlertEvent>()
        var north = -200.0
        var east = 0.0
        private var second = 0

        fun fix(
            speedMps: Double,
            heading: Double,
        ) {
            val fix =
                Fix(
                    lat = lat(north),
                    lon = lon(east),
                    speedMps = if (speedless) 0.0 else speedMps,
                    bearingDeg = heading.takeUnless { speedless },
                    accuracyM = 5.0,
                    timestampMs = second++ * 1000L,
                )
            events += tracker.onFix(fix).filterNot { it is AlertEvent.SectionAhead }
        }

        fun north(
            untilM: Double,
            kmh: Double,
            gap: ClosedFloatingPointRange<Double>? = null,
        ) {
            while (north < untilM) {
                if (gap == null || north !in gap) fix(kmh / 3.6, heading = 0.0) else second++
                north += kmh / 3.6
            }
        }

        val exits get() = events.filterIsInstance<AlertEvent.SectionExited>()
    }

    @Test
    fun `turning off just before the gantry is not the zone`() {
        // Into the entry ball, never through the gantry: the zone used to stay
        // on screen for up to a kilometre of another road, with a possible
        // over-pace warning, and hid every other zone meanwhile.
        for (turnAtM in listOf(-45.0, -35.0, -25.0)) {
            val ride = Ride()
            ride.north(turnAtM, kmh = 50.0)
            ride.north = turnAtM
            repeat(8) {
                ride.east += 50.0 / 3.6
                ride.fix(50.0 / 3.6, heading = 90.0)
            }
            assertTrue(ride.events.single() is AlertEvent.SectionEntered, "turn at $turnAtM m: ${ride.events}")
            assertFalse(ride.tracker.isActive, "turned off at $turnAtM m and still in the zone")
        }
    }

    @Test
    fun `a gantry a little off its road is still entered`() {
        // 40 m beside the road and tagged 50° off it: the rider leaves the ball
        // about level with the gantry's plane, which is no turn-off.
        for (kmh in listOf(40.0, 55.0)) {
            val ride = Ride(entry = gantry("start", 0.0, eastM = 40.0, bearing = 50.0))
            ride.north(zoneM + 100.0, kmh)
            assertEquals(1, ride.exits.size, "zone lost at $kmh km/h: ${ride.events}")
        }
    }

    @Test
    fun `a gap at the gantry counts as having crossed it`() {
        // A tunnel portal: the last fix is 40 m short of it, the next one deep inside the zone.
        val ride = Ride()
        ride.north(zoneM + 100.0, kmh = 50.0, gap = -30.0..500.0)
        assertTrue(ride.exits.single().averageKmh in 48..52, "true 50 km/h: ${ride.events}")
    }

    @Test
    fun `a phone that reports no speed still gets its average after a tunnel`() {
        // Half of the zone in the open, where such a phone's odometer stands still.
        val ride = Ride(speedless = true)
        ride.north(zoneM + 300.0, kmh = 55.0, gap = 1000.0..(zoneM + 100.0))
        assertTrue(ride.exits.single().averageKmh in 52..58, "true 55 km/h: ${ride.events}")
    }

    @Test
    fun `a red light in front of the gantry is not part of the enforced time`() {
        val ride = Ride()
        ride.north(-30.0, kmh = 72.0)
        ride.north = -30.0
        repeat(45) { ride.fix(0.0, heading = 0.0) }
        ride.north(zoneM + 100.0, kmh = 72.0)
        assertTrue(ride.exits.single().averageKmh in 70..74, "72 km/h between the gantries: ${ride.events}")
        assertTrue(ride.events.any { it is AlertEvent.SectionOverPace }, "72 on a 50 limit must warn before the exit")
        assertEquals(1, ride.events.count { it is AlertEvent.SectionEntered })
    }

    @Test
    fun `riding back out through the gantry ends the zone at once`() {
        val ride = Ride()
        ride.north(400.0, kmh = 50.0)
        assertTrue(ride.tracker.isActive)
        while (ride.north > -60.0) {
            ride.north -= 14.0
            ride.fix(14.0, heading = 180.0)
        }
        assertFalse(ride.tracker.isActive, "60 m short of the gantry, heading away from it")
    }
}
