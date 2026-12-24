package io.github.gdepass.twspeedtrap

import android.content.Context
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.compose.dropUnlessResumed
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import io.github.gdepass.twspeedtrap.data.SettingsRepository
import io.github.gdepass.twspeedtrap.service.BubbleOverlayController
import io.github.gdepass.twspeedtrap.ui.AboutScreen
import io.github.gdepass.twspeedtrap.ui.MainScreen
import io.github.gdepass.twspeedtrap.ui.MapScreen
import io.github.gdepass.twspeedtrap.ui.SettingsScreen
import io.github.gdepass.twspeedtrap.ui.theme.TwSpeedTrapTheme
import io.github.gdepass.twspeedtrap.util.LocaleOverride
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking

class MainActivity : ComponentActivity() {
    override fun attachBaseContext(newBase: Context) {
        // Apply the app-language override before any resources are resolved.
        val tag =
            SettingsRepository.cachedLanguageTag(newBase) {
                runBlocking { SettingsRepository(newBase).settings.first().languageTag }
            }
        super.attachBaseContext(LocaleOverride.wrap(newBase, tag))
    }

    override fun onResume() {
        super.onResume()
        // The user may have just granted the overlay permission in system
        // settings; the settings flow alone would not re-emit for that.
        BubbleOverlayController.refresh()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The theme is always dark; the default "auto" style would follow the
        // system light mode and draw black status icons over our dark bars.
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent {
            TwSpeedTrapTheme {
                val navController = rememberNavController()
                // dropUnlessResumed: a second tap on "back" while the screen
                // fades out would pop the main screen too and leave the app
                // blank.
                NavHost(navController = navController, startDestination = "main") {
                    composable("main") {
                        MainScreen(
                            onOpenSettings = { navController.navigate("settings") },
                            onOpenMap = { navController.navigate("map") },
                        )
                    }
                    composable("settings") {
                        SettingsScreen(
                            onBack = dropUnlessResumed { navController.popBackStack() },
                            onOpenAbout = { navController.navigate("about") },
                        )
                    }
                    composable("map") {
                        MapScreen(onBack = dropUnlessResumed { navController.popBackStack() })
                    }
                    composable("about") {
                        AboutScreen(onBack = dropUnlessResumed { navController.popBackStack() })
                    }
                }
            }
        }
    }
}
