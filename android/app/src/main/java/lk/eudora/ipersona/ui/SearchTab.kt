package lk.eudora.ipersona.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.DateRangePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDateRangePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import lk.eudora.ipersona.Cursor
import lk.eudora.ipersona.FoundMsg
import lk.eudora.ipersona.MeaningHit

/** Where a search result opens in the conversation viewer. */
data class ConvTarget(val id: Long = 0, val chatId: String = "", val ts: Long = 0)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SearchTab(personaId: String, name: String, onOpen: (ConvTarget) -> Unit, modifier: Modifier) {
    val api = rememberApi()
    val scope = rememberCoroutineScope()
    var q by rememberSaveable(personaId) { mutableStateOf("") }
    var mode by rememberSaveable { mutableStateOf("words") }          // words | meaning
    var who by rememberSaveable { mutableStateOf("any") }             // any | her | me
    var from by remember { mutableLongStateOf(0L) }
    var to by remember { mutableLongStateOf(0L) }
    var showDates by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var searched by remember { mutableStateOf("") }
    var total by remember { mutableLongStateOf(0L) }
    var span by remember { mutableStateOf("") }
    var hits by remember(personaId) { mutableStateOf<List<FoundMsg>>(emptyList()) }
    var next by remember { mutableStateOf<Cursor?>(null) }
    var meaningHits by remember(personaId) { mutableStateOf<List<MeaningHit>>(emptyList()) }
    var error by remember { mutableStateOf("") }
    val list = rememberLazyListState()

    fun run() {
        val a = api ?: return
        val text = q.trim(); if (text.isBlank()) return
        busy = true; error = ""
        scope.launch {
            runCatching {
                if (mode == "words") {
                    val r = a.find(personaId, text, who, from, to, null)
                    hits = r.results; next = r.next; total = r.total; meaningHits = emptyList()
                    span = if (r.total > 0) "${dateLabel(r.first_ts)} – ${dateLabel(r.last_ts)}" else ""
                } else {
                    val r = a.meaning(personaId, text, from, to)
                    meaningHits = r.results; hits = emptyList(); next = null; total = r.results.size.toLong(); span = ""
                }
                searched = text
            }.onFailure { error = it.message ?: "Search failed" }
            busy = false
            list.scrollToItem(0)
        }
    }
    fun more() {
        val a = api ?: return
        val c = next ?: return
        if (busy) return
        busy = true
        scope.launch {
            runCatching { a.find(personaId, searched, who, from, to, c) }.onSuccess { r -> hits = hits + r.results; next = r.next }
            busy = false
        }
    }
    val nearEnd by remember { derivedStateOf { val l = list.layoutInfo; l.totalItemsCount > 0 && (l.visibleItemsInfo.lastOrNull()?.index ?: 0) >= l.totalItemsCount - 5 } }
    LaunchedEffect(nearEnd) { if (nearEnd && next != null) more() }

    Column(modifier.imePadding()) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row {
                OutlinedTextField(q, { q = it }, singleLine = true, modifier = Modifier.weight(1f),
                    placeholder = { Text(if (mode == "words") "Words — any spelling, Sinhala or English letters" else "Describe what you're looking for") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { run() }))
                IconButton(onClick = { run() }) { Icon(Icons.Default.Search, "Search") }
            }
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                SegmentedButton(mode == "words", { mode = "words" }, SegmentedButtonDefaults.itemShape(0, 2)) { Text("Exact words") }
                SegmentedButton(mode == "meaning", { mode = "meaning" }, SegmentedButtonDefaults.itemShape(1, 2)) { Text("By meaning") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                if (mode == "words") {
                    FilterChip(who == "any", { who = "any" }, label = { Text("Anyone") })
                    FilterChip(who == "her", { who = "her" }, label = { Text(name.split(" ").first()) })
                    FilterChip(who == "me", { who = "me" }, label = { Text("Me") })
                }
                FilterChip(from > 0 || to > 0, { showDates = true }, label = {
                    Text(if (from > 0 || to > 0) "${dateLabel(from)} – ${if (to > 0) dateLabel(to - 1) else "now"}" else "Any date")
                }, leadingIcon = { Icon(Icons.Default.DateRange, null) })
            }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(12.dp))
        if (searched.isNotBlank() && !busy) {
            Hint(when {
                mode == "meaning" -> "${meaningHits.size} closest conversations — tap to open"
                total == 0L -> "No messages contain “$searched”. Try another spelling, fewer words, or By meaning."
                else -> "${"%,d".format(total)} messages · $span — newest first, tap to open"
            }, Modifier.padding(horizontal = 12.dp))
        }
        LazyColumn(state = list, modifier = Modifier.fillMaxWidth().weight(1f), contentPadding = androidx.compose.foundation.layout.PaddingValues(12.dp)) {
            items(hits, key = { it.id }) { h ->
                Card(Modifier.fillMaxWidth().padding(bottom = 8.dp).clickable { onOpen(ConvTarget(id = h.id)) }) {
                    Column(Modifier.padding(12.dp)) {
                        Row {
                            Text(if (h.who == "her") name else "You", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary, modifier = Modifier.weight(1f))
                            Hint(dateTimeLabel(h.ts))
                        }
                        Text(highlight(h.text, searched), style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
            items(meaningHits, key = { "c" + it.id }) { c ->
                Card(Modifier.fillMaxWidth().padding(bottom = 8.dp).clickable { onOpen(ConvTarget(chatId = c.chat_id, ts = c.ts)) }) {
                    Column(Modifier.padding(12.dp)) {
                        Hint(dateTimeLabel(c.ts))
                        Text(c.text, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            if (next != null) item { Hint("Loading more…", Modifier.padding(12.dp)) }
        }
    }

    if (showDates) {
        val state = rememberDateRangePickerState(
            initialSelectedStartDateMillis = if (from > 0) from * 1000 else null,
            initialSelectedEndDateMillis = if (to > 0) (to - 86_400) * 1000 else null)
        AlertDialog(
            onDismissRequest = { showDates = false },
            confirmButton = { TextButton(onClick = {
                from = (state.selectedStartDateMillis ?: 0L) / 1000
                to = state.selectedEndDateMillis?.let { it / 1000 + 86_400 } ?: if (from > 0) from + 86_400 else 0
                showDates = false; if (q.isNotBlank()) run()
            }) { Text("Apply") } },
            dismissButton = { TextButton(onClick = { from = 0; to = 0; showDates = false; if (q.isNotBlank()) run() }) { Text("Any date") } },
            text = { DateRangePicker(state = state, title = null, headline = null, showModeToggle = true, modifier = Modifier.fillMaxWidth()) },
        )
    }
}

/** Bold every occurrence of the searched words (case-insensitive; prefix, like the search). */
fun highlight(text: String, query: String): AnnotatedString {
    val words = query.lowercase().split(Regex("\\s+")).filter { it.length >= 2 }
    if (words.isEmpty()) return AnnotatedString(text)
    val lower = text.lowercase()
    val marks = BooleanArray(text.length)
    for (w in words) {
        var i = lower.indexOf(w)
        while (i >= 0) { for (k in i until minOf(text.length, i + w.length)) marks[k] = true; i = lower.indexOf(w, i + 1) }
    }
    return buildAnnotatedString {
        var i = 0
        while (i < text.length) {
            val on = marks[i]; var j = i
            while (j < text.length && marks[j] == on) j++
            if (on) withStyle(SpanStyle(fontWeight = FontWeight.Bold, background = Color(0x55FFD54F))) { append(text.substring(i, j)) } else append(text.substring(i, j))
            i = j
        }
    }
}
