package io.github.gdepass.twspeedtrap.ui

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Place
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.app.ActivityCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.gdepass.twspeedtrap.R
import io.github.gdepass.twspeedtrap.service.DetectionService
import io.github.gdepass.twspeedtrap.service.DetectionStatus
import io.github.gdepass.twspeedtrap.util.appSettingsIntent
import io.github.gdepass.twspeedtrap.util.singularLabel
import io.github.gdepass.twspeedtrap.util.startActivitySafely

@Composable
fun MainScreen(
    onOpenSettings: () -> Unit = {},
    onOpenMap: () -> Unit = {},
) {
    val context = LocalContext.current
    val state by DetectionStatus.state.collectAsStateWithLifecycle()

    // Re-check permission state every time we come back from system dialogs,
    // and when the location toggle flips from the quick-settings shade (the
    // activity stays resumed, so only the broadcast tells us).
    var permissionRefresh by remember { mutableIntStateOf(0) }
    var checks by remember { mutableStateOf(SystemChecks.read(context)) }
    LifecycleResumeEffect(Unit) {
        checks = SystemChecks.read(context)
        val receiver =
            object : android.content.BroadcastReceiver() {
                override fun onReceive(
                    c: Context?,
                    i: Intent?,
                ) {
                    checks = SystemChecks.read(context)
                }
            }
        ContextCompat.registerReceiver(
            context,
            receiver,
            android.content.IntentFilter(LocationManager.PROVIDERS_CHANGED_ACTION),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        onPauseOrDispose { context.unregisterReceiver(receiver) }
    }
    LaunchedEffect(permissionRefresh) { checks = SystemChecks.read(context) }
    // Permissions Android will no longer ask for (denied twice, or "don't ask
    // again"): the only way forward is the app's settings page, so the card
    // button must take the rider there instead of silently doing nothing.
    var deniedForever by rememberSaveable { mutableStateOf(setOf<String>()) }
    // Optional permissions the rider said no to; see SystemChecks.nextCard.
    var refused by rememberSaveable { mutableStateOf(setOf<String>()) }
    var requested by remember { mutableStateOf<String?>(null) }
    val permissionLauncher =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
            permissionRefresh++
            val permission = requested ?: return@rememberLauncherForActivityResult
            if (result[permission] == true) return@rememberLauncherForActivityResult
            refused = refused + permission
            // "Approximate" just chosen: not a refusal for good, Android will
            // offer the upgrade to precise next time.
            val approximateOnly = result[Manifest.permission.ACCESS_COARSE_LOCATION] == true && !checks.coarseGranted
            val activity = context as? android.app.Activity
            if (!approximateOnly &&
                activity != null &&
                !ActivityCompat.shouldShowRequestPermissionRationale(activity, permission)
            ) {
                deniedForever = deniedForever + permission
            }
        }
    val requestPermission: (String) -> Unit = { permission ->
        val notificationsBelow33 =
            permission == Manifest.permission.POST_NOTIFICATIONS && Build.VERSION.SDK_INT < 33
        if (permission in deniedForever || notificationsBelow33) {
            // Below 33 there is no runtime prompt; blocked notifications are
            // re-enabled on the app's notification settings page.
            val intent =
                if (notificationsBelow33) {
                    Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                } else {
                    context.appSettingsIntent()
                }
            context.startActivitySafely(intent)
        } else {
            requested = permission
            // Android 12+ ignores a fine-location request made without coarse
            // in the same call (no dialog, nothing granted).
            val group =
                if (permission == Manifest.permission.ACCESS_FINE_LOCATION) {
                    arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
                } else {
                    arrayOf(permission)
                }
            permissionLauncher.launch(group)
        }
    }

    Scaffold(modifier = Modifier.fillMaxSize()) { innerPadding ->
        Column(
            modifier =
                Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .padding(horizontal = 20.dp)
                    .verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.height(12.dp))
            StatusRow(state, onOpenSettings, onOpenMap)
            Spacer(Modifier.height(16.dp))
            LiveBanner(state)
            Spacer(Modifier.height(16.dp))
            SpeedDisplay(state)
            Spacer(Modifier.height(24.dp))

            PermissionChecklist(
                checks = checks,
                deniedForever = deniedForever,
                refused = refused,
                onRequestPermission = requestPermission,
                onRequestBatteryExemption = {
                    context.startActivitySafely(
                        Intent(
                            Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                            Uri.parse("package:${context.packageName}"),
                        ),
                    )
                },
                onOpenLocationSettings = {
                    context.startActivitySafely(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS))
                },
            )

            Spacer(Modifier.weight(1f))
            StartStopButton(
                running = state.running,
                starting = state.starting,
                enabled = checks.fineGranted && !state.starting,
            ) {
                val intent = Intent(context, DetectionService::class.java)
                if (state.running) {
                    intent.action = DetectionService.ACTION_STOP
                    context.startService(intent)
                } else {
                    context.startForegroundService(intent)
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun PermissionChecklist(
    checks: SystemChecks,
    deniedForever: Set<String>,
    refused: Set<String>,
    onRequestPermission: (String) -> Unit,
    onRequestBatteryExemption: () -> Unit,
    onOpenLocationSettings: () -> Unit,
) {
    @Composable
    fun requestCard(
        permission: String,
        title: Int,
        body: Int,
        grant: Int,
    ) {
        val blocked = permission in deniedForever
        PermissionCard(
            title = stringResource(title),
            body = if (blocked) stringResource(R.string.perm_denied_hint) else stringResource(body),
            buttonLabel = stringResource(if (blocked) R.string.perm_open_settings else grant),
        ) { onRequestPermission(permission) }
    }

    when (checks.nextCard(refused)) {
        SetupCard.LOCATION ->
            requestCard(
                Manifest.permission.ACCESS_FINE_LOCATION,
                R.string.perm_location_title,
                if (checks.coarseGranted) R.string.perm_location_precise_body else R.string.perm_location_body,
                R.string.perm_location_grant,
            )
        SetupCard.LOCATION_OFF ->
            PermissionCard(
                title = stringResource(R.string.perm_gps_off_title),
                body = stringResource(R.string.perm_gps_off_body),
                buttonLabel = stringResource(R.string.perm_gps_off_enable),
                onClick = onOpenLocationSettings,
            )
        SetupCard.BACKGROUND ->
            requestCard(
                Manifest.permission.ACCESS_BACKGROUND_LOCATION,
                R.string.perm_background_title,
                R.string.perm_background_body,
                R.string.perm_background_grant,
            )
        SetupCard.NOTIFICATIONS ->
            requestCard(
                Manifest.permission.POST_NOTIFICATIONS,
                R.string.perm_notifications_title,
                R.string.perm_notifications_body,
                R.string.perm_notifications_grant,
            )
        SetupCard.BATTERY ->
            PermissionCard(
                title = stringResource(R.string.perm_battery_title),
                body = stringResource(R.string.perm_battery_body),
                buttonLabel = stringResource(R.string.perm_battery_grant),
                onClick = onRequestBatteryExemption,
            )
        null -> Unit
    }
}

internal enum class SetupCard { LOCATION, LOCATION_OFF, BACKGROUND, NOTIFICATIONS, BATTERY }

/** Everything that must be true before alerts can actually fire. */
internal data class SystemChecks(
    val fineGranted: Boolean,
    val coarseGranted: Boolean,
    val backgroundGranted: Boolean,
    val notificationsGranted: Boolean,
    val batteryExempt: Boolean,
    val locationEnabled: Boolean,
) {
    /**
     * The one card to show, most important first (four stacked cards pushed
     * the Start button below the fold on most phones). An optional permission
     * in [refused] goes to the back of the queue: it used to stay in front for
     * good and hide the battery exemption, the number-one cause of missed
     * alerts.
     */
    fun nextCard(refused: Set<String>): SetupCard? {
        val optional =
            buildList {
                if (!backgroundGranted) add(SetupCard.BACKGROUND to Manifest.permission.ACCESS_BACKGROUND_LOCATION)
                if (!notificationsGranted) add(SetupCard.NOTIFICATIONS to Manifest.permission.POST_NOTIFICATIONS)
            }
        return when {
            !fineGranted -> SetupCard.LOCATION
            !locationEnabled -> SetupCard.LOCATION_OFF
            else ->
                optional.firstOrNull { it.second !in refused }?.first
                    ?: SetupCard.BATTERY.takeUnless { batteryExempt }
                    ?: optional.firstOrNull()?.first
        }
    }

    companion object {
        fun read(context: Context): SystemChecks =
            SystemChecks(
                fineGranted = context.hasPermission(Manifest.permission.ACCESS_FINE_LOCATION),
                coarseGranted = context.hasPermission(Manifest.permission.ACCESS_COARSE_LOCATION),
                backgroundGranted = context.hasPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION),
                // Covers the runtime permission on 33+ and a user-blocked app
                // on every version: a blocked foreground notification hides
                // the Stop action and the location-off warning alike.
                notificationsGranted = NotificationManagerCompat.from(context).areNotificationsEnabled(),
                batteryExempt =
                    context
                        .getSystemService(PowerManager::class.java)
                        .isIgnoringBatteryOptimizations(context.packageName),
                locationEnabled = context.getSystemService(LocationManager::class.java).isLocationEnabled,
            )
    }
}

@Composable
private fun StatusRow(
    state: DetectionStatus.UiState,
    onOpenSettings: () -> Unit,
    onOpenMap: () -> Unit,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text =
                when {
                    !state.running -> ""
                    state.locationOff -> stringResource(R.string.gps_disabled_warning)
                    state.gpsStale -> stringResource(R.string.gps_lost_warning)
                    state.accuracyM == null -> stringResource(R.string.gps_waiting)
                    else -> stringResource(R.string.gps_accuracy, state.accuracyM)
                },
            style = MaterialTheme.typography.labelLarge,
            color =
                if (state.locationOff || state.gpsStale) {
                    MaterialTheme.colorScheme.error
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (state.running) {
                Text(
                    text = stringResource(R.string.cameras_loaded, state.cameraCount),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            IconButton(onClick = onOpenMap) {
                Icon(
                    imageVector = Icons.Filled.Place,
                    contentDescription = stringResource(R.string.map_title),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            IconButton(onClick = onOpenSettings) {
                Icon(
                    imageVector = Icons.Filled.Settings,
                    contentDescription = stringResource(R.string.settings_title),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

/**
 * The one line a rider reads at a glance: a fired camera (red), a section
 * average in progress (amber), blind detection (red) or a missing voice
 * (amber). The bubble shows all of these; the main screen did not.
 */
@Composable
private fun LiveBanner(state: DetectionStatus.UiState) {
    val alert = state.activeAlert
    val section = state.activeSection
    val (text, color) =
        when {
            !state.running -> return
            state.locationOff -> stringResource(R.string.gps_disabled_warning) to MaterialTheme.colorScheme.error
            state.gpsStale -> stringResource(R.string.gps_lost_warning) to MaterialTheme.colorScheme.error
            alert != null -> alertBannerText(alert) to MaterialTheme.colorScheme.error
            section != null ->
                stringResource(R.string.banner_section, section.speedLimitKmh, section.projectedAverageKmh) to
                    MaterialTheme.colorScheme.secondary
            state.voiceMissing -> stringResource(R.string.voice_missing_warning) to MaterialTheme.colorScheme.secondary
            else -> return
        }
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = color, contentColor = MaterialTheme.colorScheme.onError),
    ) {
        Text(
            text,
            style = MaterialTheme.typography.headlineSmall,
            textAlign = TextAlign.Center,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
        )
    }
}

@Composable
private fun alertBannerText(alert: DetectionStatus.ActiveAlert): String {
    val type = stringResource(alert.type.singularLabel())
    return if (alert.speedLimitKmh != null) {
        stringResource(R.string.banner_alert_limit, type, alert.distanceM, alert.speedLimitKmh)
    } else {
        stringResource(R.string.banner_alert, type, alert.distanceM)
    }
}

@Composable
private fun SpeedDisplay(state: DetectionStatus.UiState) {
    // Blind: the last speed and distance are history, and "no camera nearby"
    // would be a promise nobody can keep.
    val speed = if (state.blind) null else state.speedKmh
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(
            text = speed?.toString() ?: "—",
            style = MaterialTheme.typography.displayLarge,
            color = MaterialTheme.colorScheme.onBackground,
        )
        Text(
            text = stringResource(R.string.speed_unit),
            style = MaterialTheme.typography.titleMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(16.dp))
        val distance = state.nextCameraDistanceM.takeUnless { state.blind }
        val limit = state.nextCameraLimitKmh
        Text(
            text =
                when {
                    !state.running || state.blind -> ""
                    distance == null -> stringResource(R.string.no_camera_nearby)
                    limit != null -> stringResource(R.string.next_camera_limit, distance, limit)
                    else -> stringResource(R.string.next_camera, distance)
                },
            style = MaterialTheme.typography.titleLarge,
            color =
                if (distance != null) {
                    MaterialTheme.colorScheme.secondary
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
            textAlign = TextAlign.Center,
        )
    }
}

@Composable
private fun PermissionCard(
    title: String,
    body: String,
    buttonLabel: String,
    onClick: () -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(6.dp))
            Text(body, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.height(12.dp))
            Button(onClick = onClick) { Text(buttonLabel) }
        }
    }
}

@Composable
private fun StartStopButton(
    running: Boolean,
    starting: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier =
            Modifier
                .fillMaxWidth()
                .height(72.dp),
    ) {
        Text(
            text =
                stringResource(
                    when {
                        running -> R.string.btn_stop
                        starting -> R.string.btn_starting
                        else -> R.string.btn_start
                    },
                ),
            style = MaterialTheme.typography.titleLarge,
        )
    }
}

private fun Context.hasPermission(permission: String): Boolean =
    ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED
