package org.nihey.farview

import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.system.Os
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

class MainActivity : FragmentActivity() {
    private var unlocked by mutableStateOf(false)
    /** Sessions end when the app leaves the screen, and start again when it returns. */
    private var onScreen by mutableStateOf(false)
    private var canLock by mutableStateOf(true)
    private var leftAt = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) setRecentsScreenshotEnabled(false)
        // FreeRDP does not start without a home folder, and Android has none.
        Os.setenv("HOME", noBackupFilesDir.path, true)
        val computers = Computers(this)
        setContent {
            FarviewTheme {
                if (unlocked) App(computers, onScreen) else LockedScreen(canLock, ::unlock)
            }
        }
    }

    override fun onStart() {
        super.onStart()
        if (SystemClock.elapsedRealtime() - leftAt > STAYS_UNLOCKED_MS) unlocked = false
        onScreen = true
        if (!unlocked) unlock()
    }

    override fun onStop() {
        super.onStop()
        leftAt = SystemClock.elapsedRealtime()
        onScreen = false
    }

    private fun unlock() {
        canLock = BiometricManager.from(this).canAuthenticate(ALLOWED) == BiometricManager.BIOMETRIC_SUCCESS
        if (!canLock) return
        val prompt = BiometricPrompt(this, ContextCompat.getMainExecutor(this), object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                leftAt = SystemClock.elapsedRealtime()
                unlocked = true
            }
        })
        prompt.authenticate(
            BiometricPrompt.PromptInfo.Builder()
                .setTitle(getString(R.string.unlock_title))
                .setAllowedAuthenticators(ALLOWED)
                .build(),
        )
    }

    private companion object {
        const val ALLOWED = BIOMETRIC_WEAK or DEVICE_CREDENTIAL
        /** Long enough to copy something from another app. */
        const val STAYS_UNLOCKED_MS = 60_000L
    }
}
