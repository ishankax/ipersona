package lk.eudora.ipersona.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.layout.Row
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.TextButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.sp
import lk.eudora.ipersona.pairWithCode
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable
fun LoginScreen(onLoggedIn: () -> Unit) {
    val ctx = LocalContext.current
    val app = ctx.app()
    var server by remember { mutableStateOf(app.store.serverUrl) }
    var password by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var usePassword by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val clipboard = LocalClipboardManager.current

    fun signIn(tokenProvider: suspend () -> String) {
        busy = true; error = ""
        scope.launch {
            runCatching {
                val token = tokenProvider()
                app.login(server, token).status()
            }.onSuccess { onLoggedIn() }
             .onFailure { app.logout(); error = it.message ?: "Could not connect" }
            busy = false
        }
    }

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().padding(24.dp),
        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text("iPersona", style = MaterialTheme.typography.headlineLarge)
        Spacer(Modifier.height(8.dp))
        Hint("Your private chats, people and memories.")
        Spacer(Modifier.height(32.dp))
        OutlinedTextField(server, { server = it }, label = { Text("Server") }, singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
        if (!usePassword) {
            OutlinedTextField(code, { v -> code = v.filter { it.isDigit() }.take(6) }, label = { Text("6-digit pairing code") }, singleLine = true,
                textStyle = MaterialTheme.typography.headlineSmall.copy(textAlign = TextAlign.Center, letterSpacing = 8.sp),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword), modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(4.dp))
            Hint("On the Mac run: bash ~/ai-sand/ipersona/bot/pair.sh — or ask Claude for a code. Valid 10 minutes, once.")
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(password, { password = it }, label = { Text("Password (ADMIN_TOKEN)") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), modifier = Modifier.weight(1f))
                IconButton(onClick = { clipboard.getText()?.text?.trim()?.let { password = it } }) { Icon(Icons.Default.ContentPaste, "Paste") }
            }
        }
        if (error.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
        }
        Spacer(Modifier.height(20.dp))
        Button(
            enabled = !busy && server.isNotBlank() && (if (usePassword) password.isNotBlank() else code.length == 6),
            onClick = { if (usePassword) signIn { password } else signIn { pairWithCode(server, code) } },
            modifier = Modifier.fillMaxWidth().height(48.dp),
        ) { if (busy) CircularProgressIndicator(Modifier.height(20.dp)) else Text("Sign in") }
        TextButton(onClick = { usePassword = !usePassword; error = "" }) {
            Text(if (usePassword) "Use a pairing code instead" else "Use the password instead")
        }
        Spacer(Modifier.height(16.dp))
        Hint("You stay signed in; the login is stored encrypted on this phone.")
    }
}
