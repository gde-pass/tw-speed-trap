package io.github.gdepass.twspeedtrap.service

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import io.github.gdepass.twspeedtrap.R
import kotlinx.coroutines.delay
import java.util.Locale

/**
 * Speaks alerts through the navigation-guidance audio channel.
 *
 * USAGE_ASSISTANCE_NAVIGATION_GUIDANCE + transient-may-duck focus is what
 * makes music duck instead of stopping, and keeps alerts audible over
 * Bluetooth while Android Auto owns the media stream.
 *
 * Focus is held exactly as long as the engine is busy with our utterances:
 * the per-utterance callbacks release it the moment the last one completes,
 * and a poll of the engine's speaking state backs them up, so a lost or late
 * callback un-ducks the music within [BACKSTOP_POLL_MS] instead of leaving it
 * quiet until a long timeout.
 *
 * An alert is never fully silent and a broken voice never mutes the rest of
 * the ride: while the engine cannot speak, a chime played in this process
 * stands in for it, and binding is retried with [VoicePolicy]'s backoff.
 *
 * Main thread only, except the engine's callbacks, which either go to the
 * thread-safe [FocusLedger] or are posted.
 */
class Announcer(
    private val context: Context,
    private val locale: Locale,
    private val onVoiceStatus: (voiceMissing: Boolean) -> Unit = {},
) {
    private enum class Engine { BINDING, READY, FAILED }

    private val audioManager = context.getSystemService(AudioManager::class.java)
    private val handler = Handler(Looper.getMainLooper())

    private val attributes =
        AudioAttributes
            .Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()

    private val focusRequest =
        AudioFocusRequest
            .Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attributes)
            .build()

    private val ledger =
        FocusLedger(
            requestFocus = { audioManager.requestAudioFocus(focusRequest) },
            abandonFocus = { audioManager.abandonAudioFocusRequest(focusRequest) },
        )

    @Volatile
    private var released = false

    private var engine = Engine.BINDING

    /** Bumped per engine, so a callback from a replaced one is recognised and dropped. */
    private var generation = 0

    /** Binds and utterances refused in a row; any completed sentence resets it. */
    private var failures = 0

    private val waiting = VoiceBacklog()
    private var utteranceSeq = 0

    /** Kept while it sounds: a player nobody refers to can be collected mid-chime. */
    private var ownChime: MediaPlayer? = null
    private var ownChimeId: String? = null

    /** Sentences of camera and zone alerts handed to the engine; the finished ones are pruned on use. */
    private var urgentSpeech = emptyList<String>()

    /** The engine has no voice for the language. */
    private var languageMissing = false

    /** It has one that does not sound: still to be downloaded, or the last sentence failed. */
    private var synthesisFailing = false
    private var reportedMissing: Boolean? = null

    /** Set by onStart (binder thread); cleared on the main thread just before
     * each enqueue, so a start that races the enqueue is never wiped. */
    @Volatile
    private var startSeen = false
    private var lastEnqueueUptime = 0L

    /** Backstop for callbacks that arrive late or never (engine died, binder
     * dropped them): while focus is held, asks the engine whether it is still
     * speaking and releases as soon as it is not. */
    private val backstop =
        object : Runnable {
            override fun run() {
                if (!ledger.isHolding) return
                val sinceEnqueue = SystemClock.uptimeMillis() - lastEnqueueUptime
                if (FocusLedger.shouldForceRelease(tts.isSpeaking, startSeen, sinceEnqueue)) {
                    Log.w(
                        TAG,
                        "engine idle for ${sinceEnqueue}ms without completion callbacks — force-releasing audio focus",
                    )
                    ledger.forceRelease()
                } else {
                    handler.postDelayed(this, BACKSTOP_POLL_MS)
                }
            }
        }

    private val rebind = Runnable { bind() }

    private var tts: TextToSpeech = newEngine()

    // ---- binding --------------------------------------------------------------

    private fun bind() {
        runCatching { tts.shutdown() }
        tts = newEngine()
    }

    private fun newEngine(): TextToSpeech {
        engine = Engine.BINDING
        val mine = ++generation
        // onInit can run inside the constructor (no engine installed) or on a
        // binder thread: always posted, so the state changes on one thread
        // and after `tts` has been assigned.
        val created = TextToSpeech(context) { status -> handler.post { onBound(mine, status) } }
        handler.postDelayed({ onBound(mine, TextToSpeech.ERROR) }, VoicePolicy.bindTimeoutMs(failures))
        return created
    }

    private fun onBound(
        boundGeneration: Int,
        status: Int,
    ) {
        // A quick start→stop, a replaced engine, or the timeout of a bind that worked.
        if (released || boundGeneration != generation || engine != Engine.BINDING) return
        if (status == TextToSpeech.SUCCESS && configure()) {
            engine = Engine.READY
            reportVoice()
            speakWaiting()
        } else {
            onEngineUnusable("the voice engine did not bind (status $status)")
        }
    }

    /** Language, audio channel, earcons and callbacks. An engine that throws here is as good as none. */
    private fun configure(): Boolean =
        runCatching {
            val result = tts.setLanguage(locale)
            languageMissing =
                result == TextToSpeech.LANG_MISSING_DATA ||
                result == TextToSpeech.LANG_NOT_SUPPORTED
            // A voice still to be downloaded passes setLanguage and then fails
            // its sentences; the first one that does sound clears this.
            synthesisFailing = TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED in tts.voice?.features.orEmpty()
            tts.setAudioAttributes(attributes)
            tts.addEarcon(EARCON_CHIME, context.packageName, R.raw.chime)
            tts.addEarcon(EARCON_ALL_CLEAR, context.packageName, R.raw.all_clear)
            tts.setOnUtteranceProgressListener(progress)
        }.onFailure { Log.e(TAG, "the voice engine refused its set-up", it) }.isSuccess

    private val progress =
        object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) {
                startSeen = true
            }

            override fun onDone(utteranceId: String?) {
                ledger.complete(utteranceId)
                if (utteranceId?.startsWith(SPEECH_ID) == true) handler.post { onSpoken() }
            }

            override fun onStop(
                utteranceId: String?,
                interrupted: Boolean,
            ) = ledger.complete(utteranceId)

            override fun onError(
                utteranceId: String?,
                errorCode: Int,
            ) {
                ledger.complete(utteranceId)
                if (utteranceId?.startsWith(SPEECH_ID) == true) {
                    handler.post { onSynthesisError(utteranceId, errorCode) }
                }
            }

            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String?) = onError(utteranceId, TextToSpeech.ERROR)
        }

    private fun onSpoken() {
        failures = 0
        synthesisFailing = false
        reportVoice()
    }

    /** Bound and willing, but the sentence never sounded (voice not downloaded, network voice without network). */
    private fun onSynthesisError(
        speechId: String,
        errorCode: Int,
    ) {
        if (released) return
        Log.w(TAG, "the voice engine could not speak (error $errorCode)")
        synthesisFailing = true
        reportVoice()
        if (speechId.startsWith(URGENT_SPEECH_ID)) playChimeOurselves()
    }

    /**
     * No engine, or one whose service went away mid-ride (voice app updated by
     * the store, killed for memory): a bound instance never recovers and every
     * speak() returns ERROR from then on. Replaced at once the first time,
     * then with a growing delay — the package may be busy installing.
     */
    private fun onEngineUnusable(reason: String) {
        failures++
        engine = Engine.FAILED
        val delayMs = VoicePolicy.retryDelayMs(failures)
        Log.w(TAG, "$reason — binding again in $delayMs ms (attempt $failures)")
        reportVoice()
        ledger.forceRelease()
        handler.removeCallbacks(backstop)
        chimeForWaiting()
        handler.removeCallbacks(rebind)
        handler.postDelayed(rebind, delayMs)
    }

    private fun reportVoice() {
        val missing = languageMissing || synthesisFailing || engine == Engine.FAILED
        if (missing == reportedMissing) return
        reportedMissing = missing
        onVoiceStatus(missing)
    }

    // ---- speaking -------------------------------------------------------------

    private fun speakWaiting() = waiting.drain(SystemClock.uptimeMillis()).forEach(::say)

    private fun chimeForWaiting() {
        if (waiting.takeUnchimed(SystemClock.uptimeMillis())) playChimeOurselves()
    }

    /**
     * Speaks [text]. An [urgent] announcement (a camera or a zone ahead)
     * flushes whatever is still queued — a section summary or an all-clear
     * tone must not hold a camera alert back for seconds while the camera
     * closes in — but never another urgent one: two cameras a few seconds
     * apart are both announced, one after the other.
     */
    fun speak(
        text: String,
        chime: Boolean = false,
        urgent: Boolean = false,
    ) = say(VoiceBacklog.Item(text, chime, urgent, SystemClock.uptimeMillis()))

    private fun say(item: VoiceBacklog.Item) {
        if (engine != Engine.READY) {
            // The first bind takes a moment: keep the alert, in order. After a
            // failure the voice may be long in coming, so the chime speaks now.
            waiting.add(item)
            if (failures > 0) chimeForWaiting()
            return
        }
        urgentSpeech = urgentSpeech.filter(ledger::isInFlight)
        val flush = VoicePolicy.flushes(item.urgent, urgentSpeech.size)
        if (flush) urgentSpeech = emptyList()
        // The ledger ignores requestAudioFocus's result on purpose: safety
        // alerts must speak even when focus is denied (e.g. during a call),
        // and abandoning a never-granted request is harmless.
        startSeen = false
        val speechId = "${if (item.urgent) URGENT_SPEECH_ID else SPEECH_ID}${utteranceSeq++}"
        var rejected = false
        val enqueued =
            ledger.announce {
                buildList {
                    var mode = if (flush) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
                    // Right behind another alert the rider is already listening.
                    if (item.chime && urgentSpeech.isEmpty()) {
                        val chimeId = "twsp-chime-${utteranceSeq++}"
                        if (tts.playEarcon(EARCON_CHIME, mode, null, chimeId) == TextToSpeech.SUCCESS) add(chimeId)
                        mode = TextToSpeech.QUEUE_ADD
                    }
                    rejected = tts.speak(item.text, mode, null, speechId) != TextToSpeech.SUCCESS
                    if (!rejected) add(speechId)
                }
            }
        if (rejected) {
            waiting.add(item)
            onEngineUnusable("the voice engine rejected an utterance")
            return
        }
        if (item.urgent) urgentSpeech = urgentSpeech + speechId
        if (enqueued) armBackstop()
    }

    /** Descending two-tone earcon, no speech: the alerted camera is behind.
     * Deliberately dropped (not queued) while TTS is still binding — an
     * all-clear is only true at the moment it happens. */
    fun playAllClear() {
        if (engine != Engine.READY) return
        startSeen = false
        val enqueued =
            ledger.announce {
                val utteranceId = "twsp-clear-${utteranceSeq++}"
                when (tts.playEarcon(EARCON_ALL_CLEAR, TextToSpeech.QUEUE_ADD, null, utteranceId)) {
                    TextToSpeech.SUCCESS -> listOf(utteranceId)
                    else -> emptyList()
                }
            }
        if (enqueued) armBackstop()
    }

    /** The chime without any voice engine: "look up", when nothing can say what for. */
    private fun playChimeOurselves() {
        // Two cameras announced on one fix: one chime, not two on top of each other.
        if (ownChimeId?.let(ledger::isInFlight) == true) return
        Log.i(TAG, "chime in place of the voice")
        val id = "twsp-own-${utteranceSeq++}"
        ownChimeId = id
        // Armed first: should the player throw below, focus is still given back.
        armBackstop()
        runCatching {
            val player =
                MediaPlayer.create(context, R.raw.chime, attributes, audioManager.generateAudioSessionId()) ?: return
            ownChime?.release()
            ownChime = player
            player.setOnCompletionListener {
                ledger.complete(id)
                it.release()
                if (ownChime === it) ownChime = null
            }
            ledger.announce {
                player.start()
                listOf(id)
            }
        }.onFailure { Log.e(TAG, "the fallback chime failed too", it) }
    }

    /** One poll chain at a time, restarted on every successful enqueue so
     * back-to-back alerts keep pushing the grace and the hard cap out. A tick
     * after the queue drained normally is a no-op. */
    private fun armBackstop() {
        lastEnqueueUptime = SystemClock.uptimeMillis()
        handler.removeCallbacks(backstop)
        handler.postDelayed(backstop, BACKSTOP_POLL_MS)
    }

    /**
     * Suspends until everything has been said — nothing is waiting for the
     * engine and focus is back — or [timeoutMs] has passed. Lets a final
     * announcement ("stopping detection") finish instead of being cut at a
     * fixed delay, whatever the language, a cold engine's bind time, or an
     * engine that turned out dead on this very sentence and is bound again.
     */
    suspend fun awaitIdle(timeoutMs: Long) {
        val deadline = SystemClock.uptimeMillis() + timeoutMs
        while (SystemClock.uptimeMillis() < deadline) {
            // After a second failure in a row the voice will not be back in time.
            val nothingToCome = waiting.isEmpty || failures > 1
            if (nothingToCome && !ledger.isHolding) return
            delay(IDLE_POLL_MS)
        }
        Log.w(TAG, "announcement still playing after ${timeoutMs}ms — not waiting longer")
    }

    fun release() {
        released = true
        handler.removeCallbacksAndMessages(null)
        runCatching {
            tts.stop()
            tts.shutdown()
        }
        ownChime?.release()
        ledger.forceRelease()
    }

    companion object {
        private const val TAG = "Announcer"
        private const val SPEECH_ID = "twsp-say-"
        private const val URGENT_SPEECH_ID = "${SPEECH_ID}urgent-"
        private const val EARCON_CHIME = "[twsp_chime]"
        private const val EARCON_ALL_CLEAR = "[twsp_all_clear]"
        private const val BACKSTOP_POLL_MS = 500L
        private const val IDLE_POLL_MS = 100L
    }
}
