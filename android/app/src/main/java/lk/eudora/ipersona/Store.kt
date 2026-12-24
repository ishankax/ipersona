package lk.eudora.ipersona

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import java.io.File

/** Server URL + password (encrypted on the phone), and an offline copy of each chat. */
class Store(private val ctx: Context) {
    private val prefs: SharedPreferences = runCatching {
        val key = MasterKey.Builder(ctx).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(ctx, "ipersona_secure", key,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
    }.getOrElse { ctx.getSharedPreferences("ipersona_plain", Context.MODE_PRIVATE) }

    var serverUrl: String
        get() = prefs.getString("server", DEFAULT_SERVER) ?: DEFAULT_SERVER
        set(v) = prefs.edit().putString("server", v.trim().trimEnd('/')).apply()

    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(v) = prefs.edit().putString("token", v.trim()).apply()

    var lastPersona: String
        get() = prefs.getString("last_persona", "") ?: ""
        set(v) = prefs.edit().putString("last_persona", v).apply()

    fun logout() = prefs.edit().remove("token").apply()

    private val json = Json { ignoreUnknownKeys = true }
    private fun cacheFile(persona: String) = File(ctx.filesDir, "chat-cache/$persona.json")

    fun cachedChat(persona: String): List<Msg> = runCatching {
        json.decodeFromString(ListSerializer(Msg.serializer()), cacheFile(persona).readText())
    }.getOrDefault(emptyList())

    fun saveChat(persona: String, msgs: List<Msg>) {
        runCatching {
            val f = cacheFile(persona); f.parentFile?.mkdirs()
            f.writeText(json.encodeToString(ListSerializer(Msg.serializer()), msgs.takeLast(300)))
        }
    }

    fun clearCache() { File(ctx.filesDir, "chat-cache").deleteRecursively() }

    companion object { const val DEFAULT_SERVER = "https://ipersona-bot.nuwan.workers.dev" }
}
