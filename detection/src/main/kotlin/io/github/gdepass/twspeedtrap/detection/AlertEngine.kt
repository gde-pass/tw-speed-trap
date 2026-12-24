package io.github.gdepass.twspeedtrap.detection

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

data class EngineConfig(
    /** Alerts fire this many metres before the camera below [AlertEngine.HIGH_SPEED_THRESHOLD_KMH]. */
    val alertDistanceM: Double = 300.0,
    /** Alerts fire this many metres before the camera at highway speed. */
    val highSpeedAlertDistanceM: Double = 500.0,
    /**
     * Heading-vs-enforced-direction tolerance. Source datasets give only the
     * four cardinal directions, so a camera on a diagonal road is tagged up
     * to 45° off its true axis; add GPS heading noise and 45° flickered on
     * Taichung's skewed arterials. 60° still rejects cross traffic (90°).
     */
    val bearingToleranceDeg: Double = 60.0,
    /** Below this speed GPS bearing is noise; skip the bearing filter. */
    val minSpeedForBearingMps: Double = 15.0 / 3.6,
    val speedToleranceKmh: Double = 10.0,
    val enabledTypes: Set<CameraType> = CameraType.entries.toSet(),
    /** A fired camera re-arms only once you are this factor beyond its alert distance. */
    val rearmFactor: Double = 1.5,
)

/**
 * Turns a stream of GPS fixes into alert events. Each camera fires at most
 * once per approach: after firing it stays disarmed until the rider has moved
 * away beyond rearmFactor × alert distance (hysteresis).
 *
 * Direction comes from the live GPS bearing at speed, or from the bearing
 * last seen at speed within [BEARING_MEMORY_MS] while crawling or stopped —
 * so queuing at a red light does not fail open onto the opposite-direction
 * camera of the same junction. Only a rider with no recent bearing at all
 * (start-up) is alerted regardless of direction; those alerts do not count
 * once the direction is known ([reconsiderAfterUnknownDirection]).
 *
 * A camera fires only while it is still ahead: a camera that enforces a
 * direction is "passed" once the rider is downstream of it along that axis
 * (position only, so a hairpin apex cannot fake a pass), a bearingless
 * camera once it falls into the rear half-plane of the travel bearing.
 *
 * A pass is a guess on a winding road: the camera on the next leg of a
 * hairpin goes by abeam first and is ridden towards afterwards. So a passed
 * camera the rider closes in on again ([REAPPROACH_M]) alerts again.
 */
