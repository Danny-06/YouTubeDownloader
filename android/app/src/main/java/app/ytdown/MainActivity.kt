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
    // the video sheet: which card, its data, and its page ("main", "subtitles", "chapters")
    private val sheet = mutableStateOf<SheetData?>(null)
    private val sheetPage = mutableStateOf("main")
    private val subs = mutableStateOf<SubsData?>(null)
    private val chap = mutableStateOf<ChapData?>(null)
    private val copied = mutableStateOf(false)
    @Volatile private var sheetUid: String? = null
    // playlists: the open Choose videos, the ones closed here (Python drops them a moment later), links answered
    private val picker = mutableStateOf<PickerData?>(null)
    private val pickersDone = HashSet<String>()
    @Volatile private var pickerAsked: String? = null
    private val answered = androidx.compose.runtime.mutableStateListOf<String>()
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
                    val pl = picker.value
                    if (pl != null) {
                        PickerScreen(pl, { closePicker(pl.id, it) }, { closePicker(pl.id, null) }) { urls ->
                            getSystemService(ClipboardManager::class.java)
                                .setPrimaryClip(ClipData.newPlainText("Links", urls.joinToString("\n")))
                        }
                    } else if (d != null) {
                        BackHandler { defaults.value = null }
                        DefaultsScreen(d, { defaults.value = null }, ::setDefaultsSite, ::setDefault, ::applyDefaults)
                    } else {
                        MainScreen(screen.value, starting.value, this@MainActivity)
                    }
                    sheet.value?.let { VideoSheet(it, sheetPage.value, subs.value, chap.value, copied.value, sheetActs) }
                    press.value?.let { p -> PressSheet(p, { press.value = null }) { key -> pressed(p, key) } }
                    question.value?.let { QuestionDialog(it) { question.value = null } }
                    // "This video is part of a playlist" (asked once per link; the answer goes to Python)
                    val ask = screen.value?.ask ?: ""
                    if (ask.isNotEmpty() && ask !in answered && pl == null) {
                        PlaylistQuestion { choice -> answered.add(ask); call("answer_playlist_question", ask, choice) }
                    }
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
        // (a test script adb put in files/tests: --es test_script test_units.py --es test_args '["work"]')
        intent?.getStringExtra("test_script")?.let { script ->
            intent.removeExtra("test_script")
            Log.i("ytdown", "test $script: " + p.callAttr("run_test", script, intent.getStringExtra("test_args") ?: "[]"))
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
            sheetUid?.let { uid -> call("sheet", uid) { showSheet(uid, it) } }  // (its status may have changed)
            answered.retainAll { it == s.ask }  // (the same link shared again later is asked again)
            // a playlist read and waiting: Choose videos opens (one at a time, the oldest first)
            val id = s.picker
            if (id.isNotEmpty() && id !in pickersDone && picker.value?.id != id && pickerAsked != id) {
                pickerAsked = id
                call("playlist", id) { j ->
                    val text = j?.toString() ?: ""
                    runOnUiThread {
                        if (text.isNotEmpty() && id !in pickersDone) {
                            closeSheet()
                            picker.value = PickerData(JSONObject(text))
                        }
                    }
                }
            }
        }
    }

    /** Add (the ticked indexes) or Cancel (null) in Choose videos. */
    private fun closePicker(id: String, chosen: List<Int>?) {
        pickersDone.add(id)
        picker.value = null
        if (chosen == null) call("drop_playlist", id)
        else call("add_entries", id, org.json.JSONArray(chosen).toString())
    }

    /** A sheet() answer: shown while that card's sheet is open ("" = the card is gone: the sheet closes). */
    private fun showSheet(uid: String, j: PyObject?) {
        if (sheetUid != uid) return
        val text = j?.toString() ?: ""
        runOnUiThread {
            if (sheetUid != uid) return@runOnUiThread
            if (text.isEmpty()) closeSheet() else sheet.value = SheetData(JSONObject(text))
        }
    }

    private fun closeSheet() {
        sheetUid = null
        sheet.value = null
        sheetPage.value = "main"
        subs.value = null
        chap.value = null
        copied.value = false
    }

    // ---- long press: the desktop's right-click menu ----
    private val press = mutableStateOf<PressData?>(null)
    @Volatile private var thumbFor: String? = null  // the card whose custom thumbnail is being picked

    override fun openPress(uid: String) = call("press_menu", uid) { j ->
        val text = j?.toString() ?: ""
        if (text.isNotEmpty()) runOnUiThread { press.value = PressData(JSONObject(text)) }
    }

    private fun pressed(p: PressData, key: String) {
        fun copy(what: String, text: String) {
            getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText(what, text))
            call("log", "info", "$what copied", text)
        }
        when (key) {
            "download" -> downloadOne(p.uid)
            "copy_link" -> copy("Link", p.url)
            "copy_title" -> copy("Title", p.title)
            "copy_channel" -> copy("Channel", p.channel)
            "thumb" -> {
                thumbFor = p.uid
                pickImage.launch(androidx.activity.result.PickVisualMediaRequest(
                    androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia.ImageOnly))
            }
            "site_thumb" -> call("set_thumb", p.uid, "")
            "browser" -> try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(p.url)))
            } catch (e: Exception) {
                call("log", "warn", "No app opens this link", p.url)
            }
            "remove" -> remove(p.uid)
        }
    }

    /** Choose custom thumbnail…: Android's photo picker; the picture is copied into the app (data/thumbs), as the
     *  desktop keeps a path, and checked by the core (set_thumb says why one can't be used). */
    private val pickImage = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia()) { uri ->
        val uid = thumbFor ?: return@registerForActivityResult
        thumbFor = null
        if (uri == null) return@registerForActivityResult
        worker.execute {
            try {
                val ext = android.webkit.MimeTypeMap.getSingleton()
                    .getExtensionFromMimeType(contentResolver.getType(uri) ?: "") ?: "jpg"
                val dir = java.io.File(filesDir, "data/thumbs").apply { mkdirs() }
                val file = java.io.File(dir, "$uid-${System.currentTimeMillis()}.$ext")
                contentResolver.openInputStream(uri)!!.use { inp -> file.outputStream().use { inp.copyTo(it) } }
                val why = phone?.callAttr("set_thumb", uid, file.path)?.toString() ?: ""
                if (why.isNotEmpty()) {
                    file.delete()
                    runOnUiThread {
                        question.value = Question("This image can't be used", why, "", "OK") {}
                    }
                }
            } catch (e: Throwable) {
                Log.e("ytdown", "thumbnail", e)
                phone?.callAttr("log", "error", "Thumbnail not changed", e.message ?: e.toString())
            }
        }
    }

    override fun openSheet(uid: String) {
        sheetUid = uid
        sheetPage.value = "main"
        copied.value = false
        call("sheet", uid) { showSheet(uid, it) }
    }

    private val sheetActs = object : SheetActions {
        override fun close() = closeSheet()
        override fun back() { sheetPage.value = "main" }
        override fun choose(key: String, value: String) {
            val uid = sheetUid ?: return
            call("set_choice", uid, key, value) { showSheet(uid, it) }
        }
        override fun rename(name: String) {
            val uid = sheetUid ?: return
            call("set_filename", uid, name)
        }
        override fun openSubtitles() {
            val uid = sheetUid ?: return
            call("subtitles_state", uid) { j ->
                val text = j?.toString() ?: ""
                if (text.isNotEmpty()) runOnUiThread { subs.value = SubsData(JSONObject(text)); sheetPage.value = "subtitles" }
            }
        }
        override fun subtitlesDone(embed: Boolean, file: Boolean, format: String, codes: List<String>) {
            val uid = sheetUid ?: return
            call("set_subtitles", uid, embed, file, format, org.json.JSONArray(codes).toString()) {
                showSheet(uid, it)
                runOnUiThread { sheetPage.value = "main" }
            }
        }
        override fun openChapters() {
            val uid = sheetUid ?: return
            call("chapters_state", uid) { j ->
                val text = j?.toString() ?: ""
                if (text.isNotEmpty()) runOnUiThread { chap.value = ChapData(JSONObject(text)); sheetPage.value = "chapters" }
            }
        }
        override fun chaptersDone(inside: Boolean, file: String) {
            val uid = sheetUid ?: return
            call("set_chapters", uid, inside, file) {
                showSheet(uid, it)
                runOnUiThread { sheetPage.value = "main" }
            }
        }
        override fun download() {
            val uid = sheetUid ?: return
            downloadOne(uid)
            closeSheet()
        }
        override fun copyLink() {
            val d = sheet.value ?: return
            getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Link", d.url))
            copied.value = true
        }
        override fun remove() {
            val uid = sheetUid ?: return
            closeSheet()
            this@MainActivity.remove(uid)
        }
    }

    private fun call(vararg args: Any, then: (PyObject?) -> Unit = {}) {
        worker.execute {
            val p = phone ?: return@execute
            if (args[0] != "sheet") Log.i("ytdown", "call ${args[0]}")  // (the open sheet reloads with every change)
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
            Log.i("ytdown", "$question -> ${if (text.isEmpty()) "no question" else "asks"}")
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
