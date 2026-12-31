package org.nihey.farview

import kotlin.math.roundToInt

const val MAX_FPS = 60.0
const val DEFAULT_OVERVIEW_FPS = 0.5
val FPS_STEPS = listOf(0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0)

fun isValidFps(value: Double): Boolean = value.isFinite() && value > 0.0 && value <= MAX_FPS

/** Parses user input for target FPS: empty means Auto (null), invalid means failure. */
fun parseFpsInput(text: String): Result<Double?> {
    val trimmed = text.trim()
    if (trimmed.isEmpty()) return Result.success(null)
    val parsed = trimmed.toDoubleOrNull() ?: return Result.failure(IllegalArgumentException("invalid fps"))
    if (!isValidFps(parsed)) return Result.failure(IllegalArgumentException("fps out of range"))
    return Result.success(parsed)
}

/** Moves a single-screen target FPS up/down through FPS_STEPS; null means Auto (uncapped). */
fun stepWatchFps(current: Double?, delta: Int): Double? {
    if (current == null) {
        return if (delta < 0) 30.0 else null
    }
    if (delta > 0) {
        for (step in FPS_STEPS) if (step > current + 1e-6) return step
        return null // past max returns to Auto
    }
    for (step in FPS_STEPS.asReversed()) if (step < current - 1e-6) return step
    return FPS_STEPS.first()
}

/** Moves an overview tile's target FPS up/down through FPS_STEPS. */
fun stepOverviewFps(current: Double, delta: Int): Double {
    if (delta > 0) {
        for (step in FPS_STEPS) if (step > current + 1e-6) return step
        return FPS_STEPS.last()
    }
    for (step in FPS_STEPS.asReversed()) if (step < current - 1e-6) return step
    return FPS_STEPS.first()
}

fun formatFps(value: Double): String = when {
    value <= 0.05 -> "0 fps"
    value < 10.0 -> "${(value * 10.0).roundToInt() / 10.0} fps"
    else -> "${value.roundToInt()} fps"
}

fun formatTargetFps(value: Double?): String {
    if (value == null) return "Auto"
    val whole = value.toInt()
    return if (value == whole.toDouble()) "$whole" else "${(value * 10.0).roundToInt() / 10.0}"
}

/** Rolling frames-per-second counter over a sliding millisecond window. */
class FpsMeter(private val windowMs: Long = 3_000L) {
    private val stamps = ArrayDeque<Long>()

    fun tick(nowMs: Long): Double {
        stamps.addLast(nowMs)
        prune(nowMs)
        return fps(nowMs)
    }

    fun fps(nowMs: Long): Double {
        prune(nowMs)
        if (stamps.size < 2) return 0.0
        val spanMs = (nowMs - stamps.first()).coerceAtLeast(1L)
        return (stamps.size - 1) * 1000.0 / spanMs
    }

    private fun prune(nowMs: Long) {
        val cutoff = nowMs - windowMs
        while (stamps.size > 1 && stamps.first() < cutoff) stamps.removeFirst()
    }
}

/** Decides when a new frame may be drawn to respect an optional target FPS cap. */
class FramePacer {
    private var lastDrawMs: Long = Long.MIN_VALUE

    fun shouldDraw(nowMs: Long, targetFps: Double?): Boolean {
        if (targetFps == null) {
            lastDrawMs = nowMs
            return true
        }
        val minGapMs = (1000.0 / targetFps.coerceAtLeast(0.1)) * 0.9
        if (lastDrawMs == Long.MIN_VALUE || nowMs - lastDrawMs >= minGapMs) {
            lastDrawMs = nowMs
            return true
        }
        return false
    }
}
