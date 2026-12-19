package app.utws5.companion.ui.eq

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.FileOpen
import androidx.compose.material.icons.rounded.FileUpload
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.Save
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material.icons.rounded.SyncDisabled
import androidx.compose.material.icons.rounded.SyncProblem
import androidx.compose.material.icons.rounded.TextFields
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material.icons.rounded.UnfoldMore
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.data.Settings
import app.utws5.companion.device.DeviceState
import app.utws5.companion.eq.PeqLimits
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.sync.SyncManager
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.EqTarget
import app.utws5.companion.ui.KeepLeftToRight
import app.utws5.companion.ui.STOCK_PRESET_LABELS
import app.utws5.companion.ui.SlotLink
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.components.NoticeCard
import app.utws5.companion.ui.components.Screen
import app.utws5.companion.ui.formatDecimal
import app.utws5.companion.ui.formatGain
import app.utws5.companion.ui.slotLink
import kotlin.math.roundToInt

private enum class Sheet { LIBRARY, IMPORT, SYNC }

/** Wunsch, ein Profil in einen Slot zu laden, dessen Inhalt nirgends sonst gesichert ist. */
private class Overwrite(val profileId: String, val slot: Int, val slotName: String)

/** Name eines User-Slots; ohne Namen im Verstärker „Slot 1“ bzw. „Slot 2“. */
@Composable
fun slotLabel(device: DeviceState, slot: Int): String =
    device.slots.getOrNull(slot)?.name?.takeIf { it.isNotBlank() } ?: stringResource(R.string.eq_slot, slot + 1)

