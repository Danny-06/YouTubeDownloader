package app.ytdown

import android.Manifest
import android.app.DownloadManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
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
import androidx.compose.material3.lightColorScheme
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
        // Menu > Dark mode: kept here too, so the first frame has the right colours before Python has started
        C.dark = getSharedPreferences("ui", MODE_PRIVATE).getBoolean("dark", true)
        barsFor(C.dark)
        super.onCreate(savedInstanceState)
        setContent {
            val scheme = if (C.dark) darkColorScheme(background = C.Bg, surface = C.Surface, primary = C.Accent)
                         else lightColorScheme(background = C.Bg, surface = C.Surface, primary = C.Accent)
            MaterialTheme(colorScheme = scheme) {
                Box(Modifier.fillMaxSize().background(C.Bg).safeDrawingPadding()) {
                    val d = defaults.value
                    val pl = picker.value
                    val cs = cut.value
                    val sp = signinPage.value
                    val si = signins.value
                    val gd = guide.value
                    if (cs != null) {
                        CutScreen(cs, cutActs)
                    } else if (gd != null) {
                        GuideScreen(gd) { guide.value = null }
                    } else if (sp != null) {
                        SigninPage(sp) { cookies -> signinClosed(sp, cookies) }
                    } else if (si != null) {
                        SigninsScreen(si, signinNote.value, { signins.value = null; signinNote.value = "" }, ::signIn,
                                      ::signOut, ::chooseCookies, ::removeCookies)
                    } else if (pl != null) {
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
                    if (cs == null) sheet.value?.let { VideoSheet(it, sheetPage.value, subs.value, chap.value, copied.value, sheetActs) }
                    press.value?.let { p -> PressSheet(p, { press.value = null }) { key -> pressed(p, key) } }
                    question.value?.let { QuestionDialog(it) { question.value = null } }
                    screen.value?.updateChecking?.takeIf { it.isNotEmpty() }?.let { CheckingDialog(it) }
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
        dailyAppCheck()
    }

    override fun onResume() {
        super.onResume()
        visible = true
        // back from Android's "Install unknown apps" setting: install the update waiting for it, if now allowed
        val waiting = installWaiting
        if (waiting != null && canInstall()) { installWaiting = null; installApk(waiting) }
    }
    override fun onPause() { super.onPause(); visible = false }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        worker.execute { handle(intent) }
    }

    /** A link shared from another app (YouTube, Spotify, TikTok...) is added, as pasting it would.
     *  From the PC: am start -n app.ytdown.debug/app.ytdown.MainActivity --ez download_all true starts Download all
     *  (test builds; the release is app.ytdown). */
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
            XBird.on = s.xBird
            MenuState.busy = s.busy
            MenuState.updating = s.updating
            s.updateAsk?.let { showUpdateQuestion(it) }
            if (!darkSynced) {  // (settings.json is what counts; the copy here only paints the first frame)
                darkSynced = true
                if (s.dark != C.dark) showDark(s.dark)
            }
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
        if (cut.value != null) {  // (loading the video and its sound: the cutter's state changes on its own)
            val ct = withContext(Dispatchers.IO) { p.callAttr("cut_state").toString() }
            if (cut.value != null) showCut(ct)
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
        override fun openCut() {
            val uid = sheetUid ?: return
            call("cut_open", uid) { j -> showCut(j?.toString() ?: "") }
        }
    }

    // ---- the cutter: full screen over the sheet, which is back when it closes ----
    private val cut = mutableStateOf<CutState?>(null)
    @Volatile private var cutText = ""
    // filmstrip pictures: two at a time, the newest asked first (the view moved on from the older ones)
    private val tileWorker = java.util.concurrent.ThreadPoolExecutor(2, 2, 30, java.util.concurrent.TimeUnit.SECONDS,
        object : java.util.concurrent.LinkedBlockingDeque<Runnable>() {
            override fun offer(e: Runnable) = offerFirst(e)
        })

    // YouTube's storyboard sheets, decoded (~1.5 MB each as pictures): the few last used
    private val sheets = android.util.LruCache<String, android.graphics.Bitmap>(4)

    /** phone.cut_tile's answer as a picture: a keyframe file, or one tile cut from a storyboard sheet (the crop is
     *  media.Storyboard.frame's: the last sheet is only as big as its pictures need). */
    private fun tileBitmap(j: JSONObject): android.graphics.Bitmap? {
        val path = j.getString("path")
        if (!j.has("cols")) return android.graphics.BitmapFactory.decodeFile(path)
        val sheet = synchronized(sheets) {
            sheets.get(path) ?: android.graphics.BitmapFactory.decodeFile(path)?.also { sheets.put(path, it) }
        } ?: return null
        val cols = j.getInt("cols")
        val rows = j.getInt("rows")
        val k = j.getInt("k")
        val (w, h) = if (j.getBoolean("last")) j.getInt("tw") to j.getInt("th") else sheet.width / cols to sheet.height / rows
        val x = (k % cols) * w
        val y = (k / cols) * h
        if (w <= 0 || h <= 0 || x + w > sheet.width || y + h > sheet.height) return null
        return android.graphics.Bitmap.createBitmap(sheet, x, y, w, h)
    }

    private fun showCut(text: String) {
        if (text == cutText) return
        cutText = text
        runOnUiThread { cut.value = if (text.isEmpty()) null else CutState(JSONObject(text)) }
    }

    private fun closeCut() {
        cutText = ""
        cut.value = null
        synchronized(sheets) { sheets.evictAll() }
        call("cut_close")
    }

    private val cutActs = object : CutActions {
        override fun peaks(t0: Double, t1: Double, columns: Int, done: (FloatArray) -> Unit) {
            val uid = cut.value?.uid ?: return
            call("cut_peaks", uid, t0, t1, columns) { j ->
                val a = org.json.JSONArray(j?.toString() ?: "[]")
                val out = FloatArray(a.length()) { a.getDouble(it).toFloat() }
                runOnUiThread { done(out) }
            }
        }
        override fun tile(t: Double, w: Int, h: Int, done: (android.graphics.Bitmap?) -> Unit) {
            val uid = cut.value?.uid ?: return
            tileWorker.execute {
                val p = phone ?: return@execute
                if (cut.value?.uid != uid) return@execute  // (closed meanwhile)
                val text = try { p.callAttr("cut_tile", uid, t, w, h).toString() } catch (e: Throwable) { "" }
                val bmp = if (text.isEmpty()) null else try { tileBitmap(JSONObject(text)) } catch (e: Throwable) { null }
                runOnUiThread { done(bmp) }
            }
        }
        override fun findSound(done: (Pair<Double, Double>?) -> Unit) {
            val uid = cut.value?.uid ?: return
            call("cut_find_sound", uid) { j ->
                val text = j?.toString() ?: ""
                val found = if (text.isEmpty()) null else org.json.JSONArray(text).let { it.getDouble(0) to it.getDouble(1) }
                runOnUiThread { done(found) }
            }
        }
        override fun typed(which: String, text: String, start: Double, end: Double, dur: Double, done: (JSONObject) -> Unit) {
            call("cut_typed", which, text, start, end, dur) { j -> runOnUiThread { done(JSONObject(j.toString())) } }
        }
        override fun save(start: Double, end: Double, exact: Boolean) {
            val uid = cut.value?.uid ?: return
            call("cut_save", uid, start, end, exact)
            closeCut()
        }
        override fun removeCut() {
            val uid = cut.value?.uid ?: return
            call("cut_save", uid, -1.0, 0.0, true)
            closeCut()
        }
        override fun close() = closeCut()
    }

    private fun call(vararg args: Any, then: (PyObject?) -> Unit = {}) {
        worker.execute {
            val p = phone ?: return@execute
            // (the open sheet reloads with every change; the cutter asks for its waveform whenever the view moves)
            if (args[0] != "sheet" && args[0] != "cut_peaks") Log.i("ytdown", "call ${args[0]}")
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
                this.question.value = Question(it.getString(0), it.getString(1), it.getString(2), it.getString(3), action = action)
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

    // ---- Menu > Sign-ins: a page per site inside the app, or a cookies.txt file ----
    private val signins = mutableStateOf<SigninsData?>(null)
    private val signinPage = mutableStateOf<SigninPageData?>(null)
    private val signinNote = mutableStateOf("")

    override fun setXBird(on: Boolean) { XBird.on = on; call("set_x_bird", on) }  // (the tick turns at once)

    // ---- Menu > Dark mode, How to use, About ----
    private var darkSynced = false
    private val guide = mutableStateOf<org.json.JSONArray?>(null)

    override fun setDark(on: Boolean) { showDark(on); call("set_dark", on) }

    /** The colours, the status and navigation bar icons (dark on light), and the copy for the next start. */
    private fun showDark(on: Boolean) {
        C.dark = on
        barsFor(on)
        getSharedPreferences("ui", MODE_PRIVATE).edit().putBoolean("dark", on).apply()
    }

    private fun barsFor(dark: Boolean) {
        val clear = android.graphics.Color.TRANSPARENT
        if (dark) enableEdgeToEdge(androidx.activity.SystemBarStyle.dark(clear), androidx.activity.SystemBarStyle.dark(clear))
        else enableEdgeToEdge(androidx.activity.SystemBarStyle.light(clear, clear),
                              androidx.activity.SystemBarStyle.light(clear, clear))
    }

    override fun openGuide() = call("guide") { j -> runOnUiThread { guide.value = org.json.JSONArray(j.toString()) } }

    override fun openAbout() {
        val version = packageManager.getPackageInfo(packageName, 0).versionName ?: ""
        call("about", version) { j ->
            val a = org.json.JSONArray(j.toString())
            runOnUiThread { question.value = Question(a.getString(0), a.getString(1), "", "Close") {} }
        }
    }

    // ---- Menu > Update yt-dlp (phone.py's update_ytdlp: its questions come with the state) ----
    override fun updateYtdlp() = call("update_ytdlp")

    private fun showUpdateQuestion(a: org.json.JSONArray) {
        val n = a.getInt(0)
        if (n <= MenuState.asked) return
        MenuState.asked = n
        val action = a.getString(5)
        question.value = Question(a.getString(1), a.getString(2), a.getString(3), a.getString(4), "primary") {
            when {
                action.startsWith("download:") -> call("ytdlp_download", action.removePrefix("download:"))
                action == "restart" -> restartApp()
                action.startsWith("app:") -> call("download_app_update", action.removePrefix("app:"))
                action.startsWith("install:") -> installApk(action.removePrefix("install:"))
            }
        }
    }

    // ---- Menu > Check for app updates (phone.py check_app_update: GitHub's android-v releases) ----
    private val appVersion get() = packageManager.getPackageInfo(packageName, 0).versionName ?: "0"
    @Volatile private var installWaiting: String? = null  // an update waiting for "Install unknown apps"

    override fun checkAppUpdate() = call("check_app_update", appVersion, false)

    /** Once a day at start, quietly: only a newer version says anything. Not in test builds (app.ytdown.debug):
     *  the releases are the other app, and installing one from here would replace the user's real app. */
    private fun dailyAppCheck() {
        if (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0) return
        val prefs = getSharedPreferences("ui", MODE_PRIVATE)
        val now = System.currentTimeMillis()
        if (now - prefs.getLong("app_checked", 0) < 24 * 3600 * 1000L) return
        prefs.edit().putLong("app_checked", now).apply()
        call("check_app_update", appVersion, true)
    }

    private fun canInstall() = packageManager.canRequestPackageInstalls()

    /** Hands the downloaded APK to Android's installer (it asks to confirm; Android checks it's signed with the
     *  app's key). The first time, Android must allow this app to install apps: its setting opens, and the update
     *  goes on when the user comes back with it on. */
    private fun installApk(path: String) {
        if (!canInstall()) {
            installWaiting = path
            question.value = Question("Allow app updates", "Android asks once to let YouTube Downloader install its " +
                "own updates. In the next screen, turn on Allow from this source, then come back: the update goes on.",
                "Not now", "Open settings", "primary") {
                startActivity(Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                     android.net.Uri.parse("package:$packageName")))
            }
            return
        }
        call("before_restart") {  // (a running download stops as Cancel stops it; the queue is saved)
            runOnUiThread {
                val uri = androidx.core.content.FileProvider.getUriForFile(this, "$packageName.files", java.io.File(path))
                startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                                  .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
    }

    /** Restart now: the running download stops as Cancel stops it, the queue is saved, and the app starts again in a
     *  new process (Python can't swap a yt-dlp it has imported; ytd_android.pick_ytdlp takes the new one). */
    private fun restartApp() = call("before_restart") {
        runOnUiThread {
            stopService(Intent(this, DownloadService::class.java))
            startActivity(Intent.makeRestartActivityTask(ComponentName(this, MainActivity::class.java)))
            Runtime.getRuntime().exit(0)
        }
    }

    override fun openSignins() = call("signins_state") { j -> runOnUiThread { signins.value = SigninsData(JSONObject(j.toString())) } }

    private fun signIn(key: String) = call("signin_page", key) { j ->
        runOnUiThread { signinPage.value = SigninPageData(JSONObject(j.toString())) }
    }

    /** The sign-in page closed: kept when signed in, else the list says nothing changed. */
    private fun signinClosed(p: SigninPageData, cookies: Map<String, String>) {
        signinPage.value = null
        call("signin_save", p.key, JSONObject(cookies).toString()) { j ->
            val kept = j?.toString() == "signed_in"
            runOnUiThread {
                signinNote.value = if (kept) "" else "Not signed in to ${p.name}: nothing was kept."
            }
            openSignins()
        }
    }

    private fun signOut(key: String) = call("signin_page", key) { j ->
        val p = SigninPageData(JSONObject(j.toString()))
        runOnUiThread {
            clearSiteCookies(p.reads)
            android.webkit.WebStorage.getInstance().deleteAllData()  // (the sites' own stored sign-in state too)
            signinNote.value = ""
            call("signout", key) { s -> runOnUiThread { signins.value = SigninsData(JSONObject(s.toString())) } }
        }
    }

    private val pickCookies = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@registerForActivityResult
        worker.execute {
            val why = try {
                val dir = java.io.File(filesDir, "data/signins").apply { mkdirs() }
                val copy = java.io.File(dir, "chosen.part")
                contentResolver.openInputStream(uri)!!.use { input ->
                    copy.outputStream().use { out -> input.copyTo(out) }
                }
                phone?.callAttr("signin_file", copy.absolutePath)?.toString() ?: ""
            } catch (e: Exception) {
                "Couldn't read that file: ${e.message}"
            }
            runOnUiThread { signinNote.value = why }
            openSignins()
        }
    }

    private fun chooseCookies() = pickCookies.launch(arrayOf("text/plain", "application/octet-stream", "*/*"))

    private fun removeCookies() = call("remove_signin_file") { s ->
        runOnUiThread { signinNote.value = ""; signins.value = SigninsData(JSONObject(s.toString())) }
    }
}
