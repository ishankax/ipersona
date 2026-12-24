package lk.eudora.ipersona.ui

import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import lk.eudora.ipersona.Person

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PeopleScreen(sharedMedia: Uri?, onOpen: (String) -> Unit, onCosts: () -> Unit, onLogout: () -> Unit) {
    val api = rememberApi()
    var people by remember { mutableStateOf<List<Person>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var filter by remember { mutableStateOf("") }
    var gpuUp by remember { mutableStateOf<Boolean?>(null) }
    val scope = rememberCoroutineScope()

    fun load() {
        val a = api ?: return
        loading = true
        scope.launch {
            runCatching { a.people() }.onSuccess { people = it.people; error = "" }.onFailure { error = it.message ?: "Could not load" }
            runCatching { a.status() }.onSuccess { gpuUp = it.gpu.reachable }
            loading = false
        }
    }
    LaunchedEffect(Unit) { load() }

    Scaffold(topBar = {
        TopAppBar(
            title = { Text("iPersona") },
            actions = {
                IconButton(onClick = { load() }) { Icon(Icons.Default.Refresh, "Refresh") }
                IconButton(onClick = onCosts) { Icon(Icons.Default.Payments, "Costs") }
                IconButton(onClick = onLogout) { Icon(Icons.AutoMirrored.Filled.Logout, "Sign out") }
            },
        )
    }) { pad ->
        PullToRefreshBox(isRefreshing = loading, onRefresh = { load() }, modifier = Modifier.padding(pad).fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize()) {
                if (sharedMedia != null) item {
                    Card(Modifier.fillMaxWidth().padding(12.dp)) {
                        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Image, null); Spacer(Modifier.width(8.dp))
                            Text("Pick who to send the shared photo or video to.")
                        }
                    }
                }
                item {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(filter, { filter = it }, singleLine = true, placeholder = { Text("Find a person") },
                            leadingIcon = { Icon(Icons.Default.Search, null) }, modifier = Modifier.weight(1f))
                    }
                    Row(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AssistChip(onClick = { load() }, label = {
                            Text(when (gpuUp) { true -> "Model server: on"; false -> "Model server: off"; null -> "Model server: …" })
                        })
                    }
                    if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(12.dp))
                }
                val shown = people.filter { filter.isBlank() || it.name.contains(filter, ignoreCase = true) }
                items(shown, key = { it.id }) { p ->
                    PersonRow(p) { onOpen(p.id) }
                    HorizontalDivider(Modifier.padding(start = 76.dp))
                }
                if (!loading && people.isEmpty() && error.isBlank()) item { Hint("No people yet.", Modifier.padding(24.dp)) }
            }
            if (loading && people.isEmpty()) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        }
    }
}

@Composable
private fun PersonRow(p: Person, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Avatar(p.name, p.photo, 52.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(p.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text(shortAgo(p.last?.ts ?: 0), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val preview = p.last?.let { (if (it.role == "user") "You: " else "") + (if (it.media && it.text.isBlank()) "📷 Photo" else it.text) }
                ?: "${"%,d".format(p.messages)} messages · since ${dateLabel(p.first_ts)}"
            Text(preview.replace("\n", " "), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (!p.can_chat) Text("memories only · not trained (too little chat)", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.tertiary)
        }
    }
}