@Composable
fun EqScreen(viewModel: AppViewModel) {
    val device by viewModel.device.collectAsStateWithLifecycle()
    val library by viewModel.library.collectAsStateWithLifecycle()
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val target by viewModel.target.collectAsStateWithLifecycle()
    val pendingImport by viewModel.pendingImport.collectAsStateWithLifecycle()
    val sync by viewModel.sync.collectAsStateWithLifecycle()
    val connected = device.isConnected
    // EQ am Gerät aus: ansehen ja, verstellen nein. Jeder EQ-Schreibbefehl würde ihn wieder einschalten.
    val locked = connected && device.eqEnabled == false

    val current = target
    val slot = (current as? EqTarget.Slot)?.slot
    val slotContent = slot?.let { device.slots.getOrNull(it) }
    val slotName = slot?.let { slotLabel(device, it) }
    val libraryProfile = (current as? EqTarget.Library)?.let { library.find(it.id) }
    // Was Graph und Regler zeigen: den Slot im Verstärker oder das Profil aus der Bibliothek.
    val shown: PeqProfile? = when {
        slotContent != null -> PeqProfile(id = "slot", name = slotName.orEmpty(), preamp = slotContent.masterGain, bands = slotContent.bands)
        else -> libraryProfile
    }
    val linkedSlot = libraryProfile?.let { settings.slotOf(it.id) }
    val editable = shown != null && when {
        slot != null -> !locked
        else -> !(locked && linkedSlot != null)
    }

    var selectedBand by rememberSaveable { mutableIntStateOf(0) }
    var sheet by remember { mutableStateOf<Sheet?>(null) }
    var exporting by remember { mutableStateOf<PeqProfile?>(null) }
    var editingPreamp by remember { mutableStateOf(false) }
    var renamingSlot by remember { mutableStateOf<Int?>(null) }
    var confirmNames by remember { mutableStateOf(false) }
    var overwrite by remember { mutableStateOf<Overwrite?>(null) }

    val unnamed = stringResource(R.string.eq_slot_unnamed)
    // Laden überschreibt den Slot. Steht dort etwas, das nicht in der Bibliothek liegt, erst fragen.
    val requestLoad: (String, Int) -> Unit = { profileId, into ->
        val content = device.slots.getOrNull(into)
        val saved = library.find(settings.slotProfileId(into)) != null
        val empty = content == null || content.isNeutral
        if (connected && !locked && !saved && !empty) {
            overwrite = Overwrite(profileId, into, content?.name?.takeIf { it.isNotBlank() } ?: unnamed)
        } else {
            viewModel.loadIntoSlot(profileId, into)
        }
    }

    Screen(
        title = stringResource(R.string.eq_title),
        subtitle = stringResource(
            when {
                !connected -> R.string.eq_status_offline
                locked -> R.string.eq_status_locked
                device.pendingWrites > 0 -> R.string.eq_status_writing
                else -> R.string.eq_status_live
            },
        ),
        actions = {
            IconButton(onClick = { sheet = Sheet.SYNC }) {
                Icon(syncIcon(settings, sync), contentDescription = stringResource(R.string.sync_title))
            }
            IconButton(onClick = { sheet = Sheet.IMPORT }) {
                Icon(Icons.Rounded.FileOpen, contentDescription = stringResource(R.string.action_import))
            }
            IconButton(onClick = { exporting = shown?.copy(id = libraryProfile?.id ?: "slot") }, enabled = shown != null) {
                Icon(Icons.Rounded.FileUpload, contentDescription = stringResource(R.string.action_export))
            }
        },
        pinned = {
            HeaderBar(
                name = when (current) {
                    is EqTarget.Fixed -> STOCK_PRESET_LABELS.getOrNull(current.preset)?.let { stringResource(it) }.orEmpty()
                    is EqTarget.Slot -> slotName.orEmpty()
                    is EqTarget.Library -> libraryProfile?.name.orEmpty()
                    EqTarget.NameStore -> stringResource(R.string.eq_namestore_name)
                    EqTarget.None -> stringResource(R.string.profiles_none)
                },
                detail = when (current) {
                    is EqTarget.Fixed -> stringResource(R.string.eq_fixed_detail)
                    is EqTarget.Slot -> stringResource(R.string.eq_slot_detail, current.slot + 1)
                    is EqTarget.Library -> when {
                        linkedSlot != null -> stringResource(R.string.eq_linked_detail, linkedSlot + 1)
                        else -> libraryProfile?.source ?: stringResource(R.string.eq_library_detail)
                    }
                    EqTarget.NameStore -> stringResource(R.string.eq_namestore_detail)
                    EqTarget.None -> pluralStringResource(R.plurals.profiles_count, library.profiles.size, library.profiles.size)
                },
                eqEnabled = device.eqEnabled == true,
                eqSwitchable = connected && device.eqEnabled != null,
                onOpenLibrary = { sheet = Sheet.LIBRARY },
                onEqEnabledChange = viewModel::setEqEnabled,
            )
            if (connected) {
                PresetRow(device, onSelect = viewModel::selectPreset)
            }
            shown?.let { profile ->
                Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.surfaceBright) {
                    Column(Modifier.padding(bottom = 12.dp)) {
                        EqGraph(
                            bands = profile.bands,
                            selected = selectedBand,
                            interactive = true,
                            editable = editable,
                            onSelect = { selectedBand = it },
                            onBandChange = viewModel::updateBand,
                            modifier = Modifier.fillMaxWidth().height(176.dp),
                        )
                        KeepLeftToRight {
                            BandSelector(count = profile.bands.size, selected = selectedBand, onSelect = { selectedBand = it })
                        }
                    }
                }
            }
        },
    ) {
        if (locked) {
            NoticeCard(Icons.Rounded.Lock, stringResource(R.string.eq_locked_text)) {
                Button(onClick = { viewModel.setEqEnabled(true) }) { Text(stringResource(R.string.eq_locked_action)) }
            }
        }

        when (current) {
            EqTarget.None -> EmptyState(onCreate = { sheet = Sheet.LIBRARY }, onImport = { sheet = Sheet.IMPORT })

            is EqTarget.Fixed -> NoticeCard(
                Icons.Rounded.Info,
                stringResource(R.string.eq_fixed_info),
                container = MaterialTheme.colorScheme.surfaceBright,
                content = MaterialTheme.colorScheme.onSurface,
            )

            EqTarget.NameStore -> NoticeCard(
                Icons.Rounded.WarningAmber,
                stringResource(R.string.eq_namestore_active),
                container = MaterialTheme.colorScheme.errorContainer,
                content = MaterialTheme.colorScheme.onErrorContainer,
            )

            is EqTarget.Slot -> {
                val linked = library.find(settings.slotProfileId(current.slot))
                val link = slotLink(slotContent, linked)
                when {
                    slotContent == null -> Text(
                        stringResource(R.string.eq_slot_reading),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = 16.dp),
                    )
                    device.pendingWrites > 0 -> Unit
                    // Ein neutraler Slot enthält nichts, das zu sichern wäre.
                    linked == null -> if (!slotContent.isNeutral) NoticeCard(Icons.Rounded.Save, stringResource(R.string.eq_slot_unsaved)) {
                        Button(onClick = { viewModel.saveSlotToLibrary(current.slot, slotName.orEmpty()) }) {
                            Text(stringResource(R.string.eq_slot_save))
                        }
                    }
                    link == SlotLink.DIFFERENT -> LinkNotice(
                        linked.name,
                        enabled = !locked,
                        onPush = { viewModel.pushProfileToSlot(current.slot) },
                        onAdopt = { viewModel.adoptSlotIntoProfile(current.slot) },
                    )
                }
                if (slotContent != null) {
                    val offerNames = !locked && device.namesScheme != null && device.namesScheme != 2
                    Group {
                        item {
                            ActionRow(
                                icon = Icons.Rounded.Edit,
                                title = stringResource(R.string.eq_slot_rename),
                                subtitle = slotName,
                                enabled = !locked,
                                onClick = { renamingSlot = current.slot },
                            )
                        }
                        if (linked != null) {
                            item {
                                ActionRow(
                                    icon = Icons.Rounded.Link,
                                    title = stringResource(R.string.eq_slot_linked),
                                    subtitle = linked.name,
                                    onClick = null,
                                )
                            }
                        }
                        if (offerNames) {
                            item {
                                ActionRow(
                                    icon = Icons.Rounded.TextFields,
                                    title = stringResource(R.string.names_setup),
                                    subtitle = stringResource(R.string.names_setup_hint),
                                    onClick = { confirmNames = true },
                                )
                            }
                        }
                    }
                }
            }

            is EqTarget.Library -> {
                val profile = libraryProfile
                if (profile != null) {
                    val link = linkedSlot?.let { slotLink(device.slots.getOrNull(it), profile) }
                    if (connected && linkedSlot != null && link == SlotLink.DIFFERENT && device.pendingWrites == 0) {
                        LinkNotice(
                            profile.name,
                            enabled = !locked,
                            onPush = { viewModel.pushProfileToSlot(linkedSlot) },
                            onAdopt = { viewModel.adoptSlotIntoProfile(linkedSlot) },
                        )
                    }
                    Group {
                        repeat(Utws5.EQ_SLOTS) { index ->
                            item {
                                ActionRow(
                                    icon = Icons.Rounded.Download,
                                    title = stringResource(R.string.eq_load_into_slot, index + 1),
                                    subtitle = when {
                                        !connected -> stringResource(R.string.eq_needs_connection)
                                        linkedSlot == index && link == SlotLink.SYNCED -> stringResource(R.string.eq_load_synced)
                                        else -> stringResource(R.string.eq_load_replaces, slotLabel(device, index))
                                    },
                                    enabled = connected && !locked,
                                    onClick = { requestLoad(profile.id, index) },
                                )
                            }
                        }
                    }
                }
            }
        }

        if (shown != null) {
            shown.bands.getOrNull(selectedBand)?.let { band ->
                Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.surfaceBright) {
                    BandEditor(
                        index = selectedBand,
                        band = band,
                        onChange = { viewModel.updateBand(selectedBand, it) },
                        enabled = editable,
                        modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 12.dp),
                    )
                }
            }

            Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.surfaceBright) {
                Column(Modifier.padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 12.dp)) {
                    Parameter(
                        label = stringResource(R.string.eq_preamp),
                        value = formatGain(shown.preamp),
                        position = (shown.preamp + PeqLimits.GAIN_MAX) / (2 * PeqLimits.GAIN_MAX),
                        onPositionChange = { viewModel.setPreamp(((it * 2 - 1) * PeqLimits.GAIN_MAX * 10).roundToInt() / 10f) },
                        onStep = { viewModel.setPreamp(((shown.preamp * 10).roundToInt() + it) / 10f) },
                        onEdit = { editingPreamp = true },
                        enabled = editable,
                    )
                    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TextButton(onClick = viewModel::autoPreamp, enabled = editable) { Text(stringResource(R.string.eq_preamp_auto)) }
                        Box(Modifier.weight(1f))
                        TextButton(onClick = viewModel::resetToFlat, enabled = editable && !shown.isFlat) {
                            Text(stringResource(R.string.eq_reset))
                        }
                    }
                    Text(
                        stringResource(R.string.eq_preamp_hint),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(start = 12.dp, end = 12.dp, bottom = 4.dp),
                    )
                }
            }
        }
    }

    when (sheet) {
        Sheet.LIBRARY -> LibrarySheet(
            viewModel,
            locked = locked,
            onDismiss = { sheet = null },
            onImport = { sheet = Sheet.IMPORT },
            onSync = { sheet = Sheet.SYNC },
            onExport = {
                sheet = null
                exporting = it
            },
            onLoad = { id, into ->
                sheet = null
                requestLoad(id, into)
            },
        )
        Sheet.IMPORT -> ImportSheet(viewModel) { sheet = null }
        Sheet.SYNC -> SyncSheet(viewModel) { sheet = null }
        null -> Unit
    }
    exporting?.let { ExportSheet(viewModel, it) { exporting = null } }

    pendingImport?.let { pending ->
        // Die Vorschau ersetzt das Import-Blatt, sobald etwas Lesbares gefunden wurde.
        if (sheet == Sheet.IMPORT) sheet = null
        ImportPreviewDialog(pending, onConfirm = viewModel::confirmImport, onDismiss = viewModel::cancelImport)
    }

    if (editingPreamp && shown != null) {
        NumberDialog(
            stringResource(R.string.eq_preamp),
            formatDecimal(shown.preamp),
            stringResource(R.string.unit_db),
            { editingPreamp = false },
            viewModel::setPreamp,
        )
    }

    renamingSlot?.let { index ->
        NameDialog(
            title = stringResource(R.string.eq_slot_rename),
            initial = device.slots.getOrNull(index)?.name.orEmpty(),
            confirm = stringResource(R.string.action_ok),
            onDismiss = { renamingSlot = null },
            extendedNames = device.namesScheme == 2 && device.eqPreset != Utws5.NAME_STORE_PRESET,
        ) { viewModel.renameSlot(index, it) }
    }

    if (confirmNames) {
        AlertDialog(
            onDismissRequest = { confirmNames = false },
            icon = { Icon(Icons.Rounded.TextFields, contentDescription = null) },
            title = { Text(stringResource(R.string.names_setup)) },
            text = { Text(stringResource(R.string.names_setup_text)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmNames = false
                    viewModel.setupNameStore()
                }) { Text(stringResource(R.string.names_setup_action)) }
            },
            dismissButton = { TextButton(onClick = { confirmNames = false }) { Text(stringResource(R.string.action_cancel)) } },
        )
    }

    overwrite?.let { request ->
        AlertDialog(
            onDismissRequest = { overwrite = null },
            icon = { Icon(Icons.Rounded.WarningAmber, contentDescription = null) },
            title = { Text(stringResource(R.string.eq_overwrite_title, request.slot + 1)) },
            text = { Text(stringResource(R.string.eq_overwrite_text, request.slotName)) },
            confirmButton = {
                TextButton(onClick = {
                    overwrite = null
                    viewModel.loadIntoSlot(request.profileId, request.slot)
                }) { Text(stringResource(R.string.eq_overwrite_action)) }
            },
            dismissButton = { TextButton(onClick = { overwrite = null }) { Text(stringResource(R.string.action_cancel)) } },
        )
    }
}

