package io.github.gdepass.twspeedtrap.util

import androidx.annotation.StringRes
import io.github.gdepass.twspeedtrap.R
import io.github.gdepass.twspeedtrap.detection.CameraType

/** One camera, as in "Red-light camera in 300 m"; the settings list uses the plural category names. */
@StringRes
fun CameraType.singularLabel(): Int =
    when (this) {
        CameraType.RED_LIGHT -> R.string.camera_red_light
        CameraType.TECH -> R.string.camera_tech
        CameraType.MOBILE -> R.string.camera_mobile
        CameraType.SECTION -> R.string.camera_section
        CameraType.FIXED, CameraType.OTHER -> R.string.camera_fixed
    }
