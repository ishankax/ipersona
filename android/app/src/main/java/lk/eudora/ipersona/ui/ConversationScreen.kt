package lk.eudora.ipersona.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import lk.eudora.ipersona.FoundMsg

/** The full conversation around a search result or an Ask source, scrolled to it and marked. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConversationScreen(personaId: String, name: String, target: ConvTarget, onBack: () -> Unit) {
    val api = rememberApi()
    val scope = rememberCoroutineScope()
    var msgs by remember { mutableStateOf<List<FoundMsg>>(emptyList()) }
    var anchor by remember { mutableLongStateOf(0L) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var moreOlder by remember { mutableStateOf(true) }
    var moreNewer by remember { mutableStateOf(true) }
    val list = rememberLazyListState()

    LaunchedEffect(target) {
        val a = api ?: return@LaunchedEffect
        runCatching { a.around(personaId, target.id, target.chatId, target.ts, 30, 30) }
            .onSuccess { r ->
                msgs = r.messages; anchor = r.anchor
                val i = r.messages.indexOfFirst { it.id == r.anchor }
                if (i > 0) list.scrollToItem(i + 1, -200)
            }.onFailure { error = it.message ?: "Could not load" }
        loading = false
    }
    fun older() {
        val a = api ?: return; val first = msgs.firstOrNull() ?: return
        scope.launch {
            runCatching { a.around(personaId, first.id, older = 50, newer = 0) }.onSuccess { r ->
                val add = r.messages.filter { m -> msgs.none { it.id == m.id } }
                moreOlder = add.isNotEmpty(); msgs = add + msgs; list.scrollToItem(add.size + 1)
            }
        }
    }
    fun newer() {
        val a = api ?: return; val last = msgs.lastOrNull() ?: return
        scope.launch {
            runCatching { a.around(personaId, last.id, older = 0, newer = 50) }.onSuccess { r ->
                val add = r.messages.filter { m -> msgs.none { it.id == m.id } }
                moreNewer = add.isNotEmpty(); msgs = msgs + add
            }
        }
    }

    Scaffold(topBar = {
        TopAppBar(title = { Column { Text(name); if (msgs.isNotEmpty()) Hint(dayLabel(msgs.first().ts)) } },
            navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } })
    }) { pad ->
        if (loading) { Box(Modifier.padding(pad).fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }; return@Scaffold }
        if (error.isNotBlank()) { Text(error, Modifier.padding(pad).padding(16.dp), color = MaterialTheme.colorScheme.error); return@Scaffold }
        LazyColumn(state = list, modifier = Modifier.padding(pad).fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(8.dp)) {
            item { if (moreOlder) TextButton(onClick = { older() }, modifier = Modifier.fillMaxWidth()) { Text("Load earlier messages") } }
            itemsIndexed(msgs, key = { _, m -> m.id }) { i, m ->
                val prev = msgs.getOrNull(i - 1)
                if (prev == null || dayLabel(prev.ts) != dayLabel(m.ts)) {
                    Box(Modifier.fillMaxWidth().padding(vertical = 6.dp), contentAlignment = Alignment.Center) {
                        Text(dayLabel(m.ts), style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant).padding(horizontal = 10.dp, vertical = 3.dp))
                    }
                }
                val mine = m.who == "me"
                val marked = m.id == anchor
                Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = if (mine) Arrangement.End else Arrangement.Start) {
                    Column(Modifier.widthIn(max = 300.dp).clip(RoundedCornerShape(16.dp))
                        .background(when { marked -> MaterialTheme.colorScheme.tertiaryContainer; mine -> MaterialTheme.colorScheme.primaryContainer; else -> MaterialTheme.colorScheme.surfaceVariant })
                        .padding(horizontal = 12.dp, vertical = 8.dp)) {
                        SelectionContainer { Text(m.text, style = MaterialTheme.typography.bodyLarge) }
                        Hint(timeLabel(m.ts), Modifier.align(Alignment.End))
                    }
                }
            }
            item { if (moreNewer) TextButton(onClick = { newer() }, modifier = Modifier.fillMaxWidth()) { Text("Load later messages") } }
        }
    }
}
