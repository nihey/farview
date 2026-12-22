package org.nihey.farview

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/** The light of a screen seen from afar. Only used for computers that answer. */
val Lamp = Color(0xFFF6D77A)

private val Day = lightColorScheme(
    primary = Color(0xFF1E4B5C),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFCFE3EA),
    onPrimaryContainer = Color(0xFF0C2C38),
    secondaryContainer = Color(0xFFD9E6EA),
    onSecondaryContainer = Color(0xFF12323E),
    background = Color(0xFFEDF3F5),
    onBackground = Color(0xFF10262E),
    surface = Color(0xFFEDF3F5),
    onSurface = Color(0xFF10262E),
    onSurfaceVariant = Color(0xFF4A626B),
    surfaceContainer = Color.White,
    surfaceContainerHigh = Color.White,
    surfaceContainerHighest = Color(0xFFDFE9EC),
    outline = Color(0xFF7C949D),
)

private val Night = darkColorScheme(
    primary = Color(0xFFA5CFDD),
    onPrimary = Color(0xFF0C2C38),
    primaryContainer = Color(0xFF1E4B5C),
    onPrimaryContainer = Color(0xFFD5EAF1),
    secondaryContainer = Color(0xFF24434F),
    onSecondaryContainer = Color(0xFFD5EAF1),
    background = Color(0xFF0F1F26),
    onBackground = Color(0xFFE2ECEF),
    surface = Color(0xFF0F1F26),
    onSurface = Color(0xFFE2ECEF),
    onSurfaceVariant = Color(0xFFA3B9C1),
    surfaceContainer = Color(0xFF182D35),
    surfaceContainerHigh = Color(0xFF1D353E),
    surfaceContainerHighest = Color(0xFF26414B),
    outline = Color(0xFF6E8790),
)

@Composable
fun FarviewTheme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Night else Day, content = content)
