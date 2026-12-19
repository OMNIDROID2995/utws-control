package app.utws5.companion.ui.eq

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Backup
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.DataObject
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Description
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.FileOpen
import androidx.compose.material.icons.rounded.FileUpload
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Share
import androidx.compose.material.icons.rounded.TravelExplore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.SheetValue
import androidx.compose.material3.rememberBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.utws5.companion.R
import app.utws5.companion.eq.EqExport
import app.utws5.companion.eq.ImportNote
import app.utws5.companion.eq.PeqProfile
import app.utws5.companion.gaia.Utws5
import app.utws5.companion.ui.AppViewModel
import app.utws5.companion.ui.EqTarget
import app.utws5.companion.ui.PendingImport
import app.utws5.companion.ui.SlotLink
import app.utws5.companion.ui.slotLink
import app.utws5.companion.ui.components.ActionRow
import app.utws5.companion.ui.components.Group
import app.utws5.companion.ui.formatGain

/** Blätter öffnen direkt in voller Höhe, ohne halb ausgefahrenen Zwischenzustand. */
@Composable
internal fun fullHeightSheetState() = rememberBottomSheetState(SheetValue.Hidden, setOf(SheetValue.Hidden, SheetValue.Expanded))

@Composable
internal fun SheetTitle(text: String) {
    Text(text, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(start = 24.dp, end = 24.dp, bottom = 16.dp))
}

// ---------------------------------------------------------------------- Bibliothek

/**
 * Die in der App gespeicherten Profile: öffnen, umbenennen, duplizieren, exportieren, in einen
 * Slot des Verstärkers laden, löschen.
 */