/** Zustand des Netzwerk-Syncs als Symbol: aus, läuft, Problem. */
fun syncIcon(settings: Settings, status: SyncManager.Status): ImageVector = when {
    !settings.syncEnabled -> Icons.Rounded.SyncDisabled
    status.discoveryFailed || status.peers.any { it.problem != null } -> Icons.Rounded.SyncProblem
    else -> Icons.Rounded.Sync
}

/** Kopfzeile: links, was der Equalizer gerade zeigt (öffnet die Bibliothek), rechts der Hauptschalter des EQ. */
@Composable
private fun HeaderBar(
    name: String,
    detail: String,
    eqEnabled: Boolean,
    eqSwitchable: Boolean,
    onOpenLibrary: () -> Unit,
    onEqEnabledChange: (Boolean) -> Unit,
) {
    val switchLabel = stringResource(R.string.eq_enabled)
    val libraryLabel = stringResource(R.string.profiles_title)
    Row(Modifier.height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Surface(
            onClick = onOpenLibrary,
            shape = RoundedCornerShape(topStart = 28.dp, bottomStart = 28.dp, topEnd = 8.dp, bottomEnd = 8.dp),
            color = MaterialTheme.colorScheme.surfaceBright,
            modifier = Modifier.weight(1f),
        ) {
            Row(
                Modifier.padding(start = 20.dp, end = 12.dp, top = 12.dp, bottom = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Icon(Icons.Rounded.LibraryMusic, contentDescription = libraryLabel, tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f)) {
                    Text(name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(
                        detail,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Icon(Icons.Rounded.UnfoldMore, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Surface(
            shape = RoundedCornerShape(topStart = 8.dp, bottomStart = 8.dp, topEnd = 28.dp, bottomEnd = 28.dp),
            color = MaterialTheme.colorScheme.surfaceBright,
            modifier = Modifier
                .fillMaxHeight()
                .toggleable(eqEnabled, enabled = eqSwitchable, role = Role.Switch, onValueChange = onEqEnabledChange)
                .semantics { contentDescription = switchLabel },
        ) {
            Box(Modifier.padding(horizontal = 16.dp), contentAlignment = Alignment.Center) {
                Switch(checked = eqEnabled, onCheckedChange = null, enabled = eqSwitchable)
            }
        }
    }
}

/**
 * Die Presets im Verstärker: vorn die beiden User-Slots, dann die sieben festen. Gefüllt ist, was
 * dort gerade aktiv ist. UserEq3 fehlt mit Absicht – der Platz ist der Namensspeicher.
 */
@Composable
private fun PresetRow(device: DeviceState, onSelect: (Int) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(
            stringResource(R.string.eq_device_presets),
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.padding(start = 16.dp),
        )
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            repeat(Utws5.EQ_SLOTS) { slot ->
                val preset = Utws5.FIRST_USER_PRESET + slot
                FilterChip(
                    selected = device.eqPreset == preset,
                    onClick = { onSelect(preset) },
                    label = { Text(slotLabel(device, slot), maxLines = 1) },
                    leadingIcon = {
                        Icon(Icons.Rounded.Tune, contentDescription = stringResource(R.string.eq_slot, slot + 1), modifier = Modifier.size(18.dp))
                    },
                )
            }
            STOCK_PRESET_LABELS.forEachIndexed { preset, label ->
                FilterChip(
                    selected = device.eqPreset == preset,
                    onClick = { onSelect(preset) },
                    label = { Text(stringResource(label), maxLines = 1) },
                )
            }
        }
    }
}

/** Zehn Bänder als Zahlenreihe; das gewählte ist gefüllt. Der Graph darüber wählt ebenfalls aus. */
@Composable
private fun BandSelector(count: Int, selected: Int, onSelect: (Int) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        repeat(count) { index ->
            val active = index == selected
            Surface(
                selected = active,
                onClick = { onSelect(index) },
                shape = if (active) RoundedCornerShape(12.dp) else CircleShape,
                color = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHigh,
                contentColor = if (active) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f).height(40.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text((index + 1).toString(), style = MaterialTheme.typography.labelLarge)
                }
            }
        }
    }
}

/** Slot und verknüpftes Profil sind auseinandergelaufen: Der Nutzer entscheidet, welche Seite gilt. */
@Composable
private fun LinkNotice(profileName: String, enabled: Boolean, onPush: () -> Unit, onAdopt: () -> Unit) {
    NoticeCard(
        Icons.Rounded.SyncProblem,
        stringResource(R.string.eq_link_differs, profileName),
        container = MaterialTheme.colorScheme.tertiaryContainer,
        content = MaterialTheme.colorScheme.onTertiaryContainer,
    ) {
        OutlinedButton(onClick = onAdopt, enabled = enabled) { Text(stringResource(R.string.eq_link_adopt)) }
        Button(onClick = onPush, enabled = enabled) { Text(stringResource(R.string.eq_link_push)) }
    }
}

@Composable
private fun EmptyState(onCreate: () -> Unit, onImport: () -> Unit) {
    Surface(shape = RoundedCornerShape(28.dp), color = MaterialTheme.colorScheme.surfaceBright) {
        Column(
            Modifier.fillMaxWidth().padding(28.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Icon(Icons.Rounded.GraphicEq, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(48.dp))
            Text(stringResource(R.string.profiles_empty), style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                FilledTonalButton(onClick = onCreate) { Text(stringResource(R.string.profile_new)) }
                Button(onClick = onImport) { Text(stringResource(R.string.action_import)) }
            }
        }
    }
}
