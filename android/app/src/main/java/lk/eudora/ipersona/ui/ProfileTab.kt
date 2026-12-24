package lk.eudora.ipersona.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import lk.eudora.ipersona.Profile
import java.io.File

@Composable
fun ProfileTab(personaId: String, profile: Profile?, onChanged: () -> Unit, modifier: Modifier) {
    val api = rememberApi()
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var name by remember(profile?.name) { mutableStateOf(profile?.name ?: "") }
    var about by remember(profile?.about) { mutableStateOf(profile?.about ?: "") }
    var mood by remember(profile?.mood) { mutableStateOf(profile?.mood ?: "") }
    var newFact by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var showCard by remember { mutableStateOf(false) }
    var bioOpen by remember { mutableStateOf(false) }
    var bioBusy by remember { mutableStateOf(false) }

    val photoPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        val a = api ?: return@rememberLauncherForActivityResult
        if (uri != null) scope.launch {
            status = "Uploading photo…"
            status = runCatching { a.setPhoto(personaId, ctx.contentResolver, uri); onChanged(); "Photo updated" }.getOrElse { "Photo failed: ${it.message}" }
        }
    }
    fun save(block: suspend () -> Unit, done: String) {
        scope.launch { status = runCatching { block(); onChanged(); done }.getOrElse { it.message ?: "Failed" } }
    }
    fun export(scopeName: String, fmt: String) {
        val a = api ?: return
        scope.launch {
            status = "Preparing export…"
            status = runCatching {
                val f = a.export(personaId, scopeName, fmt, File(ctx.cacheDir, "shared"))
                ctx.shareFile(f, if (fmt == "json") "application/json" else "text/plain")
                "Export ready (${f.length() / 1024} KB)"
            }.getOrElse { it.message ?: "Export failed" }
        }
    }

    if (profile == null) { Hint("Loading…", modifier.padding(24.dp)); return }
    Column(modifier.imePadding().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.clickable { photoPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }) {
                Avatar(profile.name, profile.photo, 88.dp)
                Hint("Change photo")
            }
            Spacer(Modifier.padding(8.dp))
            Column {
                Text(profile.name, style = MaterialTheme.typography.headlineSmall)
                Hint("${"%,d".format(profile.stats.messages)} messages · ${"%,d".format(profile.stats.sessions)} conversations")
                Hint("${dateLabel(profile.stats.first_ts)} – ${dateLabel(profile.stats.last_ts)}")
                Hint(if (profile.can_chat) "Trained model: yes" else "Trained model: not yet (memories only)")
            }
        }
        if (status.isNotBlank()) Text(status, color = MaterialTheme.colorScheme.primary)

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("ජීවිත කතාව", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                if (profile.bio.isNotBlank()) TextButton(onClick = { bioOpen = !bioOpen }) { Text(if (bioOpen) "හකුළන්න" else "සම්පූර්ණයෙන්") }
            }
            if (profile.bio.isBlank()) Hint(if (bioBusy) "ලියමින් පවතී… (මිනිත්තු 1–3)" else "තවම ලියා නැත.")
            else {
                androidx.compose.foundation.text.selection.SelectionContainer {
                    Text(if (bioOpen) profile.bio else profile.bio.take(600) + if (profile.bio.length > 600) " …" else "",
                        style = MaterialTheme.typography.bodyMedium)
                }
                Hint("${dateLabel(profile.bio_ts)} · ${profile.bio_model} · වචන ${profile.bio.split(Regex("\\s+")).size}")
            }
            OutlinedButton(enabled = !bioBusy, onClick = {
                val a = api ?: return@OutlinedButton
                bioBusy = true; status = "ජීවිත කතාව ලියමින් පවතී… (මිනිත්තු 1–3)"
                scope.launch {
                    val r = runCatching { a.generateBio(personaId) }
                    status = r.fold({ b -> if (b.bio.isNotBlank()) { onChanged(); "ලියා අවසන් — වචන ${b.words}, ${usd(b.cost)}" } else "අසාර්ථකයි: ${b.error ?: ""}" }, { "අසාර්ථකයි: ${it.message}" })
                    bioBusy = false
                }
            }) { Text(if (profile.bio.isBlank()) "ජීවිත කතාව ලියන්න" else "නැවත ලියන්න") }
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Details", style = MaterialTheme.typography.titleMedium)
            OutlinedTextField(name, { name = it }, label = { Text("Display name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(about, { about = it }, label = { Text("About (only for you)") }, minLines = 2, modifier = Modifier.fillMaxWidth())
            Button(onClick = { save({ api!!.saveProfile(personaId, name = name, about = about) }, "Saved") }) { Text("Save") }
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Conversation", style = MaterialTheme.typography.titleMedium)
            OutlinedTextField(mood, { mood = it }, label = { Text("Mood (e.g. playful, tired, missing you)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { save({ api!!.saveProfile(personaId, mood = mood) }, "Mood set") }) { Text("Set mood") }
                TextButton(onClick = { mood = ""; save({ api!!.saveProfile(personaId, mood = "") }, "Mood cleared") }) { Text("Clear") }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Pause replies", Modifier.weight(1f))
                Switch(checked = profile.paused, onCheckedChange = { v -> save({ api!!.saveProfile(personaId, paused = v) }, if (v) "Paused" else "Resumed") })
            }
            Hint("She remembers your recent messages from the app and Telegram, a running summary, the facts below, and the old chats that match what you talk about.")
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("Facts she remembers", style = MaterialTheme.typography.titleMedium)
            if (profile.facts.isEmpty()) Hint("None yet. Add things like where she lives, her birthday, who you are to her.")
            profile.facts.forEach { f ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("• ${f.text}", Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                    TextButton(onClick = { save({ api!!.forget(personaId, "f${f.id}") }, "Fact removed") }) { Text("Remove") }
                }
            }
            OutlinedTextField(newFact, { newFact = it }, label = { Text("New fact") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedButton(enabled = newFact.isNotBlank(), onClick = { val t = newFact; newFact = ""; save({ api!!.addFact(personaId, t) }, "Fact added") }) { Text("Add fact") }
        } }

        Card { Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Export", style = MaterialTheme.typography.titleMedium)
            Hint("Saves to a file and opens the share sheet (Drive, Files, WhatsApp…).")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { export("chat", "txt") }) { Text("This chat") }
                OutlinedButton(onClick = { export("all", "txt") }) { Text("All history") }
            }
            OutlinedButton(onClick = { export("all", "json") }) { Text("All history (JSON)") }
        } }

        Card { Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("How she texts", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                TextButton(onClick = { showCard = !showCard }) { Text(if (showCard) "Hide" else "Show") }
            }
            if (showCard) Text(profile.style_card.ifBlank { "No style card." }, style = MaterialTheme.typography.bodySmall)
        } }
        HorizontalDivider()
        Spacer(Modifier.height(24.dp))
    }
    LaunchedEffect(personaId) { status = "" }
}
