package com.musicdl.android

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val LocalDark = staticCompositionLocalOf { false }
val Muted: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant
val Good: Color @Composable get() = if (LocalDark.current) Color(0xFF65E589) else Color(0xFF007D34)

@Composable fun MusicTheme(dark: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    val colors = if (dark) darkColorScheme(
        primary = Color(0xFFE4E4E4), onPrimary = Color(0xFF202020), primaryContainer = Color(0xFF383838), onPrimaryContainer = Color(0xFFF0F0F0),
        secondary = Color(0xFFE4E4E4), onSecondary = Color(0xFF202020), secondaryContainer = Color(0xFF353535), onSecondaryContainer = Color(0xFFE4E4E4),
        background = Color(0xFF111111), onBackground = Color(0xFFECECEC), surface = Color(0xFF202020), onSurface = Color(0xFFECECEC),
        surfaceVariant = Color(0xFF292929), onSurfaceVariant = Color(0xFFB8B8B8), surfaceContainer = Color(0xFF252525),
        outline = Color(0xFF858585), outlineVariant = Color(0xFF464646), error = Color(0xFFFF8A80), onError = Color(0xFF202020),
        errorContainer = Color(0xFF5C2320), onErrorContainer = Color(0xFFFFDAD6)
    ) else lightColorScheme(
        primary = Color(0xFF303030), onPrimary = Color.White, primaryContainer = Color(0xFFDCDCDC), onPrimaryContainer = Color(0xFF202020),
        secondary = Color(0xFF303030), onSecondary = Color.White, secondaryContainer = Color(0xFFE0E0E0), onSecondaryContainer = Color(0xFF303030),
        background = Color(0xFFE8E8E8), onBackground = Color(0xFF202020), surface = Color.White, onSurface = Color(0xFF202020),
        surfaceVariant = Color(0xFFF4F4F4), onSurfaceVariant = Color(0xFF606060), surfaceContainer = Color(0xFFF4F4F4),
        outline = Color(0xFF858585), outlineVariant = Color(0xFFD2D2D2), error = Color(0xFFB3261E), onError = Color.White,
        errorContainer = Color(0xFFFCE3E0), onErrorContainer = Color(0xFF8C1D18)
    )
    val base = Typography()
    val typography = base.copy(
        bodyLarge = base.bodyLarge.copy(letterSpacing = 0.sp), bodyMedium = base.bodyMedium.copy(letterSpacing = 0.sp),
        bodySmall = base.bodySmall.copy(letterSpacing = 0.sp), labelLarge = base.labelLarge.copy(letterSpacing = 0.sp),
        labelMedium = base.labelMedium.copy(letterSpacing = 0.sp), labelSmall = base.labelSmall.copy(letterSpacing = 0.sp),
        titleSmall = base.titleSmall.copy(letterSpacing = 0.sp), titleMedium = base.titleMedium.copy(letterSpacing = 0.sp))
    CompositionLocalProvider(LocalDark provides dark) {
        MaterialTheme(colorScheme = colors, typography = typography,
            shapes = Shapes(small = RoundedCornerShape(8.dp), medium = RoundedCornerShape(16.dp), large = RoundedCornerShape(24.dp)), content = content)
    }
}

@Composable fun glassCardBorder(width: Float = 1f): BorderStroke {
    val dark = LocalDark.current
    return BorderStroke(width.dp, Brush.linearGradient(listOf(
        Color.White.copy(alpha = if (dark) .32f else .88f),
        Color.White.copy(alpha = if (dark) .12f else .45f),
        Color.White.copy(alpha = if (dark) .05f else .20f))))
}

@Composable fun Modifier.frostedGlassCard(shape: Shape = RoundedCornerShape(16.dp)): Modifier {
    val colors = if (LocalDark.current) listOf(Color(0xFF292929).copy(.82f), Color(0xFF202020).copy(.70f), Color(0xFF181818).copy(.80f))
        else listOf(Color.White.copy(.88f), Color(0xFFF8F8F8).copy(.72f), Color.White.copy(.82f))
    val rim = if (LocalDark.current) Color.White.copy(.24f) else Color.White.copy(.9f)
    return clip(shape).background(Brush.linearGradient(colors)).border(glassCardBorder(), shape).drawWithContent {
        drawContent()
        drawLine(rim, Offset(14.dp.toPx(), .5.dp.toPx()), Offset((size.width - 14.dp.toPx()).coerceAtLeast(14.dp.toPx()), .5.dp.toPx()), .5.dp.toPx())
    }
}

@Composable fun Modifier.solidDialogModifier(): Modifier = border(glassCardBorder(.8f), RoundedCornerShape(24.dp))
