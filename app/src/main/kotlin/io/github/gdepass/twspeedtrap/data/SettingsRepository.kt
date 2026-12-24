package io.github.gdepass.twspeedtrap.data

import android.content.Context
import android.util.Log
import androidx.datastore.core.handlers.ReplaceFileCorruptionHandler
import androidx.datastore.preferences.core.MutablePreferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.core.stringSetPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import io.github.gdepass.twspeedtrap.detection.CameraType
import io.github.gdepass.twspeedtrap.detection.EngineConfig
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import java.io.IOException

// A corrupt or truncated preferences file (power loss mid-write) must reset
// to defaults, not crash every launch until the user clears app data.
private val Context.dataStore by preferencesDataStore(
    name = "settings",
    corruptionHandler = ReplaceFileCorruptionHandler { emptyPreferences() },
)

data class AppSettings(
    /** Alerts fire this many metres before the camera below 100 km/h. */
    val alertDistanceM: Int = 300,
    /** Alerts fire this many metres before the camera at 100 km/h and above. */
    val highSpeedAlertDistanceM: Int = 500,
    val speedToleranceKmh: Int = 10,
    val chimeEnabled: Boolean = true,
    val enabledTypes: Set<CameraType> = CameraType.entries.toSet(),
    /** BCP-47 tag ("fr", "en") or [io.github.gdepass.twspeedtrap.util.LocaleOverride.SYSTEM]. */
    val languageTag: String = "system",
    val autoUpdateEnabled: Boolean = true,
    val wifiOnlyUpdates: Boolean = true,
    /** Stop detection after 10 min without movement. Off by default: a long
     * break must not silently disable alerts for the ride home. */
    val autoStopEnabled: Boolean = false,
    /** Start detection when a Bluetooth device connects (helmet intercom). */
    val autoStartBluetoothEnabled: Boolean = false,
    /** MAC addresses of the devices that may auto-start; empty = any device. */
    val autoStartBluetoothDevices: Set<String> = emptySet(),
    /** Chime once the alerted camera is behind and nothing else is ahead. */
    val allClearChimeEnabled: Boolean = false,
    /** Floating bubble over other apps: green = clear, red = camera countdown. */
    val overlayBubbleEnabled: Boolean = false,
    /** Last dragged bubble position in screen pixels; -1 = default placement. */
    val overlayX: Int = -1,
    val overlayY: Int = -1,
) {
    fun toEngineConfig(): EngineConfig =
        EngineConfig(
            alertDistanceM = alertDistanceM.toDouble(),
            highSpeedAlertDistanceM = highSpeedAlertDistanceM.toDouble(),
            speedToleranceKmh = speedToleranceKmh.toDouble(),
            enabledTypes = enabledTypes,
        )
}

