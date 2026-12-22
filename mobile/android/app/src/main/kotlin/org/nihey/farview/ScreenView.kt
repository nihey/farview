package org.nihey.farview

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration

/** The computer's picture. Fingers on it work the computer's mouse. */
@SuppressLint("ViewConstructor", "ClickableViewAccessibility")
class ScreenView(context: Context, private val remote: RemoteSession) : View(context), Touches.Hand {
    private val density = resources.displayMetrics.density
    private val touches = Touches(this, ViewConfiguration.get(context).scaledTouchSlop.toFloat())
    private val pointer = Pointer()
    private val hold = Runnable { touches.hold() }
    private val matrix = Matrix()
    private val smooth = Paint(Paint.FILTER_BITMAP_FLAG)
    private val arrow = Path().apply {
        // The usual arrow, 12 by 19 dp, with its tip at 0, 0.
        moveTo(0f, 0f)
        for ((x, y) in ARROW) lineTo(x * density, y * density)
        close()
    }
    private val arrowFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
    private val arrowEdge = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.BLACK
        style = Paint.Style.STROKE
        strokeWidth = 1.5f * density
        strokeJoin = Paint.Join.ROUND
    }
    private var bitmap: Bitmap? = null
    private var viewport: Viewport? = null
    private var wheelX = 0f
    private var wheelY = 0f

    var direct: Boolean by touches::direct

    init {
        contentDescription = context.getString(R.string.computer_screen)
    }

    fun show(bitmap: Bitmap) {
        if (this.bitmap === bitmap) return
        this.bitmap = bitmap
        viewport = viewport?.showing(bitmap.width, bitmap.height) ?: viewportFor(bitmap)
        pointer.moveTo(Spot(bitmap.width / 2, bitmap.height / 2))
        invalidate()
    }

    private fun viewportFor(bitmap: Bitmap) =
        if (width > 0 && height > 0) Viewport(width.toFloat(), height.toFloat(), bitmap.width, bitmap.height) else null

    override fun onSizeChanged(width: Int, height: Int, oldWidth: Int, oldHeight: Int) {
        if (width == 0 || height == 0) return
        val next = viewport?.resized(width.toFloat(), height.toFloat()) ?: bitmap?.let(::viewportFor)
        viewport = if (direct) next else next?.following(pointer.spot)
    }

    override fun onDraw(canvas: Canvas) {
        val bitmap = bitmap ?: return
        val view = viewport ?: return
        matrix.setScale(view.scale, view.scale)
        matrix.postTranslate(view.left, view.top)
        // Enlarged a lot, sharp pixels read better than blurred ones.
        canvas.drawBitmap(bitmap, matrix, if (view.scale < SHARP_SCALE) smooth else null)
        if (direct) return
        val (x, y) = view.toView(pointer.spot)
        canvas.save()
        canvas.translate(x, y)
        canvas.drawPath(arrow, arrowFill)
        canvas.drawPath(arrow, arrowEdge)
        canvas.restore()
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        val action = event.actionMasked
        if (action == MotionEvent.ACTION_CANCEL) {
            removeCallbacks(hold)
            touches.cancel()
            return true
        }
        if (action == MotionEvent.ACTION_DOWN) {
            postDelayed(hold, ViewConfiguration.getLongPressTimeout().toLong())
        } else if (action != MotionEvent.ACTION_MOVE) {
            removeCallbacks(hold)
        }
        val lifted = if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_POINTER_UP) event.actionIndex else -1
        touches.update(
            (0 until event.pointerCount).filter { it != lifted }
                .map { Touch(event.getPointerId(it), event.getX(it), event.getY(it)) },
        )
        return true
    }

    override fun moveBy(dx: Float, dy: Float) {
        val view = viewport ?: return
        val speed = TRACKPAD_SPEED / view.scale
        pointer.moveBy(dx * speed, dy * speed, view.pictureWidth, view.pictureHeight)
        viewport = view.following(pointer.spot)
        moved()
    }

    override fun pointAt(x: Float, y: Float) {
        pointer.moveTo(viewport?.toPicture(x, y) ?: return)
        moved()
    }

    private fun moved() {
        remote.move(pointer.spot)
        invalidate()
    }

    override fun press(button: MouseButton, down: Boolean) = remote.press(button, down, pointer.spot)

    override fun scrollBy(dx: Float, dy: Float) {
        // The page follows the fingers, so a wheel turns the other way sideways.
        wheelX -= dx / density * WHEEL_PER_DP
        wheelY += dy / density * WHEEL_PER_DP
        val x = wheelX.toInt()
        val y = wheelY.toInt()
        if (x == 0 && y == 0) return
        wheelX -= x
        wheelY -= y
        // The computer scrolls what is under its pointer, which may not have moved yet.
        remote.move(pointer.spot)
        remote.scroll(x, y)
    }

    override fun zoomBy(factor: Float, x: Float, y: Float) {
        viewport = viewport?.zoomedBy(factor, x, y)
        invalidate()
    }

    override fun panBy(dx: Float, dy: Float) {
        viewport = viewport?.pannedBy(dx, dy)
        invalidate()
    }

    override fun held() {
        performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
    }

    private companion object {
        const val TRACKPAD_SPEED = 1.4f
        const val WHEEL_PER_DP = 120f / 40f
        const val SHARP_SCALE = 3f
        val ARROW = listOf(0f to 17f, 4f to 13.2f, 6.6f to 19f, 9.2f to 17.8f, 6.7f to 12.2f, 12f to 12f)
    }
}
