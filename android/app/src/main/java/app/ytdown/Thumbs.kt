package app.ytdown

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.runtime.mutableStateMapOf
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/** Card thumbnails: fetched off the UI thread, kept small and in memory (the screen redraws when one arrives). */
object Thumbs {
    // (a picture pushed out by newer ones, scrolling a long playlist, is asked for again when it's back in view)
    private val cache = object : LruCache<String, Bitmap>(80) {
        override fun entryRemoved(evicted: Boolean, key: String, oldValue: Bitmap, newValue: Bitmap?) {
            if (!evicted) return
            synchronized(asked) { asked.remove(key) }
            android.os.Handler(android.os.Looper.getMainLooper()).post { ready.remove(key) }
        }
    }
    private val pool = Executors.newFixedThreadPool(3)
    private val asked = HashSet<String>()
    val ready = mutableStateMapOf<String, Boolean>()  // (read by the cards so they redraw)

    fun get(url: String): Bitmap? {
        if (url.isEmpty()) return null
        cache.get(url)?.let { return it }
        synchronized(asked) {
            if (!asked.add(url)) return null
        }
        pool.execute {
            try {
                val bytes = if (url.startsWith("/")) java.io.File(url).readBytes()  // (a custom thumbnail)
                else {
                    val imageUrl = if (url.startsWith("episode:")) {
                        com.chaquo.python.Python.getInstance().getModule("phone")
                            .callAttr("episode_poster", url.removePrefix("episode:")).toString()
                    } else url
                    val c = URL(imageUrl).openConnection() as HttpURLConnection
                    c.connectTimeout = 15000
                    c.readTimeout = 15000
                    c.setRequestProperty("User-Agent", "Mozilla/5.0")
                    c.inputStream.use { it.readBytes() }
                }
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
                var sample = 1
                while (bounds.outWidth / (sample * 2) >= 320) sample *= 2
                val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size,
                    BitmapFactory.Options().apply { inSampleSize = sample })
                if (bmp != null) {
                    cache.put(url, bmp)
                    android.os.Handler(android.os.Looper.getMainLooper()).post { ready[url] = true }
                }
            } catch (_: Throwable) {
                // (no picture: the card keeps its plain tile; asked again the next time the app starts)
            }
        }
        return null
    }
}
