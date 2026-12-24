package lk.eudora.ipersona.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.AddPhotoAlternate
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PlayCircle
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import lk.eudora.ipersona.Msg
import java.io.File

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ChatTab(personaId: String, name: String, canChat: Boolean, sharedMedia: Uri?, onSharedConsumed: () -> Unit, modifier: Modifier) {
    val vm: ChatViewModel = viewModel(key = "chat-$personaId")
    LaunchedEffect(personaId) { vm.open(personaId) }
    val ctx = LocalContext.current
    val api = rememberApi()
    val scope = rememberCoroutineScope()
    var text by rememberSaveable(personaId) { mutableStateOf("") }
    var attachment by remember { mutableStateOf<Uri?>(null) }
    var menuFor by remember { mutableStateOf<Msg?>(null) }
    val list = rememberLazyListState()

    // a photo/video shared from another app lands here as a pending attachment
    LaunchedEffect(sharedMedia) { if (sharedMedia != null) { attachment = sharedMedia; onSharedConsumed() } }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) attachment = uri }

    // keep the newest message in view
    val count = vm.messages.size
    LaunchedEffect(count, vm.typing) { if (count > 0) list.animateScrollToItem(count + (if (vm.typing) 1 else 0)) }
    // load older messages when scrolled to the top
    val atTop by remember { derivedStateOf { list.firstVisibleItemIndex == 0 && list.layoutInfo.totalItemsCount > 0 } }
    LaunchedEffect(atTop) { if (atTop) vm.loadOlder() }

    Column(modifier.imePadding()) {
        if (vm.error.isNotBlank()) {
            Card(Modifier.fillMaxWidth().padding(8.dp)) {
                Row(Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(vm.error, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                    IconButton(onClick = { vm.clearError() }) { Icon(Icons.Default.Close, "Dismiss") }
                }
            }
        }
        LazyColumn(state = list, modifier = Modifier.weight(1f).fillMaxWidth(), contentPadding = androidx.compose.foundation.layout.PaddingValues(8.dp)) {
            item {
                if (vm.hasMore && vm.messages.isNotEmpty()) Hint(if (vm.loadingOlder) "Loading older…" else "Scroll up for older messages", Modifier.fillMaxWidth().padding(8.dp))
                else if (vm.messages.isEmpty()) Hint(
                    if (canChat) "Say hello to $name. Everything you said on Telegram shows here too."
                    else "$name has no trained model yet — the Ask and Search tabs work already.",
                    Modifier.fillMaxWidth().padding(24.dp))
            }
            itemsIndexed(vm.messages, key = { _, m -> m.id }) { i, m ->
                val prev = vm.messages.getOrNull(i - 1)
                if (prev == null || dayLabel(prev.ts) != dayLabel(m.ts)) {
                    Box(Modifier.fillMaxWidth().padding(vertical = 8.dp), contentAlignment = Alignment.Center) {
                        Text(dayLabel(m.ts), style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant).padding(horizontal = 10.dp, vertical = 3.dp))
                    }
                }
                Bubble(m, name, onLongPress = { menuFor = m }, onOpenMedia = { url, isVideo ->
                    val a = api ?: return@Bubble
                    scope.launch {
                        runCatching {
                            val f = a.download(url, File(ctx.cacheDir, "shared/media-${m.id}${if (isVideo) ".mp4" else ".jpg"}"))
                            ctx.openFile(f, if (isVideo) "video/*" else "image/*")
                        }
                    }
                })
            }
            if (vm.typing) item { TypingDots(name) }
        }
        attachment?.let { uri ->
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                AsyncImage(model = uri, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.size(64.dp).clip(RoundedCornerShape(8.dp)))
                Hint("  Attached — add a message or just send", Modifier.weight(1f))
                IconButton(onClick = { attachment = null }) { Icon(Icons.Default.Close, "Remove") }
            }
        }
        Row(Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.Bottom) {
            IconButton(onClick = { picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo)) }) {
                Icon(Icons.Default.AddPhotoAlternate, "Photo or video")
            }
            OutlinedTextField(text, { text = it }, modifier = Modifier.weight(1f).heightIn(max = 140.dp),
                placeholder = { Text(if (canChat) "Message $name" else "Message (saved, no reply yet)") }, shape = RoundedCornerShape(24.dp))
            IconButton(enabled = !vm.sending && (text.isNotBlank() || attachment != null), onClick = {
                vm.send(text.trim(), attachment); text = ""; attachment = null
            }) { Icon(Icons.AutoMirrored.Filled.Send, "Send") }
        }
    }

    menuFor?.let { m ->
        AlertDialog(
            onDismissRequest = { menuFor = null },
            title = { Text("Message") },
            text = { Text(m.text.take(300)) },
            confirmButton = { TextButton(onClick = { ctx.copy(m.text); menuFor = null }) { Text("Copy") } },
            dismissButton = { TextButton(onClick = { vm.forget(m); menuFor = null }) { Text("Forget") } },
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Bubble(m: Msg, name: String, onLongPress: () -> Unit, onOpenMedia: (String, Boolean) -> Unit) {
    val mine = m.role == "user"
    val api = rememberApi()
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = if (mine) Arrangement.End else Arrangement.Start) {
        Column(
            Modifier.widthIn(max = 300.dp)
                .clip(RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp, bottomStart = if (mine) 18.dp else 4.dp, bottomEnd = if (mine) 4.dp else 18.dp))
                .background(if (mine) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant)
                .combinedClickable(onClick = {
                    m.media?.let { md -> if (md.kind != "local") onOpenMedia(md.url, md.kind == "video") }
                }, onLongClick = onLongPress)
                .padding(horizontal = 12.dp, vertical = 8.dp),
        ) {
            m.media?.let { md ->
                val model: Any? = if (md.kind == "local") Uri.parse(md.url) else api?.abs(md.url)
                Box(contentAlignment = Alignment.Center) {
                    AsyncImage(model = model, contentDescription = "media", contentScale = ContentScale.Crop,
                        modifier = Modifier.widthIn(max = 260.dp).heightIn(max = 320.dp).clip(RoundedCornerShape(12.dp)))
                    if (md.kind == "video") Icon(Icons.Default.PlayCircle, "Play", Modifier.size(48.dp))
                }
                if (m.text.isNotBlank()) Spacer(Modifier.size(4.dp))
            }
            if (m.text.isNotBlank()) Text(m.text, style = MaterialTheme.typography.bodyLarge)
            Row(Modifier.align(Alignment.End)) {
                if (m.via == "telegram") Hint("Telegram · ")
                Hint(timeLabel(m.ts))
            }
        }
    }
}

@Composable
private fun TypingDots(name: String) {
    Row(Modifier.padding(8.dp)) {
        Text("$name is typing…", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary)
    }
}

private fun Context.copy(text: String) {
    (getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("message", text))
}
