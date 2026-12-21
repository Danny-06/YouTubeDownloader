package app.ytdown

import android.content.ContentValues
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.Process
import android.os.SystemClock
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import kotlin.concurrent.thread

// The desktop app's dark colours (ytdown/theme.py)
private val Bg = Color(0xFF141519)
private val Surface = Color(0xFF1D1E23)
private val Border = Color(0xFF2B2D34)
private val TextColor = Color(0xFFECECF1)
private val Muted = Color(0xFF989AA4)
private val Accent = Color(0xFF5865F2)

/** Step 0 of docs/ANDROID_PLAN.md: the trial. The shared Python core downloads one video and one MP3; the screen
 *  shows each step with its time, so start-up, QuickJS and ffmpeg can be judged on a real phone. */
class MainActivity : ComponentActivity() {
    private val log = mutableStateListOf<String>()
    private val link = mutableStateOf("https://www.youtube.com/watch?v=jNQXAC9IVRw")
    private val busy = mutableStateOf(true)
    private var py: PyObject? = null

    class Say(private val out: (String) -> Unit) {
        fun line(text: String) = out(text)
    }

    private fun say(text: String) {
        android.util.Log.i("ytdown", text)  // (readable over USB: adb logcat -s ytdown)
        runOnUiThread { log.add(text) }
    }

