package io.github.gdepass.twspeedtrap.service

/**
 * What the voice engine could not take yet, oldest first. Free of Android so
 * its promises can be tested: an alert gets the stand-in chime once, however
 * often binding fails, and nothing is said about a camera already behind.
 */
internal class VoiceBacklog {
    class Item(
        val text: String,
        val chime: Boolean,
        val urgent: Boolean,
        /** When it was first asked for; kept when the engine refuses it again. */
        val sinceMs: Long,
    ) {
        internal var chimed = false
    }

    private val items = ArrayDeque<Item>()

    val isEmpty: Boolean get() = items.isEmpty()

    fun add(item: Item) = items.addLast(item)

    /** True when an alert is waiting that no chime has stood in for; from then on one has. */
    fun takeUnchimed(nowMs: Long): Boolean {
        dropStale(nowMs)
        val unheard = items.filter { it.urgent && !it.chimed }
        unheard.forEach { it.chimed = true }
        return unheard.isNotEmpty()
    }

    /** Everything still worth saying, taken out: whatever is refused again comes
     * back through [add], and draining a live queue in a loop would never end. */
    fun drain(nowMs: Long): List<Item> {
        dropStale(nowMs)
        return items.toList().also { items.clear() }
    }

    private fun dropStale(nowMs: Long) {
        items.removeAll { nowMs - it.sinceMs > VoicePolicy.STALE_AFTER_MS }
    }
}