@Composable
fun LibrarySheet(
    viewModel: AppViewModel,
    /** EQ am Gerät aus: Mit Slots verknüpfte Profile bleiben, wie sie sind; geladen wird nichts. */
    locked: Boolean,
    onDismiss: () -> Unit,
    onImport: () -> Unit,
    onSync: () -> Unit,
    onExport: (PeqProfile) -> Unit,
    onLoad: (String, Int) -> Unit,
) {
    val library by viewModel.library.collectAsStateWithLifecycle()
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val device by viewModel.device.collectAsStateWithLifecycle()
    val target by viewModel.target.collectAsStateWithLifecycle()
    val sync by viewModel.sync.collectAsStateWithLifecycle()
    val connected = device.isConnected

    var creating by remember { mutableStateOf(false) }
    var renaming by remember { mutableStateOf<PeqProfile?>(null) }
    var duplicating by remember { mutableStateOf<PeqProfile?>(null) }
    var deleting by remember { mutableStateOf<PeqProfile?>(null) }

    val shownId = when (val current = target) {
        is EqTarget.Library -> current.id
        is EqTarget.Slot -> settings.slotProfileId(current.slot)
        else -> null
    }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = fullHeightSheetState()) {
        Row(Modifier.padding(start = 24.dp, end = 16.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.profiles_title), style = MaterialTheme.typography.headlineSmall)
                Text(
                    pluralStringResource(R.plurals.profiles_count, library.profiles.size, library.profiles.size),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            FilledTonalIconButton(onClick = onSync) {
                Icon(syncIcon(settings, sync), contentDescription = stringResource(R.string.sync_title))
            }
        }
        if (locked) {
            Row(Modifier.padding(start = 28.dp, end = 28.dp, bottom = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(Icons.Rounded.Lock, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
                Text(
                    stringResource(R.string.profiles_locked_hint),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
            if (library.profiles.isEmpty()) {
                Text(
                    stringResource(R.string.profiles_empty),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = 24.dp, vertical = 12.dp),
                )
            }
            library.profiles.forEach { profile ->
                val slot = settings.slotOf(profile.id)
                // Verknüpfte Profile gehören bei gesperrtem EQ zum Stand im Verstärker und bleiben unberührt.
                val frozen = locked && slot != null
                ProfileRow(
                    profile = profile,
                    selected = profile.id == shownId,
                    slot = slot,
                    changeable = !frozen,
                    loadable = connected && !locked,
                    onSelect = {
                        viewModel.selectProfile(profile.id)
                        onDismiss()
                    },
                    onRename = { renaming = profile },
                    onDuplicate = { duplicating = profile },
                    onExport = { onExport(profile) },
                    onLoad = { onLoad(profile.id, it) },
                    onDelete = { deleting = profile },
                )
            }
        }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            FilledTonalButton(onClick = { creating = true }, modifier = Modifier.weight(1f)) {
                Icon(Icons.Rounded.Add, contentDescription = null, modifier = Modifier.size(18.dp))
                Text(stringResource(R.string.profile_new), modifier = Modifier.padding(start = 8.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Button(onClick = onImport, modifier = Modifier.weight(1f)) {
                Icon(Icons.Rounded.FileOpen, contentDescription = null, modifier = Modifier.size(18.dp))
                Text(stringResource(R.string.action_import), modifier = Modifier.padding(start = 8.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }

    if (creating) {
        NameDialog(stringResource(R.string.profile_new), stringResource(R.string.profile_default_name), stringResource(R.string.action_create), { creating = false }) {
            viewModel.createProfile(it)
            onDismiss()
        }
    }
    renaming?.let { profile ->
        // Hängt das Profil synchron an einem Slot, wandert der Name auch in den Verstärker.
        val slot = settings.slotOf(profile.id)
        val reachesDevice = slot != null && connected && slotLink(device.slots.getOrNull(slot), profile) == SlotLink.SYNCED
        NameDialog(
            title = stringResource(R.string.action_rename),
            initial = profile.name,
            confirm = stringResource(R.string.action_ok),
            onDismiss = { renaming = null },
            extendedNames = if (reachesDevice) device.namesScheme == 2 && device.eqPreset != Utws5.NAME_STORE_PRESET else null,
        ) { viewModel.renameProfile(profile.id, it) }
    }
    duplicating?.let { profile ->
        NameDialog(
            stringResource(R.string.action_duplicate),
            stringResource(R.string.profile_copy_name, profile.name),
            stringResource(R.string.action_create),
            { duplicating = null },
        ) { viewModel.duplicateProfile(profile.id, it) }
    }
    deleting?.let { profile ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            icon = { Icon(Icons.Rounded.Delete, contentDescription = null) },
            title = { Text(stringResource(R.string.profile_delete_title)) },
            text = { Text(stringResource(R.string.profile_delete_text, profile.name)) },
            confirmButton = {
                TextButton(onClick = {
                    viewModel.deleteProfile(profile.id)
                    deleting = null
                }) { Text(stringResource(R.string.action_delete)) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text(stringResource(R.string.action_cancel)) } },
        )
    }
}

@Composable
private fun ProfileRow(
    profile: PeqProfile,
    selected: Boolean,
    /** Slot, mit dem das Profil verknüpft ist. */
    slot: Int?,
    changeable: Boolean,
    loadable: Boolean,
    onSelect: () -> Unit,
    onRename: () -> Unit,
    onDuplicate: () -> Unit,
    onExport: () -> Unit,
    onLoad: (Int) -> Unit,
    onDelete: () -> Unit,
) {
    var menu by remember { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onSelect).padding(start = 12.dp, end = 8.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = null, modifier = Modifier.padding(12.dp))
        Column(Modifier.weight(1f)) {
            Text(profile.name, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                profile.source ?: stringResource(R.string.profile_preamp_summary, formatGain(profile.preamp)),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (slot != null) {
            Surface(
                shape = CircleShape,
                color = MaterialTheme.colorScheme.secondaryContainer,
                contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
                modifier = Modifier.padding(end = 8.dp),
            ) {
                Text(
                    stringResource(R.string.eq_slot, slot + 1),
                    style = MaterialTheme.typography.labelMedium,
                    maxLines = 1,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                )
            }
        }
        EqGraph(profile.bands, Modifier.size(width = 56.dp, height = 32.dp))
        Box {
            IconButton(onClick = { menu = true }) { Icon(Icons.Rounded.MoreVert, contentDescription = stringResource(R.string.action_more)) }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                @Composable
                fun entry(label: String, icon: androidx.compose.ui.graphics.vector.ImageVector, enabled: Boolean = true, action: () -> Unit) = DropdownMenuItem(
                    text = { Text(label) },
                    leadingIcon = { Icon(icon, contentDescription = null) },
                    enabled = enabled,
                    onClick = {
                        menu = false
                        action()
                    },
                )
                repeat(Utws5.EQ_SLOTS) { index ->
                    entry(stringResource(R.string.eq_load_into_slot, index + 1), Icons.Rounded.Download, enabled = loadable) { onLoad(index) }
                }
                entry(stringResource(R.string.action_rename), Icons.Rounded.Edit, enabled = changeable, action = onRename)
                entry(stringResource(R.string.action_duplicate), Icons.Rounded.ContentCopy, action = onDuplicate)
                entry(stringResource(R.string.action_export), Icons.Rounded.FileUpload, action = onExport)
                entry(stringResource(R.string.action_delete), Icons.Rounded.Delete, enabled = changeable, action = onDelete)
            }
        }
    }
}

// ---------------------------------------------------------------------- Import

/** Drei Wege zu einem Profil: AutoEq-Datenbank, Datei, Zwischenablage. */
@Composable
fun ImportSheet(viewModel: AppViewModel, onDismiss: () -> Unit) {
    val context = LocalContext.current
    var searching by remember { mutableStateOf(false) }
    val pasteName = stringResource(R.string.profile_imported)
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> uri?.let { viewModel.importUri(it, pasteName) } }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = fullHeightSheetState()) {
        if (searching) {
            AutoEqSearch(viewModel, onBack = { searching = false })
        } else {
            SheetTitle(stringResource(R.string.import_title))
            Group(modifier = Modifier.padding(horizontal = 16.dp)) {
                item {
                    ActionRow(Icons.Rounded.TravelExplore, stringResource(R.string.import_autoeq), stringResource(R.string.import_autoeq_hint)) {
                        searching = true
                    }
                }
                item {
                    ActionRow(Icons.Rounded.FileOpen, stringResource(R.string.import_file), stringResource(R.string.import_file_hint)) {
                        picker.launch(arrayOf("*/*"))
                    }
                }
                item {
                    ActionRow(Icons.Rounded.ContentPaste, stringResource(R.string.import_clipboard), stringResource(R.string.import_clipboard_hint)) {
                        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                        val text = clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
                        viewModel.importText(text, pasteName)
                    }
                }
            }
            Row(Modifier.padding(horizontal = 28.dp, vertical = 20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(Icons.Rounded.Info, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
                Text(
                    stringResource(R.string.import_formats),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun AutoEqSearch(viewModel: AppViewModel, onBack: () -> Unit) {
    val state by viewModel.autoEq.collectAsStateWithLifecycle()
    val focus = remember { FocusRequester() }

    Row(Modifier.padding(start = 8.dp, end = 24.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = stringResource(R.string.action_back)) }
        Text(stringResource(R.string.import_autoeq), style = MaterialTheme.typography.headlineSmall)
    }
    OutlinedTextField(
        value = state.query,
        onValueChange = viewModel::searchAutoEq,
        singleLine = true,
        placeholder = { Text(stringResource(R.string.autoeq_search_hint)) },
        leadingIcon = { Icon(Icons.Rounded.Search, contentDescription = null) },
        shape = RoundedCornerShape(28.dp),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp).focusRequester(focus),
    )
    Box(Modifier.fillMaxWidth().height(12.dp).padding(horizontal = 28.dp), contentAlignment = Alignment.Center) {
        if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
    }
    val hint = when {
        state.failed -> stringResource(R.string.autoeq_error_index)
        state.query.trim().length < 2 -> stringResource(R.string.autoeq_intro)
        state.results.isEmpty() && !state.loading -> stringResource(R.string.autoeq_no_results)
        else -> null
    }
    if (hint != null) {
        Text(
            hint,
            style = MaterialTheme.typography.bodyMedium,
            color = if (state.failed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(horizontal = 28.dp, vertical = 16.dp),
        )
    }
    LazyColumn(Modifier.fillMaxWidth().heightIn(min = 240.dp)) {
        items(state.results, key = { it.path }) { entry ->
            Column(
                Modifier.fillMaxWidth().clickable(enabled = !state.loading) { viewModel.importAutoEq(entry) }.padding(horizontal = 28.dp, vertical = 12.dp),
            ) {
                Text(entry.name, style = MaterialTheme.typography.bodyLarge)
                Text(entry.source, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    LaunchedEffect(Unit) { focus.requestFocus() }
}

/** Vorschau vor dem Übernehmen: Name, Kurve, und was beim Einlesen angepasst werden musste. */
@Composable
fun ImportPreviewDialog(pending: PendingImport, onConfirm: (String) -> Unit, onDismiss: () -> Unit) {
    val profiles = pending.result.profiles
    val single = profiles.singleOrNull()
    var name by remember(pending) { mutableStateOf(pending.suggestedName) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(pluralStringResource(R.plurals.import_preview_title, profiles.size, profiles.size)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (single != null) {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        singleLine = true,
                        label = { Text(stringResource(R.string.profile_name)) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    EqGraph(
                        single.bands,
                        Modifier.fillMaxWidth().height(96.dp).clip(RoundedCornerShape(16.dp)),
                    )
                    Text(
                        listOfNotNull(stringResource(R.string.profile_preamp_summary, formatGain(single.preamp)), single.source).joinToString(" · "),
                        style = MaterialTheme.typography.bodyMedium,
                    )
                } else {
                    profiles.forEach { Text("• ${it.name}", style = MaterialTheme.typography.bodyLarge) }
                }
                pending.result.notes.forEach { note ->
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Icon(Icons.Rounded.Info, contentDescription = null, tint = MaterialTheme.colorScheme.tertiary, modifier = Modifier.size(18.dp))
                        Text(noteText(note), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        },
        confirmButton = { Button(onClick = { onConfirm(name) }) { Text(stringResource(R.string.action_import)) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) } },
    )
}

@Composable
private fun noteText(note: ImportNote): String = when (note) {
    is ImportNote.TooManyFilters -> stringResource(R.string.import_note_too_many, note.total, note.dropped)
    is ImportNote.UnsupportedFilters -> stringResource(R.string.import_note_unsupported, note.types.joinToString(", "))
    is ImportNote.Clamped -> pluralStringResource(R.plurals.import_note_clamped, note.count, note.count)
    is ImportNote.FittedFromGraphicEq -> stringResource(R.string.import_note_fitted, note.maxErrorDb)
}

// ---------------------------------------------------------------------- Export

@Composable
fun ExportSheet(viewModel: AppViewModel, profile: PeqProfile, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val library by viewModel.library.collectAsStateWithLifecycle()
    var pendingContent by remember { mutableStateOf("") }
    val backupName = stringResource(R.string.export_backup_name)

    val saveText = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        uri?.let { viewModel.writeToUri(it, pendingContent) }
        onDismiss()
    }
    val saveJson = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        uri?.let { viewModel.writeToUri(it, pendingContent) }
        onDismiss()
    }

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = fullHeightSheetState()) {
        SheetTitle(stringResource(R.string.export_title, profile.name))
        Group(modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 24.dp)) {
            item {
                ActionRow(Icons.Rounded.Share, stringResource(R.string.export_share), stringResource(R.string.export_share_hint)) {
                    val send = Intent(Intent.ACTION_SEND)
                        .setType("text/plain")
                        .putExtra(Intent.EXTRA_SUBJECT, profile.name)
                        .putExtra(Intent.EXTRA_TEXT, viewModel.exportParametric(profile))
                    context.startActivity(Intent.createChooser(send, profile.name))
                    onDismiss()
                }
            }
            item {
                ActionRow(Icons.Rounded.Description, stringResource(R.string.export_text), stringResource(R.string.export_text_hint)) {
                    pendingContent = viewModel.exportParametric(profile)
                    saveText.launch(EqExport.fileName("${profile.name} ParametricEQ", "txt"))
                }
            }
            item {
                ActionRow(Icons.Rounded.DataObject, stringResource(R.string.export_json), stringResource(R.string.export_json_hint)) {
                    pendingContent = viewModel.exportJson(listOf(profile))
                    saveJson.launch(EqExport.fileName(profile.name, "json"))
                }
            }
            item {
                ActionRow(
                    Icons.Rounded.Backup,
                    stringResource(R.string.export_all),
                    pluralStringResource(R.plurals.export_all_hint, library.profiles.size, library.profiles.size),
                ) {
                    pendingContent = viewModel.exportJson(library.profiles)
                    saveJson.launch(EqExport.fileName(backupName, "json"))
                }
            }
        }
    }
}
