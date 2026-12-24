package lk.eudora.ipersona.ui

import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.ManageSearch
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.QuestionAnswer
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import lk.eudora.ipersona.Profile

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PersonScreen(personaId: String, sharedMedia: Uri?, onSharedConsumed: () -> Unit, onBack: () -> Unit, onOpenConversation: (ConvTarget, String) -> Unit) {
    val api = rememberApi()
    val ctx = LocalContext.current
    var profile by remember { mutableStateOf<Profile?>(null) }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var reload by remember { mutableIntStateOf(0) }

    LaunchedEffect(personaId, reload) {
        ctx.app().store.lastPersona = personaId
        profile = runCatching { api?.profile(personaId) }.getOrNull() ?: profile
    }

    val name = profile?.name ?: personaId
    Scaffold(
        topBar = {
            TopAppBar(
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Avatar(name, profile?.photo ?: "", 36.dp)
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text(name)
                            val sub = when {
                                profile == null -> ""
                                profile?.paused == true -> "paused"
                                profile?.can_chat == false -> "memories only"
                                profile?.mood?.isNotBlank() == true -> "mood: ${profile?.mood}"
                                else -> "${"%,d".format(profile?.stats?.messages ?: 0)} messages"
                            }
                            if (sub.isNotBlank()) Hint(sub)
                        }
                    }
                },
            )
        },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(tab == 0, { tab = 0 }, { Icon(Icons.Default.Chat, null) }, label = { Text("Chat") })
                NavigationBarItem(tab == 1, { tab = 1 }, { Icon(Icons.Default.QuestionAnswer, null) }, label = { Text("Ask") })
                NavigationBarItem(tab == 2, { tab = 2 }, { Icon(Icons.Default.ManageSearch, null) }, label = { Text("Search") })
                NavigationBarItem(tab == 3, { tab = 3 }, { Icon(Icons.Default.Person, null) }, label = { Text("Profile") })
            }
        },
    ) { pad ->
        val m = Modifier.padding(pad).fillMaxSize()
        when (tab) {
            0 -> ChatTab(personaId, name, profile?.can_chat ?: true, sharedMedia, onSharedConsumed, m)
            1 -> AskTab(personaId, name, { t -> onOpenConversation(t, name) }, m)
            2 -> SearchTab(personaId, name, { t -> onOpenConversation(t, name) }, m)
            else -> ProfileTab(personaId, profile, onChanged = { reload++ }, modifier = m)
        }
    }
}
