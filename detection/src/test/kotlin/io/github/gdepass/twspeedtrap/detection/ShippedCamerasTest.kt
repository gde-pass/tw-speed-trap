package io.github.gdepass.twspeedtrap.detection

import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.math.cos
import kotlin.math.sin

/**
 * Rides straight past every camera of the shipped database, with all the
 * others loaded. The weekly data commit is pushed by a bot and never runs CI
 * on its own, so this is where a database the engine cannot use shows up.
 */
class ShippedCamerasTest {
    private val cameras = readGeoJson(File("../data/cameras.geojson"))
    private val points = cameras.filter { it.type != CameraType.SECTION }

    /** Distance at which [camera] is announced to a rider heading [bearing] through it, or null. */
    private fun announcedAt(
        engine: AlertEngine,
        camera: Camera,
        bearing: Double,
    ): Double? {
        val heading = Math.toRadians(bearing)
        for (second in 0..40) {
            val alongM = -600.0 + second * SPEED_MPS
            val fix =
                Fix(
                    lat = camera.lat + alongM * cos(heading) / 110_540.0,
                    lon = camera.lon + alongM * sin(heading) / (111_320.0 * cos(Math.toRadians(camera.lat))),
                    speedMps = SPEED_MPS,
                    bearingDeg = bearing,
                    accuracyM = 5.0,
                    timestampMs = second * 1000L,
                )
            val alert = engine.onFix(fix).filterIsInstance<AlertEvent.CameraAhead>().find { it.camera.id == camera.id }
            if (alert != null) return alert.distanceM
        }
        return null
    }

    @Test
    fun `every camera alerts the direction it enforces, in time`() {
        assertTrue(points.size > 2000, "read only ${points.size} cameras")
        val config = EngineConfig()
        val late =
            points.mapNotNull { camera ->
                val engine = AlertEngine(cameras, config)
                val distance = announcedAt(engine, camera, camera.bearingDeg ?: 0.0)
                if (distance == null || distance < 280.0) "${camera.description} (${camera.id}): $distance" else null
            }
        assertTrue(late.isEmpty(), "${late.size} cameras silent or late: ${late.take(5)}")
    }

    @Test
    fun `no one-way camera alerts the oncoming traffic`() {
        val wrong =
            points.filter { it.bearingDeg != null }.filter { camera ->
                announcedAt(AlertEngine(cameras), camera, (camera.bearingDeg!! + 180.0) % 360.0) != null
            }
        assertTrue(wrong.isEmpty(), "${wrong.size} alert the wrong way: ${wrong.take(5).map { it.description }}")
    }

    @Test
    fun `every zone has both its gantries`() {
        val bySection = cameras.filter { it.type == CameraType.SECTION }.groupBy { it.sectionId }
        assertTrue(bySection.size >= 40, "only ${bySection.size} zones")
        for ((id, gantries) in bySection) {
            assertTrue(gantries.map { it.sectionRole }.sortedBy { it } == listOf("end", "start"), "$id: $gantries")
        }
    }

    private companion object {
        const val SPEED_MPS = 60.0 / 3.6

        /** The file is written by emit.py with sorted keys, one per line: no JSON library needed. */
        fun readGeoJson(file: File): List<Camera> =
            file.readText().split("\"type\": \"Feature\"\n").dropLast(1).map { feature ->
                fun text(key: String): String? =
                    Regex("\"$key\": (null|\"((?:[^\"\\\\]|\\\\.)*)\"|[-0-9.]+)").findAll(feature).last().let {
                        if (it.groupValues[1] == "null") null else it.groupValues[2].ifEmpty { it.groupValues[1] }
                    }
                val (lon, lat) =
                    Regex("\"coordinates\": \\[\\s*([-0-9.]+),\\s*([-0-9.]+)").find(feature)!!.destructured
                Camera(
                    id = checkNotNull(text("id")),
                    lat = lat.toDouble(),
                    lon = lon.toDouble(),
                    type = CameraType.from(checkNotNull(text("type"))),
                    speedLimitKmh = text("speed_limit")?.toInt(),
                    bearingDeg = text("bearing")?.toDouble(),
                    city = text("city").orEmpty(),
                    description = text("description").orEmpty(),
                    sectionId = text("section_id"),
                    sectionRole = text("section_role"),
                )
            }
    }
}
