package lk.eudora.ipersona.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import lk.eudora.ipersona.AskResponse

private data class QA(val q: String, val a: AskResponse)

@Composable
fun AskTab(personaId: String, name: String, onOpen: (ConvTarget) -> Unit, modifier: Modifier) {
    val api = rememberApi()
    val scope = rememberCoroutineScope()
    var question by rememberSaveable(personaId) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val answers = remember(personaId) { mutableStateListOf<QA>() }
    var error by remember { mutableStateOf("") }

    fun ask(q: String) {
        val a = api ?: return
        if (q.isBlank() || busy) return
        busy = true; error = ""
        scope.launch {
            runCatching { a.ask(personaId, q.trim()) }
                .onSuccess { answers.add(0, QA(q.trim(), it)); question = "" }
                .onFailure { error = it.message ?: "Could not ask" }
            busy = false
        }
    }

    Column(modifier.imePadding()) {
        Column(Modifier.padding(12.dp)) {
            OutlinedTextField(question, { question = it }, modifier = Modifier.fillMaxWidth(), minLines = 2,
                label = { Text("Ask anything about your chats with $name") })
            Row(Modifier.padding(top = 8.dp)) {
                Button(onClick = { ask(question) }, enabled = !busy && question.isNotBlank()) {
                    if (busy) CircularProgressIndicator(Modifier.height(18.dp)) else Text("Ask")
                }
            }
            if (answers.isEmpty()) {
                Spacer(Modifier.height(8.dp))
                Hint("Frank, uncensored answers. It searches every message, counts exactly, and shows its sources — tap one to open the conversation. About 0.1–0.5 ¢ per question.")
                listOf("When did she first mention Kandy?", "How many messages contain adarei, per year?", "What does she usually call me?", "How did our chats change over the years?")
                    .forEach { s -> SuggestionChip(onClick = { question = s }, label = { Text(s) }, modifier = Modifier.padding(top = 4.dp)) }
            }
            if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        }
        LazyColumn(Modifier.fillMaxWidth().weight(1f), contentPadding = androidx.compose.foundation.layout.PaddingValues(12.dp)) {
            items(answers) { qa -> AnswerCard(qa, onOpen) }
        }
    }
}

@Composable
private fun AnswerCard(qa: QA, onOpen: (ConvTarget) -> Unit) {
    var showSrc by remember { mutableStateOf(false) }
    Card(Modifier.fillMaxWidth().padding(bottom = 12.dp)) {
        Column(Modifier.padding(14.dp)) {
            Text(qa.q, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.height(6.dp))
            SelectionContainer {
                Text(qa.a.answer.ifBlank { "Could not answer: ${qa.a.error ?: "unknown error"}" }, style = MaterialTheme.typography.bodyLarge)
            }
            Spacer(Modifier.height(6.dp))
            val how = qa.a.steps.joinToString(" → ") { it.tool }
            Hint("${qa.a.model.removePrefix("hosted: ")} · ${if (how.isNotBlank()) "$how · " else ""}${usd(qa.a.cost)}")
            if (qa.a.sources.isNotEmpty()) {
                TextButton(onClick = { showSrc = !showSrc }) { Text(if (showSrc) "Hide sources" else "Sources (${qa.a.sources.size}) — tap to open") }
                if (showSrc) qa.a.sources.forEach { s ->
                    Column(Modifier.fillMaxWidth().clickable {
                        onOpen(if (s.kind == "chunk") ConvTarget(chatId = s.chat_id, ts = s.ts) else ConvTarget(id = s.id))
                    }.padding(vertical = 6.dp)) {
                        Text(dateTimeLabel(s.ts), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                        Text(s.text.take(300), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}
