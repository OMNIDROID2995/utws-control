package app.utws5.companion.ui

import androidx.annotation.StringRes
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.GraphicEq
import androidx.compose.material.icons.outlined.Hearing
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Speaker
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Hearing
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Speaker
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import app.utws5.companion.R
import app.utws5.companion.ui.ambient.AmbientScreen
import app.utws5.companion.ui.audio.AudioScreen
import app.utws5.companion.ui.device.DeviceScreen
import app.utws5.companion.ui.eq.EqScreen
import app.utws5.companion.ui.home.HomeScreen

enum class Tab(@StringRes val label: Int, val icon: ImageVector, val selectedIcon: ImageVector) {
    HOME(R.string.tab_home, Icons.Outlined.Home, Icons.Rounded.Home),
    AMBIENT(R.string.tab_ambient, Icons.Outlined.Hearing, Icons.Rounded.Hearing),
    EQ(R.string.tab_eq, Icons.Outlined.GraphicEq, Icons.Rounded.GraphicEq),
    AUDIO(R.string.tab_audio, Icons.Outlined.Speaker, Icons.Rounded.Speaker),
    DEVICE(R.string.tab_device, Icons.Outlined.Tune, Icons.Rounded.Tune),
}

@Composable
fun CompanionRoot(viewModel: AppViewModel) {
    var tab by rememberSaveable { mutableStateOf(Tab.HOME) }
    var showPhoneCodec by rememberSaveable { mutableStateOf(false) }
    val snackbar = remember { SnackbarHostState() }
    val resources = LocalResources.current

    LaunchedEffect(resources) {
        viewModel.messages.collect { message ->
            snackbar.showSnackbar(resources.getString(message.text, *message.args.toTypedArray()))
        }
    }

    val fadeInSpec = MaterialTheme.motionScheme.defaultEffectsSpec<Float>()
    val fadeOutSpec = MaterialTheme.motionScheme.fastEffectsSpec<Float>()

    Scaffold(
        containerColor = MaterialTheme.colorScheme.surfaceContainer,
        contentWindowInsets = WindowInsets(0),
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            NavigationBar {
                Tab.entries.forEach { entry ->
                    NavigationBarItem(
                        selected = tab == entry,
                        onClick = { tab = entry },
                        icon = { Icon(if (tab == entry) entry.selectedIcon else entry.icon, contentDescription = null) },
                        label = { Text(stringResource(entry.label), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    )
                }
            }
        },
    ) { padding ->
        AnimatedContent(
            targetState = tab,
            modifier = Modifier.padding(padding),
            transitionSpec = { fadeIn(fadeInSpec) togetherWith fadeOut(fadeOutSpec) },
            label = "tab",
        ) { current ->
            when (current) {
                Tab.HOME -> HomeScreen(
                    viewModel,
                    onOpenPhoneCodec = {
                        showPhoneCodec = true
                        tab = Tab.AUDIO
                    },
                )
                Tab.AMBIENT -> AmbientScreen(viewModel)
                Tab.EQ -> EqScreen(viewModel)
                Tab.AUDIO -> AudioScreen(viewModel, showPhoneCodec, onPhoneCodecShown = { showPhoneCodec = false })
                Tab.DEVICE -> DeviceScreen(viewModel)
            }
        }
    }
}
