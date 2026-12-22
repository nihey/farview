package org.nihey.farview

import android.annotation.SuppressLint
import android.content.Context
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.KeyEvent
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText

/**
 * An invisible text field that the phone's keyboard types into. What changes in it is sent on.
 *
 * It is never empty, because keyboards do not report a backspace in an empty field.
 */
@SuppressLint("ViewConstructor", "AppCompatCustomView")
class TypingField(context: Context, private val typed: (Typed) -> Unit, private val tapped: (Key) -> Unit) :
    EditText(context) {
    private var before = FILLING
    private var refilling = false

    init {
        // Commands and passwords must arrive as typed: no corrections, nothing learned.
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or
            InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN or
            EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING or EditorInfo.IME_ACTION_NONE
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
        importantForAutofill = IMPORTANT_FOR_AUTOFILL_NO
        alpha = 0f
        isCursorVisible = false
        refill()
        addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(text: CharSequence, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(text: CharSequence, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(text: Editable) = changed(text)
        })
    }

    fun openKeyboard() {
        requestFocus()
        manager().showSoftInput(this, 0)
    }

    fun closeKeyboard() {
        manager().hideSoftInputFromWindow(windowToken, 0)
        clearFocus()
    }

    private fun manager() = context.getSystemService(InputMethodManager::class.java)

    private fun changed(text: Editable) {
        if (refilling) return
        val now = text.toString()
        typed(typedBetween(before, now))
        before = now
        val composing = BaseInputConnection.getComposingSpanStart(text) >= 0
        if (!composing && now.length !in FILLING.length / 2..MOST) post(::refill)
    }

    private fun refill() {
        refilling = true
        setText(FILLING)
        setSelection(FILLING.length)
        before = FILLING
        refilling = false
    }

    /** Keys that change no text: from a real keyboard, or a phone keyboard with arrows. */
    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        val key = KEYS[keyCode] ?: return super.onKeyDown(keyCode, event)
        tapped(key)
        return true
    }

    private companion object {
        /** Broken into short words, as some keyboards delete a word at a time when held. */
        val FILLING = " x".repeat(32)
        const val MOST = 1000
        val KEYS = mapOf(
            KeyEvent.KEYCODE_ESCAPE to Key.ESCAPE,
            KeyEvent.KEYCODE_TAB to Key.TAB,
            KeyEvent.KEYCODE_DPAD_UP to Key.UP,
            KeyEvent.KEYCODE_DPAD_DOWN to Key.DOWN,
            KeyEvent.KEYCODE_DPAD_LEFT to Key.LEFT,
            KeyEvent.KEYCODE_DPAD_RIGHT to Key.RIGHT,
            KeyEvent.KEYCODE_MOVE_HOME to Key.HOME,
            KeyEvent.KEYCODE_MOVE_END to Key.END,
            KeyEvent.KEYCODE_PAGE_UP to Key.PAGE_UP,
            KeyEvent.KEYCODE_PAGE_DOWN to Key.PAGE_DOWN,
            KeyEvent.KEYCODE_FORWARD_DEL to Key.DELETE,
        ) + (KeyEvent.KEYCODE_F1..KeyEvent.KEYCODE_F12).zip(Key.F1.ordinal..Key.F12.ordinal)
            .associate { (code, index) -> code to Key.entries[index] }
    }
}
