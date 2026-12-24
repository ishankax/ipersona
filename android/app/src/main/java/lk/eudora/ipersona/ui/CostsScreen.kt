package lk.eudora.ipersona.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import lk.eudora.ipersona.CostsResponse

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CostsScreen(onBack: () -> Unit) {
    val api = rememberApi()
    var costs by remember { mutableStateOf<CostsResponse?>(null) }
    var error by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { runCatching { api?.costs() }.onSuccess { costs = it }.onFailure { error = it.message ?: "Could not load" } }

    Scaffold(topBar = {
        TopAppBar(title = { Text("Costs") }, navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } })
    }) { pad ->
        val c = costs
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (c == null) { if (error.isBlank()) CircularProgressIndicator() else Text(error, color = MaterialTheme.colorScheme.error); return@Column }

            val ask = c.usage.firstOrNull { it.kind == "ask" }
            val monthVar = (ask?.cost ?: 0.0)
            val fixed = c.fixed.sumOf { it.usd_per_month }
            Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp)) {
                Text("This month", style = MaterialTheme.typography.titleMedium)
                Text(usd(fixed + monthVar), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.SemiBold)
                Hint("fixed ${usd(fixed)} + questions ${usd(monthVar)} — GPU time is billed by Vast.ai separately")
            } }

            c.openrouter?.let { o ->
                Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("OpenRouter (Ask answers)", style = MaterialTheme.typography.titleMedium)
                    Row { Text("Used ${usd(o.used)} of ${usd(o.total)}", Modifier.weight(1f)); Text("${usd(o.total - o.used)} left") }
                    LinearProgressIndicator(progress = { if (o.total > 0) (o.used / o.total).toFloat().coerceIn(0f, 1f) else 0f }, modifier = Modifier.fillMaxWidth())
                    Hint("${ask?.calls ?: 0} questions this month · about ${usd(if ((ask?.calls ?: 0) > 0) monthVar / ask!!.calls else 0.0006)} each")
                } }
            }

            Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Model server (GPU)", style = MaterialTheme.typography.titleMedium)
                Text(when {
                    !c.gpu.configured -> "Not set up"
                    c.gpu.reachable -> "On — billing about ${usd(c.gpu_hourly_usd)} per hour"
                    else -> "Off — costs nothing now"
                })
                Hint("Chat replies need it on. Ask, Search, Profile and Export work without it.")
            } }

            Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Fixed", style = MaterialTheme.typography.titleMedium)
                c.fixed.forEach { f -> Row { Text(f.name, Modifier.weight(1f)); Text("${usd(f.usd_per_month)}/month") } }
                Row { Text("Hugging Face (private models)", Modifier.weight(1f)); Text("free") }
            } }
        }
    }
}