    /** Test runs from the PC: am start ... --es trial "video|<link>;mp3|<link>" runs them one after another. */
    private fun runTrials(spec: String) {
        thread(name = "trials") {
            for (part in spec.split(";").filter { it.contains("|") }) {
                val (kind, url) = part.split("|", limit = 2)
                runOnUiThread { link.value = url }
                val reader = mapOf("profile" to "profile_read", "comparejs" to "compare_js")[kind]
                if (kind == "cachedl") {
                    try { py?.callAttr("download_to_cache", url, cacheDir.path, Say { say(it) }) }
                    catch (e: Throwable) { say("Failed: $e") }
                } else if (reader != null) {
                    try { py?.callAttr(reader, url, Say { say(it) }) } catch (e: Throwable) { say("Failed: $e") }
                } else runOne(kind, url)
            }
            say("Trials done")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        sharedLink(intent)?.let { link.value = it }
        setContent { Screen() }
        val sinceStart = SystemClock.elapsedRealtime() - Process.getStartElapsedRealtime()
        say("App process up ${sinceStart} ms before this screen · Android ${Build.VERSION.RELEASE} · ${Build.MODEL}")
        thread(name = "python-setup") {
            try {
                val t0 = SystemClock.elapsedRealtime()
                copyAssets()
                val m = Python.getInstance().getModule("ytd_android")
                say("Python started in ${SystemClock.elapsedRealtime() - t0} ms")
                say(m.callAttr("setup", filesDir.path, applicationInfo.nativeLibraryDir, cacheDir.path,
                               File(filesDir, "ffmpeg-extra.zip").path).toString())
                say(m.callAttr("check").toString())
                py = m
                say("Ready ${SystemClock.elapsedRealtime() - Process.getStartElapsedRealtime()} ms after the start")
                intent?.getStringExtra("trial")?.let { runTrials(it) }
            } catch (e: Throwable) {
                say("Start failed: $e")
            } finally {
                runOnUiThread { busy.value = false }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        sharedLink(intent)?.let { link.value = it }
    }

    private fun sharedLink(intent: Intent?): String? {
        if (intent?.action != Intent.ACTION_SEND) return null
        val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: return null
        return Regex("""https?://\S+""").find(text)?.value
    }

    /** The yt-dlp zip (later: replaced by Update yt-dlp) and ffmpeg-extra.zip from the app's assets, copied to the
     *  app's files once per app version. */
    private fun copyAssets() {
        val version = packageManager.getPackageInfo(packageName, 0).lastUpdateTime.toString()
        for (name in listOf("yt-dlp.zip", "ffmpeg-extra.zip")) {
            val dest = File(filesDir, name)
            val stamp = File(filesDir, "$name.from")
            if (dest.isFile && stamp.isFile && stamp.readText() == version) continue
            assets.open(name).use { input -> dest.outputStream().use { input.copyTo(it) } }
            stamp.writeText(version)
        }
    }

    private fun start(kind: String) {
        if (py == null) return
        val url = link.value.trim()
        thread(name = "download") { runOne(kind, url) }
    }

    /** One download on the calling thread (not the UI's). */
    private fun runOne(kind: String, url: String) {
        val m = py ?: return
        runOnUiThread { busy.value = true }
        say("— $kind: $url")
        val t0 = SystemClock.elapsedRealtime()
        try {
            val work = File(cacheDir, "downloads").apply { mkdirs() }
            val path = m.callAttr("download", url, kind, work.path, Say { say(it) }).toString()
            say("File: " + m.callAttr("probe", path).toString())
            say("Saved to " + publish(File(path), kind) + " (${(SystemClock.elapsedRealtime() - t0) / 1000.0} s in all)")
        } catch (e: Throwable) {
            say("Failed: ${e.message ?: e}")
        } finally {
            runOnUiThread { busy.value = false }
        }
    }

    /** Into Download/YouTubeDownloader (video) or Music/YouTubeDownloader (audio) through MediaStore: no storage
     *  permission, and the file shows up in the gallery / music apps. */
    private fun publish(file: File, kind: String): String {
        val audio = kind == "mp3"
        val folder = (if (audio) Environment.DIRECTORY_MUSIC else Environment.DIRECTORY_DOWNLOADS) + "/YouTubeDownloader"
        if (Build.VERSION.SDK_INT < 29) {
            val dir = File(getExternalFilesDir(null), "YouTubeDownloader").apply { mkdirs() }
            val out = File(dir, file.name)
            file.copyTo(out, overwrite = true)
            file.delete()
            return out.path
        }
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, file.name)
            put(MediaStore.MediaColumns.MIME_TYPE, if (audio) "audio/mpeg" else "video/mp4")
            put(MediaStore.MediaColumns.RELATIVE_PATH, folder)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val collection = if (audio) MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                         else MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val uri = contentResolver.insert(collection, values) ?: error("MediaStore refused the file")
        contentResolver.openOutputStream(uri)!!.use { out -> file.inputStream().use { it.copyTo(out) } }
        values.clear()
        values.put(MediaStore.MediaColumns.IS_PENDING, 0)
        contentResolver.update(uri, values, null, null)
        file.delete()
        return "$folder/${file.name}"
    }

    @Composable
    private fun Screen() {
        MaterialTheme(colorScheme = darkColorScheme(background = Bg, surface = Surface, primary = Accent)) {
            Column(
                Modifier.fillMaxSize().background(Bg).safeDrawingPadding().padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text("YouTube Downloader · trial", color = TextColor, fontSize = 20.sp)
                OutlinedTextField(
                    value = link.value, onValueChange = { link.value = it }, singleLine = true,
                    modifier = Modifier.fillMaxWidth(), label = { Text("Link") },
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextColor, unfocusedTextColor = TextColor,
                        focusedBorderColor = Accent, unfocusedBorderColor = Border,
                        focusedLabelColor = Accent, unfocusedLabelColor = Muted,
                    ),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TrialButton("Video 1080p", Modifier.weight(1f)) { start("video") }
                    TrialButton("MP3", Modifier.weight(1f)) { start("mp3") }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TrialButton("Spotify sample", Modifier.weight(1f)) {
                        link.value = "https://open.spotify.com/track/3YZ50zsea2gSTUmino5T1W"
                    }
                    TrialButton("YouTube sample", Modifier.weight(1f)) {
                        link.value = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
                    }
                }
                val state = rememberLazyListState()
                LaunchedEffect(log.size) { if (log.isNotEmpty()) state.animateScrollToItem(log.size - 1) }
                LazyColumn(
                    state = state,
                    modifier = Modifier.fillMaxWidth().weight(1f)
                        .background(Surface, RoundedCornerShape(8.dp)).padding(10.dp),
                ) {
                    items(log) { Text(it, color = Muted, fontSize = 12.sp, fontFamily = FontFamily.Monospace,
                                      modifier = Modifier.padding(vertical = 2.dp)) }
                }
            }
        }
    }

    @Composable
    private fun TrialButton(text: String, modifier: Modifier, onClick: () -> Unit) {
        Button(
            onClick = onClick, enabled = !busy.value, modifier = modifier.height(48.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = Color.White),
            shape = RoundedCornerShape(8.dp),
        ) { Text(text) }
    }
}
