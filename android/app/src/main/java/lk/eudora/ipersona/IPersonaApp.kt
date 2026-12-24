package lk.eudora.ipersona

import android.app.Application
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.decode.VideoFrameDecoder
import coil.disk.DiskCache
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient

class IPersonaApp : Application(), ImageLoaderFactory {
    lateinit var store: Store
    @Volatile var api: Api? = null

    override fun onCreate() {
        super.onCreate()
        store = Store(this)
        if (store.token.isNotBlank()) api = Api(store.serverUrl, store.token)
    }

    fun login(server: String, token: String): Api {
        store.serverUrl = server; store.token = token
        return Api(store.serverUrl, token).also { api = it }
    }

    fun logout() { store.logout(); store.clearCache(); api = null }

    /** Images and video thumbnails: the password is read at request time, so logging in later works. */
    private val imageClient by lazy {
        OkHttpClient.Builder().addInterceptor { chain ->
            val req = chain.request()
            val host = store.serverUrl.toHttpUrlOrNull()?.host
            if (host != null && req.url.host == host && store.token.isNotBlank())
                chain.proceed(req.newBuilder().header("Authorization", "Bearer ${store.token}").build())
            else chain.proceed(req)
        }.build()
    }

    override fun newImageLoader(): ImageLoader = ImageLoader.Builder(this)
        .okHttpClient { imageClient }
        .components { add(VideoFrameDecoder.Factory()) }
        .diskCache { DiskCache.Builder().directory(cacheDir.resolve("images")).maxSizeBytes(200L * 1024 * 1024).build() }
        .crossfade(true)
        .build()
}
