package app.utws5.companion.ui.eq

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.text.format.DateUtils
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.Devices
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.sync.SyncException
import app.utws5.companion.sync.SyncManager
import app.utws5.companion.sync.SyncProtocol
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Footnote
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.NoticeCard
import app.utws5.companion.ui.components.StatusDot
import app.utws5.companion.ui.components.SwitchRow

/** Ab Android 17 braucht die App für Geräte im lokalen Netz eine eigene Berechtigung. */
private fun needsLocalNetworkPermission(context: Context): Boolean =
    Build.VERSION.SDK_INT >= 37 && context.checkSelfPermission(Manifest.permission.ACCESS_LOCAL_NETWORK) != PackageManager.PERMISSION_GRANTED

/**
 * Abgleich der Bibliothek mit UTWS Control auf anderen Geräten im selben Netz: Schalter, der
 * gemeinsame Code, die gefundenen Geräte und der Knopf für sofort.
 */
@Composable
fun SyncSheet(viewModel: AppViewModel, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val status by viewModel.sync.collectAsStateWithLifecycle()
    val code = SyncProtocol.normalizeCode(settings.syncCode)

    val codeLabel = stringResource(R.string.sync_code)
    var entering by remember { mutableStateOf(false) }
    var renewing by remember { mutableStateOf(false) }
    var missingPermission by remember { mutableStateOf(needsLocalNetworkPermission(context)) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        missingPermission = !granted
        if (granted) viewModel.restartSync()
    }
    val askPermission = {
        if (Build.VERSION.SDK_INT >= 37) permission.launch(Manifest.permission.ACCESS_LOCAL_NETWORK)
    }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = fullHeightSheetState()) {
        SheetTitle(stringResource(R.string.sync_title))
        Column(
            Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(start = 16.dp, end = 16.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Group {
                item {
                    SwitchRow(
                        icon = Icons.Rounded.Wifi,
                        title = stringResource(R.string.sync_enable),
                        subtitle = stringResource(R.string.sync_enable_hint),
                        checked = settings.syncEnabled,
                        onCheckedChange = {
                            viewModel.setSyncEnabled(it)
                            if (it && needsLocalNetworkPermission(context)) askPermission()
                        },
                    )
                }
                if (settings.syncEnabled && code != null) {
                    item {
                        Column(Modifier.padding(start = 16.dp, end = 8.dp, top = 14.dp, bottom = 6.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                                Icon(Icons.Rounded.Key, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                                Column(Modifier.weight(1f)) {
                                    Text(
                                        stringResource(R.string.sync_code),
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                    Text(SyncProtocol.formatCode(code), style = MaterialTheme.typography.headlineSmall, fontFamily = FontFamily.Monospace)
                                }
                            }
                            FlowRow(Modifier.fillMaxWidth().padding(start = 28.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                TextButton(onClick = {
                                    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                    clipboard.setPrimaryClip(ClipData.newPlainText(codeLabel, SyncProtocol.formatCode(code)))
                                }) {
                                    Icon(Icons.Rounded.ContentCopy, contentDescription = null, modifier = Modifier.size(18.dp))
                                    Text(stringResource(R.string.sync_code_copy), modifier = Modifier.padding(start = 6.dp), maxLines = 1)
                                }
                                TextButton(onClick = { entering = true }) {
                                    Icon(Icons.Rounded.Edit, contentDescription = null, modifier = Modifier.size(18.dp))
                                    Text(stringResource(R.string.sync_code_enter), modifier = Modifier.padding(start = 6.dp), maxLines = 1)
                                }
                                TextButton(onClick = { renewing = true }) {
                                    Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(18.dp))
                                    Text(stringResource(R.string.sync_code_new), modifier = Modifier.padding(start = 6.dp), maxLines = 1)
                                }
                            }
                        }
                    }
                }
            }

            if (!settings.syncEnabled) {
                Footnote(stringResource(R.string.sync_intro))
            } else {
                if (missingPermission) {
                    NoticeCard(Icons.Rounded.WarningAmber, stringResource(R.string.sync_permission)) {
                        Button(onClick = askPermission) { Text(stringResource(R.string.setup_permission_action)) }
                    }
                } else if (status.discoveryFailed) {
                    NoticeCard(
                        Icons.Rounded.WarningAmber,
                        stringResource(R.string.sync_discovery_failed),
                        container = MaterialTheme.colorScheme.errorContainer,
                        content = MaterialTheme.colorScheme.onErrorContainer,
                    ) {
                        Button(onClick = viewModel::restartSync) { Text(stringResource(R.string.action_retry)) }
                    }
                }

                Group(title = stringResource(R.string.sync_devices)) {
                    if (status.peers.isEmpty()) {
                        item {
                            ActionRow(
                                icon = Icons.Rounded.Info,
                                title = stringResource(R.string.sync_devices_none),
                                subtitle = stringResource(R.string.sync_devices_none_hint),
                                onClick = null,
                            )
                        }
                    }
                    status.peers.forEach { peer ->
                        item {
                            ActionRow(
                                icon = Icons.Rounded.Devices,
                                title = peer.name,
                                subtitle = peerText(peer),
                                trailing = {
                                    when {
                                        peer.busy -> CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                                        peer.present -> StatusDot(if (peer.problem == null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
                                    }
                                },
                                onClick = null,
                            )
                        }
                    }
                }
                if (status.foreign > 0) Footnote(stringResource(R.string.sync_foreign))

                Button(
                    onClick = viewModel::syncNow,
                    enabled = status.running && status.peers.any { it.present && !it.busy },
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Icon(Icons.Rounded.Sync, contentDescription = null, modifier = Modifier.size(18.dp))
                    Text(stringResource(R.string.sync_now), modifier = Modifier.padding(start = 8.dp))
                }
                Footnote(stringResource(R.string.sync_footnote))
            }
        }
    }

    if (entering) CodeDialog(onDismiss = { entering = false }, onConfirm = viewModel::setSyncCode)
    if (renewing) {
        AlertDialog(
            onDismissRequest = { renewing = false },
            title = { Text(stringResource(R.string.sync_code_new_title)) },
            text = { Text(stringResource(R.string.sync_code_new_text)) },
            confirmButton = {
                TextButton(onClick = {
                    renewing = false
                    viewModel.regenerateSyncCode()
                }) { Text(stringResource(R.string.sync_code_new)) }
            },
            dismissButton = { TextButton(onClick = { renewing = false }) { Text(stringResource(R.string.action_cancel)) } },
        )
    }
}

@Composable
private fun peerText(peer: SyncManager.Peer): String = when {
    peer.busy -> stringResource(R.string.sync_peer_busy)
    peer.problem == SyncException.AUTH -> stringResource(R.string.sync_problem_auth)
    peer.problem == SyncException.VERSION -> stringResource(R.string.sync_problem_version)
    peer.problem == SyncException.FORMAT -> stringResource(R.string.sync_problem_format)
    peer.problem != null -> stringResource(R.string.sync_problem_network)
    peer.lastSync != null -> stringResource(
        R.string.sync_peer_last,
        DateUtils.getRelativeTimeSpanString(peer.lastSync, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS).toString(),
    )
    else -> stringResource(R.string.sync_peer_never)
}

/** Code eines anderen Geräts eintippen; gültig sind genau zehn Zeichen aus dem Alphabet des Codes. */
@Composable
private fun CodeDialog(onDismiss: () -> Unit, onConfirm: (String) -> Boolean) {
    var text by remember { mutableStateOf("") }
    val focus = remember { FocusRequester() }
    val valid = SyncProtocol.normalizeCode(text) != null
    val submit = {
        if (valid && onConfirm(text)) onDismiss()
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.sync_code_enter)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(stringResource(R.string.sync_code_enter_text))
                OutlinedTextField(
                    value = text,
                    onValueChange = { text = it.take(24) },
                    singleLine = true,
                    isError = text.isNotEmpty() && !valid,
                    label = { Text(stringResource(R.string.sync_code)) },
                    placeholder = { Text(stringResource(R.string.sync_code_pattern)) },
                    textStyle = MaterialTheme.typography.titleLarge.copy(fontFamily = FontFamily.Monospace),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { submit() }),
                    modifier = Modifier.focusRequester(focus),
                )
            }
        },
        confirmButton = { TextButton(onClick = submit, enabled = valid) { Text(stringResource(R.string.action_ok)) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
    LaunchedEffect(Unit) { focus.requestFocus() }
}
