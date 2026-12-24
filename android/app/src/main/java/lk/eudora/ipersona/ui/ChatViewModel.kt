package lk.eudora.ipersona.ui

import android.app.Application
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import lk.eudora.ipersona.IPersonaApp
import lk.eudora.ipersona.MediaRef
import lk.eudora.ipersona.Msg

/** One person's chat: the shared history (Telegram + app), sending, and replies that arrive
 *  line by line with typing pauses, like a real person texting. */
class ChatViewModel(app: Application) : AndroidViewModel(app) {
    private val ipa get() = getApplication<IPersonaApp>()
    var persona = ""; private set
    val messages = mutableStateListOf<Msg>()
    var typing by mutableStateOf(false); private set
    var sending by mutableStateOf(false); private set
    var loadingOlder by mutableStateOf(false); private set
    var hasMore by mutableStateOf(true); private set
    var error by mutableStateOf(""); private set
    var offline by mutableStateOf(false); private set
    private var localId = -1L

    fun open(id: String) {
        if (persona == id) return
        persona = id
        messages.clear(); messages.addAll(ipa.store.cachedChat(id))
        refresh()
    }

    fun refresh() {
        val api = ipa.api ?: return
        viewModelScope.launch {
            runCatching { api.history(persona) }
                .onSuccess { r ->
                    messages.clear(); messages.addAll(r.messages); hasMore = r.more; offline = false; error = ""
                    ipa.store.saveChat(persona, messages)
                }
                .onFailure { offline = true; error = "Offline — showing saved messages" }
        }
    }

    fun loadOlder() {
        val api = ipa.api ?: return
        if (loadingOlder || !hasMore || messages.isEmpty()) return
        loadingOlder = true
        viewModelScope.launch {
            runCatching { api.history(persona, before = messages.first().ts) }
                .onSuccess { r -> messages.addAll(0, r.messages); hasMore = r.more }
            loadingOlder = false
        }
    }

    fun send(text: String, attachment: Uri?) {
        val api = ipa.api ?: return
        if (sending || (text.isBlank() && attachment == null)) return
        sending = true; error = ""
        viewModelScope.launch {
            var uploadId: String? = null
            var mine: Msg? = null
            if (attachment != null) {
                // show it at once from the phone, upload in the background
                mine = Msg(id = localId--, ts = now(), role = "user", text = text, via = "app", media = MediaRef("local", attachment.toString()))
                messages.add(mine)
                val up = runCatching { api.upload(persona, ipa.contentResolver, attachment) }
                    .onFailure { error = "Upload failed: ${it.message}" }.getOrNull()
                if (up == null || up.id.isBlank()) { sending = false; return@launch }
                uploadId = up.id
                val i = messages.indexOf(mine)
                mine = mine.copy(media = MediaRef(if (up.kind == "video") "video" else "photo", up.url))
                if (i >= 0) messages[i] = mine
            } else {
                mine = Msg(id = localId--, ts = now(), role = "user", text = text, via = "app")
                messages.add(mine)
            }
            typing = true
            val r = runCatching { api.chat(persona, text, uploadId) }
            typing = false
            r.onSuccess { resp ->
                when {
                    resp.error != null -> error = resp.message ?: resp.error
                    resp.note != null -> error = resp.note
                    else -> {
                        for ((k, part) in resp.parts.withIndex()) {
                            if (k > 0) { typing = true; delay(part.pauseMs.coerceIn(400, 3500)); typing = false }
                            messages.add(Msg(id = localId--, ts = now(), role = "assistant", text = part.text, via = "app"))
                        }
                        resp.media?.let { messages.add(Msg(id = localId--, ts = now(), role = "assistant", text = it.caption, via = "app", media = it)) }
                    }
                }
            }.onFailure { error = it.message ?: "Could not send" }
            ipa.store.saveChat(persona, messages)
            sending = false
        }
    }

    /** Remove one message from the person's memory (server ids are positive). */
    fun forget(m: Msg) {
        val api = ipa.api ?: return
        messages.remove(m)
        if (m.id > 0) viewModelScope.launch { runCatching { api.forget(persona, "m${m.id}") } ; ipa.store.saveChat(persona, messages) }
    }

    fun clearError() { error = "" }
    private fun now() = System.currentTimeMillis() / 1000
}
