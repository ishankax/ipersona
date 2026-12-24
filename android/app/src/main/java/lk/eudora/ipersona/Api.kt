package lk.eudora.ipersona

import android.content.ContentResolver
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okio.BufferedSink
import okio.source
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(val code: Int, message: String) : IOException(message)

/** Exchanges a one-time 6-digit pairing code (made on the Mac with bot/pair.sh) for the password. */
suspend fun pairWithCode(server: String, code: String): String = withContext(Dispatchers.IO) {
    val json = Json { ignoreUnknownKeys = true }
    val body = buildJsonObject { put("code", code) }.toString().toRequestBody("application/json; charset=utf-8".toMediaType())
    val client = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()
    client.newCall(Request.Builder().url(server.trim().trimEnd('/') + "/app/pair").post(body).build()).execute().use { r ->
        val text = r.body?.string() ?: ""
        val o = runCatching { json.parseToJsonElement(text) as kotlinx.serialization.json.JsonObject }.getOrNull()
        val token = o?.get("token")?.toString()?.trim('"')
        if (!r.isSuccessful || token.isNullOrBlank()) throw ApiException(r.code, o?.get("error")?.toString()?.trim('"') ?: "Pairing failed (${r.code})")
        token
    }
}

/** Talks to the Cloudflare Worker's /app/api/v2. Every call carries the password as a Bearer token. */
class Api(private val baseUrl: String, private val token: String) {
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false; coerceInputValues = true }

    val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(300, TimeUnit.SECONDS)        // a waking GPU or a long /ask can take minutes
        .writeTimeout(300, TimeUnit.SECONDS)
        .addInterceptor { chain ->
            val req = chain.request()
            // only our own server gets the password
            if (req.url.host == baseUrl.toHttpUrl().host) {
                chain.proceed(req.newBuilder().header("Authorization", "Bearer $token").build())
            } else chain.proceed(req)
        }
        .build()

    fun abs(path: String): String = if (path.startsWith("http")) path else baseUrl.trimEnd('/') + path

    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private suspend fun get(path: String, params: Map<String, String> = emptyMap()): String = withContext(Dispatchers.IO) {
        val url = abs("/app/api/v2/$path").toHttpUrl().newBuilder().apply { params.forEach { (k, v) -> addQueryParameter(k, v) } }.build()
        client.newCall(Request.Builder().url(url).build()).execute().use { r ->
            val body = r.body?.string() ?: ""
            if (!r.isSuccessful) throw ApiException(r.code, errorText(body, r.code))
            body
        }
    }

    private suspend fun post(path: String, body: RequestBody, params: Map<String, String> = emptyMap(), allowError: Boolean = false): String = withContext(Dispatchers.IO) {
        val url = abs("/app/api/v2/$path").toHttpUrl().newBuilder().apply { params.forEach { (k, v) -> addQueryParameter(k, v) } }.build()
        client.newCall(Request.Builder().url(url).post(body).build()).execute().use { r ->
            val text = r.body?.string() ?: ""
            if (!r.isSuccessful && !allowError) throw ApiException(r.code, errorText(text, r.code))
            text
        }
    }

    private fun errorText(body: String, code: Int): String = when (code) {
        401 -> "Wrong password"
        else -> runCatching {
            val o = json.parseToJsonElement(body) as kotlinx.serialization.json.JsonObject
            (o["message"] ?: o["error"])?.toString()?.trim('"') ?: "Error $code"
        }.getOrDefault("Error $code")
    }

    suspend fun people(): PeopleResponse = json.decodeFromString(get("people"))
    suspend fun status(): StatusResponse = json.decodeFromString(get("status"))
    suspend fun history(persona: String, before: Long = 0, limit: Int = 60): HistoryResponse =
        json.decodeFromString(get("history", mapOf("persona" to persona, "limit" to "$limit", "before" to "$before")))

    suspend fun chat(persona: String, text: String, uploadId: String?): ChatResponse {
        val body = buildJsonObject {
            put("persona", persona); put("text", text)
            if (uploadId != null) put("upload_id", uploadId)
        }.toString().toRequestBody(jsonType)
        return json.decodeFromString(post("chat", body, allowError = true))
    }

    /** Streams a picked photo/video from the phone to the server without loading it into memory. */
    suspend fun upload(persona: String, resolver: ContentResolver, uri: Uri): UploadResponse {
        val mime = resolver.getType(uri) ?: "application/octet-stream"
        val size = runCatching { resolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L }.getOrDefault(-1L)
        val body = object : RequestBody() {
            override fun contentType() = mime.toMediaType()
            override fun contentLength() = size
            override fun writeTo(sink: BufferedSink) {
                resolver.openInputStream(uri)?.use { sink.writeAll(it.source()) } ?: throw IOException("cannot read the file")
            }
        }
        return json.decodeFromString(post("upload", body, mapOf("persona" to persona)))
    }

    suspend fun setPhoto(persona: String, resolver: ContentResolver, uri: Uri) {
        val mime = resolver.getType(uri) ?: "image/jpeg"
        val bytes = withContext(Dispatchers.IO) { resolver.openInputStream(uri)?.use { it.readBytes() } } ?: throw IOException("cannot read the image")
        post("photo", bytes.toRequestBody(mime.toMediaType()), mapOf("persona" to persona))
    }

    suspend fun ask(persona: String, question: String): AskResponse {
        val body = buildJsonObject { put("persona", persona); put("question", question) }.toString().toRequestBody(jsonType)
        return json.decodeFromString(post("ask", body))
    }

    suspend fun search(persona: String, q: String): SearchResponse = json.decodeFromString(get("search", mapOf("persona" to persona, "q" to q)))

    /** Every message containing all the words, newest first (WhatsApp-style), with the total. */
    suspend fun find(persona: String, q: String, who: String, from: Long, to: Long, before: Cursor?): FindResponse {
        val p = mutableMapOf("persona" to persona, "q" to q, "who" to who, "limit" to "50")
        if (from > 0) p["from"] = "$from"
        if (to > 0) p["to"] = "$to"
        if (before != null) { p["before_ts"] = "${before.ts}"; p["before_id"] = "${before.id}" }
        return json.decodeFromString(get("find", p))
    }

    suspend fun meaning(persona: String, q: String, from: Long, to: Long): MeaningResponse {
        val p = mutableMapOf("persona" to persona, "q" to q)
        if (from > 0) p["from"] = "$from"
        if (to > 0) p["to"] = "$to"
        return json.decodeFromString(get("meaning", p))
    }

    /** The conversation around a message (or around a time in a chat). */
    suspend fun around(persona: String, id: Long = 0, chatId: String = "", ts: Long = 0, older: Int = 30, newer: Int = 30): AroundResponse {
        val p = mutableMapOf("persona" to persona, "older" to "$older", "newer" to "$newer")
        if (id > 0) p["id"] = "$id" else { p["chat_id"] = chatId; p["ts"] = "$ts" }
        return json.decodeFromString(get("around", p))
    }
    suspend fun profile(persona: String): Profile = json.decodeFromString(get("profile", mapOf("persona" to persona)))

    suspend fun saveProfile(persona: String, name: String? = null, about: String? = null, mood: String? = null, paused: Boolean? = null) {
        val body = buildJsonObject {
            put("persona", persona)
            if (name != null) put("display_name", name)
            if (about != null) put("about", about)
            if (mood != null) put("mood", mood)
            if (paused != null) put("paused", paused)
        }.toString().toRequestBody(jsonType)
        post("profile", body)
    }

    suspend fun addFact(persona: String, text: String) {
        post("fact", buildJsonObject { put("persona", persona); put("text", text) }.toString().toRequestBody(jsonType))
    }

    suspend fun forget(persona: String, ref: String): String {
        val t = post("forget", buildJsonObject { put("persona", persona); put("ref", ref) }.toString().toRequestBody(jsonType))
        return runCatching { (json.parseToJsonElement(t) as kotlinx.serialization.json.JsonObject)["result"].toString().trim('"') }.getOrDefault("done")
    }

    suspend fun costs(): CostsResponse = json.decodeFromString(get("costs"))

    /** (Re)writes the person's Sinhala biography on the server — 1–3 minutes. */
    suspend fun generateBio(persona: String): BioResponse =
        json.decodeFromString(post("bio", ByteArray(0).toRequestBody(null), mapOf("persona" to persona), allowError = true))

    /** Downloads an export into the app cache (shared via the system share sheet afterwards). */
    suspend fun export(persona: String, scope: String, format: String, dir: File): File = withContext(Dispatchers.IO) {
        val url = abs("/app/api/v2/export").toHttpUrl().newBuilder()
            .addQueryParameter("persona", persona).addQueryParameter("scope", scope).addQueryParameter("format", format).build()
        client.newCall(Request.Builder().url(url).build()).execute().use { r ->
            if (!r.isSuccessful) throw ApiException(r.code, "Export failed (${r.code})")
            dir.mkdirs()
            val name = "ipersona-$persona-$scope.${if (format == "json") "jsonl" else "txt"}"
            val f = File(dir, name)
            r.body!!.byteStream().use { input -> f.outputStream().use { input.copyTo(it) } }
            f
        }
    }

    /** Downloads a media file (for opening videos in the phone's player). */
    suspend fun download(path: String, dest: File): File = withContext(Dispatchers.IO) {
        client.newCall(Request.Builder().url(abs(path)).build()).execute().use { r ->
            if (!r.isSuccessful) throw ApiException(r.code, "Download failed (${r.code})")
            dest.parentFile?.mkdirs()
            r.body!!.byteStream().use { input -> dest.outputStream().use { input.copyTo(it) } }
            dest
        }
    }
}