// One public setter per persisted preference is the point of this class.
@Suppress("TooManyFunctions")
class SettingsRepository(
    private val context: Context,
) {
    val settings: Flow<AppSettings> =
        context.dataStore.data
            .catch { e ->
                // Disk read failure: defaults, as DataStore documents, rather
                // than a dead flow in every collector (bubble, service, UI).
                if (e is IOException) emit(emptyPreferences()) else throw e
            }.map { prefs ->
                AppSettings(
                    alertDistanceM = prefs[KEY_ALERT_DISTANCE] ?: DEFAULTS.alertDistanceM,
                    highSpeedAlertDistanceM = prefs[KEY_ALERT_DISTANCE_HIGH] ?: DEFAULTS.highSpeedAlertDistanceM,
                    speedToleranceKmh = prefs[KEY_SPEED_TOLERANCE] ?: DEFAULTS.speedToleranceKmh,
                    chimeEnabled = prefs[KEY_CHIME] ?: DEFAULTS.chimeEnabled,
                    enabledTypes =
                        prefs[KEY_ENABLED_TYPES]?.let { names ->
                            val parsed =
                                names
                                    .mapNotNull { name ->
                                        CameraType.entries.find { it.name == name }
                                    }.toSet()
                            // No type at all is corrupt data, or a choice made
                            // before v1.5.1 forbade it: detection that never
                            // speaks. Fall back to all of them.
                            parsed.ifEmpty { DEFAULTS.enabledTypes }
                        } ?: DEFAULTS.enabledTypes,
                    languageTag = prefs[KEY_LANGUAGE] ?: DEFAULTS.languageTag,
                    autoUpdateEnabled = prefs[KEY_AUTO_UPDATE] ?: DEFAULTS.autoUpdateEnabled,
                    wifiOnlyUpdates = prefs[KEY_WIFI_ONLY] ?: DEFAULTS.wifiOnlyUpdates,
                    autoStopEnabled = prefs[KEY_AUTO_STOP] ?: DEFAULTS.autoStopEnabled,
                    autoStartBluetoothEnabled = prefs[KEY_AUTO_START_BT] ?: DEFAULTS.autoStartBluetoothEnabled,
                    autoStartBluetoothDevices = prefs[KEY_AUTO_START_BT_DEVICES] ?: DEFAULTS.autoStartBluetoothDevices,
                    allClearChimeEnabled = prefs[KEY_ALL_CLEAR_CHIME] ?: DEFAULTS.allClearChimeEnabled,
                    overlayBubbleEnabled = prefs[KEY_OVERLAY_BUBBLE] ?: DEFAULTS.overlayBubbleEnabled,
                    overlayX = prefs[KEY_OVERLAY_X] ?: DEFAULTS.overlayX,
                    overlayY = prefs[KEY_OVERLAY_Y] ?: DEFAULTS.overlayY,
                )
            }

    /** A write that cannot reach the disk (storage full) loses the setting,
     * not the process: some of these run while a ride is on. */
    private suspend fun save(change: (MutablePreferences) -> Unit) {
        try {
            context.dataStore.edit(change)
        } catch (e: IOException) {
            Log.w("SettingsRepository", "setting not saved", e)
        }
    }

    suspend fun setAlertDistance(value: Int) = save { it[KEY_ALERT_DISTANCE] = value }

    suspend fun setHighSpeedAlertDistance(value: Int) = save { it[KEY_ALERT_DISTANCE_HIGH] = value }

    suspend fun setSpeedTolerance(value: Int) = save { it[KEY_SPEED_TOLERANCE] = value }

    suspend fun setChimeEnabled(value: Boolean) = save { it[KEY_CHIME] = value }

    suspend fun setEnabledTypes(types: Set<CameraType>) =
        save { prefs -> prefs[KEY_ENABLED_TYPES] = types.map { it.name }.toSet() }

    suspend fun setLanguageTag(tag: String) {
        // Mirrored so attachBaseContext can read it without blocking on DataStore.
        languageCache(context).edit().putString(KEY_LANGUAGE.name, tag).apply()
        save { it[KEY_LANGUAGE] = tag }
    }

    suspend fun setAutoUpdateEnabled(value: Boolean) = save { it[KEY_AUTO_UPDATE] = value }

    suspend fun setWifiOnlyUpdates(value: Boolean) = save { it[KEY_WIFI_ONLY] = value }

    suspend fun setAutoStopEnabled(value: Boolean) = save { it[KEY_AUTO_STOP] = value }

    suspend fun setAutoStartBluetoothEnabled(value: Boolean) = save { it[KEY_AUTO_START_BT] = value }

    suspend fun setAutoStartBluetoothDevices(addresses: Set<String>) =
        save { it[KEY_AUTO_START_BT_DEVICES] = addresses }

    suspend fun setAllClearChimeEnabled(value: Boolean) = save { it[KEY_ALL_CLEAR_CHIME] = value }

    suspend fun setOverlayBubbleEnabled(value: Boolean) = save { it[KEY_OVERLAY_BUBBLE] = value }

    suspend fun setOverlayPosition(
        x: Int,
        y: Int,
    ) = save {
        it[KEY_OVERLAY_X] = x
        it[KEY_OVERLAY_Y] = y
    }

    companion object {
        private val DEFAULTS = AppSettings()

        /**
         * The app-language tag for [android.app.Activity.attachBaseContext],
         * which runs before any coroutine can: served from a SharedPreferences
         * mirror; on the first launch after upgrading (no mirror yet) read
         * once from DataStore and mirrored. Never throws: a broken store means
         * the system language.
         */
        fun cachedLanguageTag(
            context: Context,
            readStore: () -> String,
        ): String {
            val cache = languageCache(context)
            cache.getString(KEY_LANGUAGE.name, null)?.let { return it }
            val tag = runCatching(readStore).getOrDefault(DEFAULTS.languageTag)
            cache.edit().putString(KEY_LANGUAGE.name, tag).apply()
            return tag
        }

        /** The mirrored language tag, or null when none is cached yet; never blocks. */
        fun peekLanguageTag(context: Context): String? = languageCache(context).getString(KEY_LANGUAGE.name, null)

        private fun languageCache(context: Context) =
            context.applicationContext.getSharedPreferences("settings_cache", Context.MODE_PRIVATE)

        private val KEY_ALERT_DISTANCE = intPreferencesKey("alert_distance_m")
        private val KEY_ALERT_DISTANCE_HIGH = intPreferencesKey("alert_distance_high_m")
        private val KEY_SPEED_TOLERANCE = intPreferencesKey("speed_tolerance_kmh")
        private val KEY_CHIME = booleanPreferencesKey("chime_enabled")
        private val KEY_ENABLED_TYPES = stringSetPreferencesKey("enabled_types")
        private val KEY_LANGUAGE = stringPreferencesKey("language_tag")
        private val KEY_AUTO_UPDATE = booleanPreferencesKey("auto_update")
        private val KEY_WIFI_ONLY = booleanPreferencesKey("wifi_only_updates")
        private val KEY_AUTO_STOP = booleanPreferencesKey("auto_stop_stationary")
        private val KEY_AUTO_START_BT = booleanPreferencesKey("auto_start_bluetooth")
        private val KEY_AUTO_START_BT_DEVICES = stringSetPreferencesKey("auto_start_bluetooth_devices")
        private val KEY_ALL_CLEAR_CHIME = booleanPreferencesKey("all_clear_chime")
        private val KEY_OVERLAY_BUBBLE = booleanPreferencesKey("overlay_bubble")
        private val KEY_OVERLAY_X = intPreferencesKey("overlay_x")
        private val KEY_OVERLAY_Y = intPreferencesKey("overlay_y")
    }
}
