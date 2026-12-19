package app.utws5.companion

import android.content.Context
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import app.utws5.companion.ui.AppLocale
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.CompanionRoot
import app.utws5.companion.ui.StartAnimation
import app.utws5.companion.ui.theme.CompanionTheme

class MainActivity : ComponentActivity() {
    private val viewModel: AppViewModel by viewModels()

    override fun attachBaseContext(newBase: Context) {
        val stored = (newBase.applicationContext as? CompanionApp)?.container?.settings?.value?.language
        super.attachBaseContext(AppLocale.wrap(newBase, stored))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // Nur Debug-Builds: simuliertes Gerät für Bildschirmfotos im Emulator. Taucht nirgends in der Oberfläche auf.
        if (BuildConfig.DEBUG && intent?.getBooleanExtra(EXTRA_SIMULATED_DEVICE, false) == true) {
            (application as CompanionApp).container.useSimulatedDevice()
        }
        val playStart = savedInstanceState == null && (application as CompanionApp).container.takeStartAnimation()
        setTheme(R.style.Theme_Companion)
        if (Build.VERSION.SDK_INT >= 31) {
            // Mit Animation geht das Startbild nahtlos in sie über, sonst blendet es weich auf die Oberfläche.
            splashScreen.setOnExitAnimationListener { splash ->
                if (playStart) splash.remove() else splash.animate().alpha(0f).setDuration(180).withEndAction(splash::remove).start()
            }
        }
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            CompanionTheme {
                StartAnimation(playStart) { CompanionRoot(viewModel) }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        viewModel.onUiVisible(true)
    }

    override fun onStop() {
        super.onStop()
        viewModel.onUiVisible(false)
    }

    private companion object {
        const val EXTRA_SIMULATED_DEVICE = "app.utws5.companion.SIMULATED_DEVICE"
    }
}
