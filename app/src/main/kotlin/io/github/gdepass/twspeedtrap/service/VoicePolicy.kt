package io.github.gdepass.twspeedtrap.service

/** The decisions behind [Announcer], free of Android so they can be tested. */
internal object VoicePolicy {
    /** An alert older than this is not read out when the engine finally binds:
     * at 60 km/h the camera is already behind. */
    const val STALE_AFTER_MS = 12_000L

    /** Cameras told per fix: a sentence each is all the approach leaves time for. */
    const val MAX_CAMERAS_PER_FIX = 3

    /** This many alerts waiting for each other means the oldest is out of date.
     * More than one fix can bring (its cameras and a zone ahead), or the last
     * of them would erase the others unheard. */
    const val MAX_URGENT_IN_FLIGHT = MAX_CAMERAS_PER_FIX + 2

    private const val BIND_TIMEOUT_MS = 10_000L
    private val RETRY_DELAYS_MS = longArrayOf(0L, 5_000L, 15_000L, 30_000L, 60_000L)

    /** Does an announcement push out what is still queued? Only an urgent one
     * does, and never another alert the rider has not heard to its end. */
    fun flushes(
        urgent: Boolean,
        urgentInFlight: Int,
    ): Boolean = urgent && (urgentInFlight == 0 || urgentInFlight >= MAX_URGENT_IN_FLIGHT)

    /** How long a bind may take before it counts as failed: longer each time,
     * so a phone that is merely slow gets there. */
    fun bindTimeoutMs(failures: Int): Long = BIND_TIMEOUT_MS * (1 + failures).coerceIn(1, 4)

    /** Wait before binding again after the [failures]-th failure in a row (1 = the first). */
    fun retryDelayMs(failures: Int): Long = RETRY_DELAYS_MS[(failures - 1).coerceIn(RETRY_DELAYS_MS.indices)]
}
