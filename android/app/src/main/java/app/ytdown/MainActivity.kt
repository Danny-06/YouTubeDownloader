package app.ytdown

import android.Manifest
import android.app.DownloadManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import com.chaquo.python.PyObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.concurrent.Executors

/** The main screen (queue) and the Defaults screen. The queue itself is the Python side's (phone.py): this asks for
 *  its state a few times a second and sends it what was tapped. Links shared from other apps are added. */
class MainActivity : ComponentActivity(), Actions {
    private val screen = mutableStateOf<Screen?>(null)
    private val starting = mutableStateOf<String?>(null)
    private val defaults = mutableStateOf<DefaultsState?>(null)
    private val question = mutableStateOf<Question?>(null)
    private val worker = Executors.newSingleThreadExecutor()  // (Python calls off the UI thread, in order)
    @Volatile private var phone: PyObject? = null
    @Volatile private var visible = false
    @Volatile private var version = -1

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(background = C.Bg, surface = C.Surface, primary = C.Accent)) {
                Box(Modifier.fillMaxSize().background(C.Bg).safeDrawingPadding()) {
                    val d = defaults.value
                    if (d != null) {
                        BackHandler { defaults.value = null }
                        DefaultsScreen(d, { defaults.value = null }, ::setDefaultsSite, ::setDefault, ::applyDefaults)
                    } else {
                        MainScreen(screen.value, starting.value, this@MainActivity)
                    }
                    question.value?.let { QuestionDialog(it) { question.value = null } }
                }
                LaunchedEffect(Unit) {
                    while (true) {
                        if (visible) refresh()
                        delay(300)
                    }
                }
            }
        }
        worker.execute {
            phone = Core.phone(this)
            if (phone == null) starting.value = "Couldn't start: ${Core.startError}"
            handle(intent)
        }
    }

    override fun onResume() { super.onResume(); visible = true }
    override fun onPause() { super.onPause(); visible = false }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        worker.execute { handle(intent) }
    }

    /** A link shared from another app (YouTube, Spotify, TikTok...) is added, as pasting it would.
     *  From the PC: am start -n app.ytdown/.MainActivity --ez download_all true starts Download all. */
    private fun handle(intent: Intent?) {
        val p = phone ?: return
        if (intent?.action == Intent.ACTION_SEND) {
            val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: return
            p.callAttr("add", text)
            intent.action = null  // (not again when the screen turns)
        }
        if (intent?.getBooleanExtra("download_all", false) == true) {
            intent.removeExtra("download_all")
            if (p.callAttr("queue_all").toBoolean()) startService()
        }
    }

    private suspend fun refresh() {
        val p = phone ?: return
        val text = withContext(Dispatchers.IO) { p.callAttr("state", version).toString() }
        if (text.isNotEmpty()) {
            val s = Screen(JSONObject(text))
            version = s.version
            screen.value = s
        }
    }

    private fun call(vararg args: Any, then: (PyObject?) -> Unit = {}) {
        worker.execute {
            val p = phone ?: return@execute
            try {
                then(p.callAttr(args[0] as String, *args.drop(1).toTypedArray()))
            } catch (e: Throwable) {
                Log.e("ytdown", "call ${args[0]}", e)
            }
        }
    }

    private fun startService() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            runOnUiThread { requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1) }
        }
        DownloadService.start(this)
    }

    // ---- Actions ---------------------------------------------------------------------------------------------------
    override fun add(text: String) = call("add", text)
    override fun paste(): String {
        val clip = getSystemService(ClipboardManager::class.java).primaryClip
        return if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(this).toString() else ""
    }
    override fun downloadOne(uid: String) = call("queue_one", uid) { if (it?.toBoolean() == true) startService() }
    override fun downloadAll() = call("queue_all") { if (it?.toBoolean() == true) startService() }
    override fun retryFailed() = call("retry_failed") { if (it?.toBoolean() == true) startService() }
    override fun cancel() = askFirst("cancel_question") { call("cancel") }
    override fun remove(uid: String) = askFirst("remove_question", uid) { call("remove", uid) }
    override fun clearFinished() = call("clear_finished")
    override fun removeAll() = askFirst("remove_question", "") { call("remove_all") }

    /** The desktop's question first (phone.py words it), when it has one; else at once. */
    private fun askFirst(question: String, vararg args: Any, action: () -> Unit) =
        call(question, *args) { q ->
            val text = q?.toString() ?: ""
            if (text.isEmpty()) action()
            else org.json.JSONArray(text).let {
                this.question.value = Question(it.getString(0), it.getString(1), it.getString(2), it.getString(3), action)
            }
        }
    override fun clearLog() = call("clear_log")
    override fun copyLog(text: String) {
        getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Activity", text))
    }

    override fun open(card: Card) {
        if (card.uri.isEmpty()) return
        try {
            startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(card.uri), card.mime.ifEmpty { "*/*" })
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
        } catch (e: Throwable) {
            Log.w("ytdown", "open", e)
        }
    }

    override fun showFolder(card: Card) {
        try {
            startActivity(Intent(DownloadManager.ACTION_VIEW_DOWNLOADS))
        } catch (e: Throwable) {
            Log.w("ytdown", "folder", e)
        }
    }

    override fun openDefaults() = call("defaults_state") { j -> defaults.value = DefaultsState(JSONObject(j.toString())) }
    private fun reloadDefaults() = openDefaults()
    private fun setDefaultsSite(site: String) = call("set_defaults_site", site) { reloadDefaults() }
    private fun setDefault(key: String, value: Any) = call("set_default", key, value) { reloadDefaults() }
    private fun applyDefaults() = call("apply_defaults") { reloadDefaults() }
}