class AlertEngine(
    cameras: List<Camera>,
    private val config: EngineConfig = EngineConfig(),
    sections: Map<String, Section> = emptyMap(),
) {
    init {
        // A disarmed camera re-arms only when a fix sees it beyond its
        // re-arm ring; if that ring exceeds what the index returns, a camera
        // left while disarmed is never seen again and never fires again.
        val rearmRingM = maxOf(config.alertDistanceM, config.highSpeedAlertDistanceM) * config.rearmFactor
        require(rearmRingM <= GridIndex.MIN_COVERAGE_M) {
            "re-arm ring ${rearmRingM.toInt()} m exceeds the index coverage of ${GridIndex.MIN_COVERAGE_M.toInt()} m"
        }
    }

    private val index = GridIndex(cameras)

    /** A camera that must not re-fire. Its re-arm distance is computed from
     * the ring that fired, not the current speed band, or braking through
     * 100 km/h would shrink the ring and re-alert. */
    private class Fired(
        val ringM: Double,
    ) {
        /** How far the rider has got since passing it; null while it is still ahead. */
        var farthestSincePassM: Double? = null
    }

    private val disarmed = HashMap<String, Fired>()

    /** Fired cameras not yet passed, each with its closest approach so far. */
    private class PendingPass(
        val camera: Camera,
        var minDistanceM: Double,
        val firedAtMs: Long,
        /** Fired below riding speed: to someone parked, or walking to the bike. */
        val toParkedRider: Boolean,
    ) {
        /** Gets its first pass check on the fix after the one that fired it. */
        var firedOnThisFix = true
    }

    private val pendingPasses = LinkedHashMap<String, PendingPass>()
    private val sectionTracker = AverageSpeedTracker(cameras, sections, config)
    private val sectionsEnabled = CameraType.SECTION in config.enabledTypes
    private var lastReliableBearingDeg: Double? = null
    private var lastReliableBearingTimeMs: Long = Long.MIN_VALUE

    /** No direction was known on the last fix: start-up, or a stop longer than the bearing memory. */
    private var directionWasUnknown = false

    /** Distance to the nearest relevant camera, for the UI. */
    var nearestCamera: Pair<Camera, Double>? = null
        private set

    /** The nearest fired camera still ahead, with its current distance. */
    var activeAlert: Pair<Camera, Double>? = null
        private set

    /** Live section traversal: (section, projected exit average km/h); null outside. */
    val activeSection: Pair<Section, Int>? get() = sectionTracker.liveStatus

    /** Section endpoints the tracker had to leave out; see [AverageSpeedTracker.unusableEndpoints]. */
    val unusableSectionEndpoints: Int get() = sectionTracker.unusableEndpoints

    fun onFix(fix: Fix): List<AlertEvent> {
        updateBearingMemory(fix)
        reconsiderAfterUnknownDirection(fix)
        sweepDisarmed(fix)
        val events = ArrayList<AlertEvent>(1)
        val alertDistance =
            if (fix.speedMps * 3.6 >= HIGH_SPEED_THRESHOLD_KMH) {
                config.highSpeedAlertDistanceM
            } else {
                config.alertDistanceM
            }
        var nearest: Pair<Camera, Double>? = null

        for (camera in index.near(fix.lat, fix.lon)) {
            val distance = evaluate(camera, fix, alertDistance, events) ?: continue
            if (nearest == null || distance < nearest.second) nearest = camera to distance
        }
        nearestCamera = nearest
        // The index returns cells, not distances: two cameras entering the
        // ring on one fix must be announced nearest first.
        if (events.size > 1) events.sortBy { (it as AlertEvent.CameraAhead).distanceM }
        trackActiveAlert(fix, events)
        if (sectionsEnabled) events.addAll(sectionTracker.onFix(fix))
        return events
    }

    /**
     * Moving off after start-up or a long stop. What was announced then went
     * to a parked rider, whatever the direction, possibly minutes ago: it must
     * not use up the alert of the camera really ahead (one start in seven rode
     * past a camera in silence). Everything fired at a standstill and not yet
     * passed is judged again now that the direction is known. What was fired at
     * riding speed was heard: phones may report a speed for seconds before a
     * bearing, and repeating it would announce one camera twice.
     */
    private fun reconsiderAfterUnknownDirection(fix: Fix) {
        if (effectiveBearing(fix) == null) {
            directionWasUnknown = true
            return
        }
        if (!directionWasUnknown) return
        directionWasUnknown = false
        val iterator = pendingPasses.values.iterator()
        while (iterator.hasNext()) {
            val pending = iterator.next()
            if (!pending.toParkedRider || fix.timestampMs - pending.firedAtMs < RECENT_ALERT_MS) continue
            disarmed.remove(pending.camera.id)
            iterator.remove()
        }
    }

    /**
     * Re-arms fired cameras by distance alone, before any direction filter (a
     * rider who turns away after firing must not leave the camera disarmed
     * forever) and beyond the index coverage (a camera left behind in one
     * jump — tunnel, GPS outage — must fire on the way back).
     */
    private fun sweepDisarmed(fix: Fix) {
        if (disarmed.isEmpty() || fix.accuracyM > ACCURACY_GATE_M) return
        val iterator = disarmed.entries.iterator()
        while (iterator.hasNext()) {
            val (id, fired) = iterator.next()
            val camera = index.byId(id) ?: continue
            val distance = GeoMath.distanceMeters(fix.lat, fix.lon, camera.lat, camera.lon)
            if (distance > fired.ringM * config.rearmFactor) iterator.remove()
        }
    }

    /**
     * Does the road lead back to a camera already passed? True once the rider,
     * moving, has closed [REAPPROACH_M] on it since the farthest point after
     * the pass. [isCandidate] then still has to agree on the direction, so the
     * oncoming lane of a one-way camera stays quiet.
     */
    private fun closesInAgain(
        fired: Fired,
        fix: Fix,
        distance: Double,
    ): Boolean {
        val farthest = max(fired.farthestSincePassM ?: return false, distance)
        if (fix.accuracyM > ACCURACY_GATE_M) return false
        fired.farthestSincePassM = farthest
        return fix.speedMps >= config.minSpeedForBearingMps &&
            farthest - distance >= REAPPROACH_M &&
            distance >= REAPPROACH_MIN_DISTANCE_M
    }

    /** Keeps [activeAlert] on the nearest fired-but-not-passed camera and emits
     * [AlertEvent.AllClear] once the last of them is behind: the rider is not
     * "clear" while any fired camera is still ahead. */
    private fun trackActiveAlert(
        fix: Fix,
        events: MutableList<AlertEvent>,
    ) {
        for (event in events) {
            if (event is AlertEvent.CameraAhead) {
                val parked = fix.speedMps < config.minSpeedForBearingMps
                pendingPasses[event.camera.id] = PendingPass(event.camera, event.distanceM, fix.timestampMs, parked)
            }
        }
        if (pendingPasses.isEmpty()) {
            activeAlert = null
            return
        }
        var nearest: Pair<Camera, Double>? = null
        var lastPassed: Camera? = null
        val iterator = pendingPasses.values.iterator()
        while (iterator.hasNext()) {
            val pending = iterator.next()
            val distance = GeoMath.distanceMeters(fix.lat, fix.lon, pending.camera.lat, pending.camera.lon)
            // A null-bearing camera alerting from behind (fail-safe) must not
            // fire and clear in the same breath.
            val justFired = pending.firedOnThisFix
            pending.firedOnThisFix = false
            if (!justFired && isPassed(fix, pending, distance)) {
                iterator.remove()
                disarmed[pending.camera.id]?.farthestSincePassM = distance
                lastPassed = pending.camera
            } else if (nearest == null || distance < nearest.second) {
                nearest = pending.camera to distance
            }
        }
        activeAlert = nearest
        if (lastPassed != null && pendingPasses.isEmpty()) events.add(AlertEvent.AllClear(lastPassed))
    }

    /** A noisy fix must never fake a pass: both signals require decent
     * accuracy, and the distance fallback additionally requires real movement
     * (stationary GPS drift and one-off multipath jumps stay pending). */
    private fun isPassed(
        fix: Fix,
        pending: PendingPass,
        distance: Double,
    ): Boolean =
        when {
            // Far beyond any alert ring the camera is unambiguously not
            // ahead: forget it even on untrusted fixes, or a pending pass
            // could stick forever through persistently poor accuracy. "Far"
            // even at the near edge of the fix's error circle, though: one
            // 1.7 km outlier must not clear a camera 200 m ahead.
            distance - fix.accuracyM > PASS_FORGET_DISTANCE_M -> true
            fix.accuracyM > ACCURACY_GATE_M -> false
            isBehind(fix, pending.camera, distance) ->
                pending.camera.bearingDeg != null || isReceding(pending, distance)
            fix.speedMps < config.minSpeedForBearingMps -> false
            else -> {
                pending.minDistanceM = min(pending.minDistanceM, distance)
                distance > pending.minDistanceM + PASS_CLEAR_MARGIN_M
            }
        }

    /** A bearingless camera is "behind" by heading alone, and any turn inside
     * the ring points away from one still ahead by road: it is passed only
     * once it also recedes. */
    private fun isReceding(
        pending: PendingPass,
        distance: Double,
    ): Boolean {
        pending.minDistanceM = min(pending.minDistanceM, distance)
        return distance > pending.minDistanceM + BEARINGLESS_CLEAR_MARGIN_M
    }

    /** Returns the distance when the camera is relevant to this fix, else null. */
    private fun evaluate(
        camera: Camera,
        fix: Fix,
        alertDistance: Double,
        events: MutableList<AlertEvent>,
    ): Double? {
        // Section endpoints are announced by the AverageSpeedTracker, not as point cameras.
        if (camera.type == CameraType.SECTION || camera.type !in config.enabledTypes) return null
        val distance = GeoMath.distanceMeters(fix.lat, fix.lon, camera.lat, camera.lon)
        val fired = disarmed[camera.id]
        if (fired != null && !closesInAgain(fired, fix, distance)) {
            // A just-passed camera is "next" only while it is still ahead.
            return if (isAhead(fix, camera)) distance else null
        }
        if (!isCandidate(fix, camera, distance)) return null
        if (distance <= alertDistance) {
            disarmed[camera.id] = Fired(alertDistance)
            val speedKmh = (fix.speedMps * 3.6).roundToInt()
            val overLimit =
                camera.speedLimitKmh != null &&
                    speedKmh > camera.speedLimitKmh + config.speedToleranceKmh
            events.add(AlertEvent.CameraAhead(camera, distance, speedKmh, overLimit))
        }
        return distance
    }

    /**
     * May this camera fire or count as the next camera on this fix? Untrusted
     * fixes (network/wifi fallback in tunnels and urban canyons, often with no
     * speed and no bearing) decide nothing: a 500 m-accuracy point would
     * otherwise fire any camera within the ring. A camera already behind the
     * rider is not "ahead" however the ring compares: without that gate a
     * camera re-armed at 450 m behind re-fired when accelerating past
     * 100 km/h widened the ring to 500 m.
     */
    private fun isCandidate(
        fix: Fix,
        camera: Camera,
        distance: Double,
    ): Boolean = fix.accuracyM <= ACCURACY_GATE_M && bearingMatches(fix, camera) && !isBehind(fix, camera, distance)

    private fun isAhead(
        fix: Fix,
        camera: Camera,
    ): Boolean {
        val travel = effectiveBearing(fix) ?: return false
        val toCamera = GeoMath.bearingDegrees(fix.lat, fix.lon, camera.lat, camera.lon)
        return angularDifference(travel, toCamera) <= AHEAD_HALF_PLANE_DEG
    }

    /**
     * Not the negation of [isAhead]. A camera enforcing a direction is behind
     * once the rider is downstream of it along that axis — decided from
     * position alone, so a hairpin apex (heading momentarily away from a
     * camera still ahead by road) cannot fake a pass, and a camera 485 m
     * back is behind whatever the ring says. Within [AXIS_MIN_DISTANCE_M]
     * the camera→rider bearing is GPS noise, so nothing is decided there.
     * A bearingless camera falls back to the travel bearing; without a
     * trustworthy one (no recent bearing at speed) the position is unknown,
     * and a rider braking to a stop at the camera must not be declared clear.
     */
    private fun isBehind(
        fix: Fix,
        camera: Camera,
        distance: Double,
    ): Boolean {
        val enforced = camera.bearingDeg
        if (enforced != null) {
            if (distance < AXIS_MIN_DISTANCE_M) return false
            val fromCamera = GeoMath.bearingDegrees(camera.lat, camera.lon, fix.lat, fix.lon)
            return angularDifference(fromCamera, enforced) < AHEAD_HALF_PLANE_DEG
        }
        val travel = effectiveBearing(fix) ?: return false
        val toCamera = GeoMath.bearingDegrees(fix.lat, fix.lon, camera.lat, camera.lon)
        return angularDifference(travel, toCamera) > AHEAD_HALF_PLANE_DEG
    }

    /**
     * Fails open only when no direction is known at all: a bearingless
     * camera, or a rider with no bearing seen at speed within the memory.
     * On a bend inside the ring the heading can be 45–90° off the enforced
     * direction while the rider is plainly upstream on the camera's own
     * axis; that still counts, so the alert is not postponed to the last
     * 100 m. Beyond 90° (a sweeping bend or a hairpin) it counts at road
     * speed only and while closing in on the camera: there the last quarter
     * turn is six seconds, whereas in town it would alert every cross street.
     * Oncoming traffic has the camera behind it once upstream, and never
     * matches either way.
     */
    private fun bearingMatches(
        fix: Fix,
        camera: Camera,
    ): Boolean {
        val enforced = camera.bearingDeg ?: return true
        val travel = effectiveBearing(fix) ?: return true
        val headingOff = angularDifference(travel, enforced)
        if (headingOff <= config.bearingToleranceDeg) return true
        val toCamera = GeoMath.bearingDegrees(fix.lat, fix.lon, camera.lat, camera.lon)
        val upstream = angularDifference(toCamera, enforced) <= config.bearingToleranceDeg
        val roundingBend =
            fix.speedMps >= BEND_MIN_SPEED_MPS && angularDifference(travel, toCamera) <= CLOSING_IN_DEG
        return upstream && (headingOff <= AHEAD_HALF_PLANE_DEG || roundingBend)
    }

    private fun updateBearingMemory(fix: Fix) {
        val bearing = fix.bearingDeg ?: return
        if (fix.speedMps < config.minSpeedForBearingMps) return
        lastReliableBearingDeg = bearing
        lastReliableBearingTimeMs = fix.timestampMs
    }

    /** Live bearing at speed, else the one remembered from the last fix at
     * speed while it is fresh; null when the direction is unknown. */
    private fun effectiveBearing(fix: Fix): Double? {
        if (fix.speedMps >= config.minSpeedForBearingMps && fix.bearingDeg != null) return fix.bearingDeg
        val remembered = lastReliableBearingDeg ?: return null
        if (fix.timestampMs - lastReliableBearingTimeMs > BEARING_MEMORY_MS) return null
        return remembered
    }

    companion object {
        /** At or above this speed the high-speed alert distance applies. */
        const val HIGH_SPEED_THRESHOLD_KMH = 100.0

        /** A passed camera counts as "ahead" while within this angle of the travel bearing. */
        const val AHEAD_HALF_PLANE_DEG = 90.0

        /** Fallback pass detection: clear once this much farther than the closest approach. */
        const val PASS_CLEAR_MARGIN_M = 75.0

        /** Fixes with worse accuracy than this decide nothing — neither firing
         * nor passing; the 99 m no-accuracy sentinel still participates. */
        const val ACCURACY_GATE_M = 100.0

        /** Closer than this the camera→rider bearing is noise; the axis test waits for the next fix. */
        const val AXIS_MIN_DISTANCE_M = 25.0

        /** A bearing seen at speed stays trustworthy this long while crawling or stopped. */
        const val BEARING_MEMORY_MS = 120_000L

        /** A bearingless camera in the rear half-plane clears once this much farther than the closest approach. */
        const val BEARINGLESS_CLEAR_MARGIN_M = 30.0

        /** An alert this young was heard by the rider now moving off; an older one is given again. */
        const val RECENT_ALERT_MS = 10_000L

        /** Closing this much on a camera already passed means the road leads back
         * to it. Well above GPS jitter, short enough to speak before a hairpin's
         * second leg reaches the camera. */
        const val REAPPROACH_M = 40.0

        /** …and closer than this the sentence would only end behind the camera. */
        const val REAPPROACH_MIN_DISTANCE_M = 30.0

        /** From this speed a bend of more than 90° before the camera is worth
         * anticipating; below it the last quarter turn leaves time enough. */
        const val BEND_MIN_SPEED_MPS = 60.0 / 3.6

        /** The rider is getting closer to a camera within this angle of the travel bearing. */
        const val CLOSING_IN_DEG = 75.0

        /** Beyond this distance a pending pass is forgotten regardless of fix quality. */
        const val PASS_FORGET_DISTANCE_M = 1_500.0

        fun angularDifference(
            a: Double,
            b: Double,
        ): Double {
            val diff = abs(a - b) % 360.0
            return min(diff, 360.0 - diff)
        }
    }
}
