package lk.eudora.ipersona

import kotlinx.serialization.Serializable

@Serializable data class LastMsg(val role: String = "", val text: String = "", val ts: Long = 0, val media: Boolean = false)

@Serializable data class Person(
    val id: String,
    val name: String,
    val about: String = "",
    val photo: String = "",
    val can_chat: Boolean = false,
    val last: LastMsg? = null,
    val messages: Long = 0,
    val first_ts: Long = 0,
    val last_history_ts: Long = 0,
)

@Serializable data class PeopleResponse(val people: List<Person> = emptyList(), val default: String = "", val owner: String = "me")

@Serializable data class MediaRef(val kind: String = "", val url: String = "", val caption: String = "")

@Serializable data class Msg(
    val id: Long = 0,
    val ts: Long = 0,
    val role: String = "user",
    val text: String = "",
    val via: String = "",
    val media: MediaRef? = null,
)

@Serializable data class HistoryResponse(val persona: String = "", val messages: List<Msg> = emptyList(), val more: Boolean = false)

@Serializable data class ReplyPart(val text: String = "", val pauseMs: Long = 0)

@Serializable data class ChatResponse(
    val parts: List<ReplyPart> = emptyList(),
    val media: MediaRef? = null,
    val note: String? = null,
    val error: String? = null,
    val message: String? = null,
)

@Serializable data class UploadResponse(val id: String = "", val kind: String = "", val url: String = "", val error: String? = null)

@Serializable data class Excerpt(val n: Int = 0, val ts: Long = 0, val text: String = "")

@Serializable data class AskStep(val tool: String = "", val args: String = "", val summary: String = "")
@Serializable data class AskSource(val kind: String = "msg", val id: Long = 0, val ts: Long = 0, val text: String = "", val chat_id: String = "")

@Serializable data class AskResponse(
    val answer: String = "",
    val error: String? = null,
    val model: String = "",
    val cost: Double = 0.0,
    val steps: List<AskStep> = emptyList(),
    val sources: List<AskSource> = emptyList(),
    val excerpts: List<Excerpt> = emptyList(),
)

@Serializable data class Cursor(val ts: Long = 0, val id: Long = 0)
@Serializable data class FoundMsg(val id: Long = 0, val ts: Long = 0, val who: String = "", val text: String = "", val via: String = "")
@Serializable data class FindResponse(val total: Long = 0, val first_ts: Long = 0, val last_ts: Long = 0, val next: Cursor? = null, val results: List<FoundMsg> = emptyList())
@Serializable data class MeaningHit(val id: Long = 0, val ts: Long = 0, val end_ts: Long = 0, val chat_id: String = "", val text: String = "", val score: Double = 0.0)
@Serializable data class MeaningResponse(val results: List<MeaningHit> = emptyList())
@Serializable data class AroundResponse(val anchor: Long = 0, val messages: List<FoundMsg> = emptyList())

@Serializable data class SearchHit(val ts: Long = 0, val text: String = "")
@Serializable data class SearchResponse(val results: List<SearchHit> = emptyList())

@Serializable data class Fact(val id: Long = 0, val text: String = "", val source: String = "")
@Serializable data class Stats(val messages: Long = 0, val sessions: Long = 0, val first_ts: Long = 0, val last_ts: Long = 0, val live_messages: Long = 0)

@Serializable data class Profile(
    val id: String = "",
    val name: String = "",
    val about: String = "",
    val photo: String = "",
    val can_chat: Boolean = false,
    val mood: String = "",
    val paused: Boolean = false,
    val stats: Stats = Stats(),
    val style_card: String = "",
    val facts: List<Fact> = emptyList(),
    val bio: String = "",
    val bio_ts: Long = 0,
    val bio_model: String = "",
)

@Serializable data class BioResponse(val bio: String = "", val model: String = "", val words: Int = 0, val sinhala: Double = 0.0, val cost: Double = 0.0, val error: String? = null)

@Serializable data class Usage(val kind: String = "", val calls: Long = 0, val cost: Double? = 0.0, val tin: Long? = 0, val tout: Long? = 0)
@Serializable data class OpenRouter(val total: Double = 0.0, val used: Double = 0.0)
@Serializable data class Gpu(val configured: Boolean = false, val reachable: Boolean = false)
@Serializable data class Fixed(val name: String = "", val usd_per_month: Double = 0.0)

@Serializable data class CostsResponse(
    val month_start: Long = 0,
    val usage: List<Usage> = emptyList(),
    val openrouter: OpenRouter? = null,
    val gpu: Gpu = Gpu(),
    val fixed: List<Fixed> = emptyList(),
    val gpu_hourly_usd: Double = 0.0,
)

@Serializable data class StatusResponse(val store: String = "", val gpu: Gpu = Gpu(), val ask: Boolean = false)
