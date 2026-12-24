package io.github.gdepass.twspeedtrap.detection

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

/** Average-speed zones on roads like 北宜 and 台2, where the road is not the straight line between the gantries. */
class WindingZoneTest {
    private val entryLat = 24.10000
    private val lon = 120.65000
    private val degPerMeter = 1.0 / 110_540.0

    private fun gantry(
        role: String,
        northM: Double,
        eastM: Double,
        bearing: Double,
    ) = Camera(
        id = "sec-w-$role",
        lat = entryLat + northM * degPerMeter,
        lon = lon + eastM / 101_560.0,
        type = CameraType.SECTION,
        speedLimitKmh = 40,
        bearingDeg = bearing,
        city = "新北市",
        description = "測試",
        sectionId = "w",
        sectionRole = role,
    )

    /** Corners of a road in metres east/north of the entry gantry, which it crosses northbound. */
    private class Road(
        vararg val corners: Pair<Double, Double>,
    ) {
        private val legs = corners.toList().zipWithNext()
        private val lengths = legs.map { (a, b) -> kotlin.math.hypot(b.first - a.first, b.second - a.second) }
        val totalM = lengths.sum()

        /** Position and heading after [roadM] metres of road. */
        fun at(roadM: Double): Triple<Double, Double, Double> {
            var left = roadM
            for ((i, leg) in legs.withIndex()) {
                if (left <= lengths[i] || i == legs.lastIndex) {
                    val (a, b) = leg
                    val t = left / lengths[i]
                    val heading = Math.toDegrees(kotlin.math.atan2(b.first - a.first, b.second - a.second))
                    return Triple(
                        a.first + (b.first - a.first) * t,
                        a.second + (b.second - a.second) * t,
                        (heading + 360.0) % 360.0,
                    )
                }
                left -= lengths[i]
            }
            error("unreachable")
        }
    }

    private fun windingTracker(
        road: Road,
        startM: Double,
        exitBearing: Double,
    ): AverageSpeedTracker {
        val zoneM = road.totalM - startM - 200.0
        val (exitEast, exitNorth, _) = road.at(road.totalM - 200.0)
        return AverageSpeedTracker(
            listOf(gantry("start", 0.0, 0.0, 0.0), gantry("end", exitNorth, exitEast, exitBearing)),
            mapOf("w" to Section("w", 40, zoneM)),
        )
    }

    /** Rides [road] at constant speed, one fix a second; fixes whose road position is in [gap] are lost. */
    private fun ride(
        road: Road,
        speedKmh: Double,
        gap: ClosedFloatingPointRange<Double> = -2.0..-1.0,
    ): List<Fix> =
        generateSequence(0.0) { it + speedKmh / 3.6 }
            .takeWhile { it < road.totalM }
            .mapIndexedNotNull { second, roadM ->
                val (east, north, heading) = road.at(roadM)
                Fix(
                    lat = entryLat + north * degPerMeter,
                    lon = lon + east / 101_560.0,
                    speedMps = speedKmh / 3.6,
                    bearingDeg = heading,
                    accuracyM = 5.0,
                    timestampMs = second * 1000L,
                ).takeIf { roadM !in gap }
            }.toList()

    /** Enters northbound, curls round and runs 600 m south of its own entry gantry before the exit. */
    private val curling =
        Road(0.0 to -200.0, 0.0 to 300.0, 400.0 to 300.0, 400.0 to -600.0, 1600.0 to -600.0, 1800.0 to -600.0)

    /** Leads away from the exit for 800 m first, then back towards it. */
    private val doublingBack =
        Road(0.0 to -200.0, 0.0 to 800.0, 300.0 to 800.0, 300.0 to -100.0, 700.0 to -100.0, 700.0 to 400.0)

    @Test
    fun `a zone that curls behind its own entry gantry is not lost`() {
        val tracker = windingTracker(curling, startM = 200.0, exitBearing = 90.0)
        val events = ride(curling, 40.0).flatMap(tracker::onFix)
        val exit = events.filterIsInstance<AlertEvent.SectionExited>().single()
        assertTrue(exit.averageKmh in 38..42, "true 40 km/h, got ${exit.averageKmh}")
        assertTrue(events.none { it is AlertEvent.SectionOverPace })
    }

    @Test
    fun `a zone that first leads away from its exit never warns at the limit`() {
        val tracker = windingTracker(doublingBack, startM = 200.0, exitBearing = 0.0)
        val projections = mutableListOf<Int>()
        val events =
            ride(doublingBack, 40.0).flatMap { fix ->
                tracker.onFix(fix).also { tracker.liveStatus?.let { live -> projections += live.second } }
            }
        assertTrue(events.none { it is AlertEvent.SectionOverPace }, "exactly at the limit, got $events")
        assertTrue(projections.all { it in 37..43 }, "true 40 km/h all the way, got ${projections.distinct()}")
        assertEquals(1, events.count { it is AlertEvent.SectionExited })
    }

    @Test
    fun `speeding through a winding zone still warns`() {
        val tracker = windingTracker(doublingBack, startM = 200.0, exitBearing = 0.0)
        val events = ride(doublingBack, 60.0).flatMap(tracker::onFix)
        assertEquals(1, events.count { it is AlertEvent.SectionOverPace })
        assertTrue(events.filterIsInstance<AlertEvent.SectionExited>().single().overLimit)
    }

    @Test
    fun `a short GPS gap in a winding zone is not mistaken for its exit`() {
        // At 900..1000 m of road the rider is north of the exit gantry's plane,
        // which is what "past a northbound exit" looks like.
        val tracker = windingTracker(doublingBack, startM = 200.0, exitBearing = 0.0)
        val events = ride(doublingBack, 40.0, gap = 900.0..960.0).flatMap(tracker::onFix)
        val exit = events.filterIsInstance<AlertEvent.SectionExited>().single()
        assertFalse(exit.estimated, "the real exit, not the gap")
        assertTrue(exit.averageKmh in 38..42, "true 40 km/h, got ${exit.averageKmh}")
    }
}
