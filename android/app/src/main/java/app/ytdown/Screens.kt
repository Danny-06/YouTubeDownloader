package app.ytdown

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.activity.compose.BackHandler
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

/** The desktop app's colours (ytdown/theme.py): dark, or light with Menu > Dark mode off (the design's "light"
 *  board). They're read while drawing, so switching redraws every screen. */
object C {
    var dark by mutableStateOf(true)
    private fun c(dark: Long, light: Long) = Color(if (this.dark) dark else light)
    val Bg get() = c(0xFF141519, 0xFFF4F5F8)
    val Surface get() = c(0xFF1D1E23, 0xFFFFFFFF)
    val Field get() = c(0xFF272930, 0xFFEEF0F4)
    val Border get() = c(0xFF2B2D34, 0xFFE3E5EA)
    val BorderStrong get() = c(0xFF3A3D45, 0xFFD3D6DC)
    val Text get() = c(0xFFECECF1, 0xFF16171B)
    val Muted get() = c(0xFF989AA4, 0xFF686C75)
    val Faint get() = c(0xFF5B5E67, 0xFFA6A9B0)
    val Accent get() = c(0xFF5865F2, 0xFF5865F2)
    val AccentText get() = c(0xFF99A1FF, 0xFF4752C4)
    val Success get() = c(0xFF4CC38A, 0xFF1C8A4B)
    val Warn get() = c(0xFFE5AD3C, 0xFFA86A0C)
    val Error get() = c(0xFFF26B6B, 0xFFCF3434)
    val AccentBg get() = c(0xFF262B4D, 0xFFE8EAFD)
    val SuccessBg get() = c(0xFF1A3024, 0xFFE1F4E8)
    val WarnBg get() = c(0xFF352A17, 0xFFFBEFD9)
    val ErrorBg get() = c(0xFF3B1F21, 0xFFFBE3E3)
    val NeutralBg get() = c(0xFF2A2C33, 0xFFECEEF2)
}

/** status -> (label, text colour, background), as ytdown/theme.STATUS (made when read: the colours follow the mode). */
val STATUS get() = mapOf(
    "fetching" to Triple("Fetching info", C.Muted, C.NeutralBg),
    "ready" to Triple("Ready", C.Muted, C.NeutralBg),
    "queued" to Triple("Queued", C.AccentText, C.AccentBg),
    "downloading" to Triple("Downloading", C.AccentText, C.AccentBg),
    "processing" to Triple("Processing", C.AccentText, C.AccentBg),
    "done" to Triple("Done", C.Success, C.SuccessBg),
    "failed" to Triple("Failed", C.Error, C.ErrorBg),
    "blocked" to Triple("Not loaded", C.Warn, C.WarnBg),
    "unavailable" to Triple("Unavailable", C.Error, C.ErrorBg),
    "cancelled" to Triple("Cancelled", C.Warn, C.WarnBg),
)

class Card(j: JSONObject) {
    val uid: String = j.getString("uid")
    val url: String = j.getString("url")
    val site: String = j.getString("site")
    val title: String = j.getString("title")
    val meta: String = j.getString("meta")
    val status: String = j.getString("status")
    val pill: String = j.getString("pill")
    val detail: String = j.getString("detail")
    val error: String = j.getString("error")
    val frac: Double = j.getDouble("frac")
    val line: String = j.getString("line")
    val thumb: String = j.getString("thumb")
    val mode: String = j.getString("mode")
    val uri: String = j.optString("uri")
    val mime: String = j.optString("mime")
}

class Screen(j: JSONObject) {
    val version = j.getInt("version")
    val cards = j.getJSONArray("cards").let { a -> List(a.length()) { Card(a.getJSONObject(it)) } }
    val summary: String = j.getString("summary")
    val startable = j.getInt("startable")
    val busy = j.getBoolean("busy")
    val log = j.getJSONArray("log").let { a -> List(a.length()) { a.getJSONArray(it) } }
    val reading = j.optInt("reading")  // playlists being read
    val ask: String = j.optString("ask")  // a video link with a playlist in it: asked about
    val picker: String = j.optString("picker")  // a read playlist waiting in Choose videos
    val xBird = j.optBoolean("x_bird")  // Menu > Twitter bird and name for X posts
    val dark = j.optBoolean("dark", true)  // Menu > Dark mode
    val updating = j.optBoolean("updating")  // Update yt-dlp is checking or downloading
    val updateAsk = j.optJSONArray("update_ask")  // [number, title, text, keep, go, action], or null
    // an app or yt-dlp update downloading: [what, fraction 0..1, "12.3 MB of 66.0 MB"], else empty
    val updateProgress = j.optJSONArray("update_progress")?.takeIf { it.length() == 3 }
    val updateChecking: String = j.optString("update_checking")  // a check the user asked for is running: its words
}

/** Menu > Twitter bird and name for X posts, as the last state said (the badges read it). */
object XBird {
    var on by mutableStateOf(false)
}

/** What the menu needs from the last state: Update yt-dlp waits while videos download or it's already busy (the
 *  desktop's Help menu does). asked: its last question shown (once per app process, also when the screen is made
 *  again). */
object MenuState {
    var busy by mutableStateOf(false)
    var updating by mutableStateOf(false)
    var asked = 0
}

// Twitter's bird: the "twitter" icon of Font Awesome Free 5 (CC BY 4.0, fontawesome.com) in a 512 x 512 box (the
// desktop's widgets._BIRD)
private const val BIRD = "M459.37 151.716c.325 4.548.325 9.097.325 13.645 0 138.72-105.583 298.558-298.558 298.558-59.452 0-114.68" +
    "-17.219-161.137-47.106 8.447.974 16.568 1.299 25.34 1.299 49.055 0 94.213-16.568 130.274-44.832-46.132-.975" +
    "-84.792-31.188-98.112-72.772 6.498.974 12.995 1.624 19.818 1.624 9.421 0 18.843-1.3 27.614-3.573-48.081" +
    "-9.747-84.143-51.98-84.143-102.985v-1.299c13.969 7.797 30.214 12.67 47.431 13.319-28.264-18.843-46.781" +
    "-51.005-46.781-87.391 0-19.492 5.197-37.36 14.294-52.954 51.655 63.675 129.3 105.258 216.365 109.807-1.624" +
    "-7.797-2.599-15.918-2.599-24.04 0-57.828 46.782-104.934 104.934-104.934 30.213 0 57.502 12.67 76.67 33.137" +
    " 23.715-4.548 46.456-13.32 66.599-25.34-7.798 24.366-24.366 44.833-46.132 57.827 21.117-2.273 41.584-8.122" +
    " 60.426-16.243-14.292 20.791-32.161 39.308-52.628 54.253z"
private val birdPath by lazy { androidx.compose.ui.graphics.vector.PathParser().parsePathString(BIRD).toPath() }

/** Twitter's white bird on its blue (widgets._bird_badge). */
@Composable
fun BirdBadge(size: Dp = 20.dp) {
    Box(Modifier.size(size).clip(RoundedCornerShape(size * 0.26f)).background(Color(0xFF1D9BF0))) {
        androidx.compose.foundation.Canvas(Modifier.fillMaxSize()) {
            val pad = this.size.width * 0.17f
            val k = this.size.width * 0.66f / 512f
            translate(pad, pad + this.size.width * 0.01f) {
                scale(k, k, androidx.compose.ui.geometry.Offset.Zero) { drawPath(birdPath, Color.White) }
            }
        }
    }
}

/** What the screens ask the app to do. */
interface Actions {
    fun add(text: String)
    fun paste(): String
    fun downloadOne(uid: String)
    fun downloadAll()
    fun cancel()
    fun remove(uid: String)
    fun clearFinished()
    fun removeAll()
    fun open(card: Card)
    fun showFolder(card: Card)
    fun openDefaults()
    fun openSheet(uid: String)
    fun openPress(uid: String)  // (long press: the right-click menu)
    fun clearLog()
    fun copyLog(text: String)
    fun retryFailed()
    fun openSignins()  // (Menu > Sign-ins)
    fun setXBird(on: Boolean)  // (Menu > Twitter bird and name for X posts)
    fun updateYtdlp()  // (Menu > Update yt-dlp…)
    fun setDark(on: Boolean)  // (Menu > Dark mode)
    fun openGuide()  // (Menu > How to use)
    fun openAbout()  // (Menu > About)
    fun checkAppUpdate()  // (Menu > Check for app updates…)
}

// ---- small parts ---------------------------------------------------------------------------------------------------
@Composable
fun Btn(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, kind: String = "secondary",
        enabled: Boolean = true, height: Dp = 48.dp, icon: Ico? = null, sides: Dp? = null) {
    // (the design's sizes: 48 high 15 sp with 16 dp sides, 36 high 14 sp with 12; text buttons 13 sp with 10;
    // sides: narrower for a row that must fit three, as the video sheet's)
    val small = height < 48.dp
    val fontSize = if (kind == "ghost") 13.sp else if (small) 14.sp else 15.sp
    val side = sides ?: if (kind == "ghost") 10.dp else if (small) 12.dp else 16.dp
    val (bg, fg) = when (kind) {
        "primary" -> if (enabled) C.Accent to Color.White else C.AccentBg to C.AccentText
        "danger" -> if (enabled) C.ErrorBg to C.Error else Color.Transparent to C.Faint
        "red" -> C.Field to (if (enabled) C.Error else C.Faint)  // (the design's .btn.red: Remove)
        "ghost" -> Color.Transparent to (if (enabled) C.Muted else C.Faint)
        "ghost-red" -> Color.Transparent to (if (enabled) C.Error else C.Faint)  // (the cutter's Remove cut)
        else -> C.Field to (if (enabled) C.Text else C.Faint)
    }
    Row(modifier.height(height).clip(RoundedCornerShape(10.dp)).background(bg)
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = side),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
        if (icon != null) {
            Icon(icon, fg, 16.dp)
            Spacer(Modifier.width(if (sides != null) 6.dp else 8.dp))
        }
        Text(text, color = fg, fontSize = fontSize, fontWeight = if (kind == "primary") FontWeight.Medium else null,
             maxLines = 1, softWrap = false)
    }
}

@Composable
fun IconBtn(icon: Ico, onClick: () -> Unit, size: Dp = 40.dp, tint: Color = C.Text, bg: Color = C.Field) {
    Box(Modifier.size(size).clip(RoundedCornerShape(10.dp)).background(bg).clickable(onClick = onClick),
        contentAlignment = Alignment.Center) { Icon(icon, tint, size * 0.45f) }
}

@Composable
fun Pill(status: String, text: String) {
    val (label, fg, bg) = STATUS[status] ?: Triple(status, C.Muted, C.NeutralBg)
    Text(text.ifEmpty { label }, color = fg, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1,
         modifier = Modifier.clip(RoundedCornerShape(50)).background(bg).padding(horizontal = 9.dp, vertical = 3.dp))
}

/** The listed sites' badge colours and short marks (sites.py, the desktop's letter badges). YouTube, X and Instagram
 *  are drawn instead (widgets.site_badge). */
private val SITE_MARKS = mapOf(
    "tiktok" to (0xFF101014 to "♪"), "facebook" to (0xFF1877F2 to "f"), "threads" to (0xFF101010 to "@"),
    "soundcloud" to (0xFFFF5500 to "SC"),
    "spotify" to (0xFF1EB954 to "♫"), "twitch" to (0xFF9146FF to "Tw"), "dailymotion" to (0xFF000D1A to "d"),
    "niconico" to (0xFF3C3C3C to "N"), "iwara" to (0xFF007380 to "I"), "pornhub" to (0xFFFF9900 to "ph"),
    "xvideos" to (0xFFDE2626 to "XV"), "xnxx" to (0xFF195EC8 to "XN"), "xhamster" to (0xFFEA6125 to "xH"),
    "redtube" to (0xFFCC0000 to "RT"), "youporn" to (0xFFEC567C to "YP"), "spankbang" to (0xFFB22234 to "SB"),
    "eporner" to (0xFF104178 to "EP"), "tnaflix" to (0xFFE86C00 to "TF"), "txxx" to (0xFF0076BE to "TX"),
    "rule34video" to (0xFF2E7D32 to "R34"), "peekvids" to (0xFF5A328C to "PV"))

/** Where a video comes from, as the desktop draws it (widgets.site_badge): YouTube's play button on red, an X on
 *  black, a camera on Instagram's orange-to-purple, the other listed sites' marks in their colour; nothing for sites
 *  not listed. */
@Composable
fun SiteBadge(site: String, size: Dp = 20.dp) {
    if (site == "x" && XBird.on) return BirdBadge(size)
    val mark = SITE_MARKS[site]
    if (site !in setOf("youtube", "x", "instagram") && mark == null) return
    val shape = RoundedCornerShape(size * 0.26f)
    val bg = when (site) {
        "instagram" -> Modifier.background(androidx.compose.ui.graphics.Brush.linearGradient(
            0f to Color(0xFFFEC44A), 0.35f to Color(0xFFF7543D), 0.65f to Color(0xFFD62976), 1f to Color(0xFF783CD6),
            start = androidx.compose.ui.geometry.Offset(0f, Float.POSITIVE_INFINITY),
            end = androidx.compose.ui.geometry.Offset(Float.POSITIVE_INFINITY, 0f)))
        "youtube" -> Modifier.background(Color(0xFFFF0033))
        "x" -> Modifier.background(Color(0xFF0F0F0F))
        else -> Modifier.background(Color(mark!!.first))
    }
    Box(Modifier.size(size).clip(shape).then(bg)) {
        androidx.compose.foundation.Canvas(Modifier.fillMaxSize()) {
            val s = this.size.width
            fun p(x: Float, y: Float) = androidx.compose.ui.geometry.Offset(x * s, y * s)
            fun poly(pts: List<androidx.compose.ui.geometry.Offset>) = androidx.compose.ui.graphics.Path().apply {
                moveTo(pts[0].x, pts[0].y); pts.drop(1).forEach { lineTo(it.x, it.y) }; close()
            }
            when (site) {
                "youtube" -> drawPath(poly(listOf(p(0.38f, 0.28f), p(0.38f, 0.72f), p(0.75f, 0.5f))), Color.White)
                "x" -> {  // one thick and one thin stroke
                    drawPath(poly(listOf(p(0.22f, 0.22f), p(0.38f, 0.22f), p(0.78f, 0.78f), p(0.62f, 0.78f))), Color.White)
                    drawLine(Color.White, p(0.74f, 0.22f), p(0.26f, 0.78f), strokeWidth = s * 0.07f)
                }
                "instagram" -> {  // a camera: rounded square, lens, flash
                    val w = androidx.compose.ui.graphics.drawscope.Stroke(s * 0.075f)
                    drawRoundRect(Color.White, p(0.2f, 0.2f), androidx.compose.ui.geometry.Size(0.6f * s, 0.6f * s),
                                  androidx.compose.ui.geometry.CornerRadius(0.17f * s), style = w)
                    drawCircle(Color.White, 0.135f * s, p(0.5f, 0.5f), style = w)
                    drawCircle(Color.White, 0.04f * s, p(0.66f, 0.34f))
                }
                else -> drawIntoCanvas { c ->  // the mark centred on its ink, as the desktop does
                    val text = mark!!.second
                    val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
                        color = android.graphics.Color.WHITE
                        typeface = android.graphics.Typeface.create(android.graphics.Typeface.DEFAULT,
                                                                    android.graphics.Typeface.BOLD)
                        textSize = s * when (text.length) { 1 -> 0.62f; 2 -> 0.46f; else -> 0.36f }
                    }
                    val ink = android.graphics.Rect().also { paint.getTextBounds(text, 0, text.length, it) }
                    c.nativeCanvas.drawText(text, (s - ink.width()) / 2f - ink.left, (s - ink.height()) / 2f - ink.top,
                                            paint)
                }
            }
        }
    }
}

@Composable
fun Thumbnail(card: Card) = ThumbBox(card.thumb, card.site, card.mode)

/** A card's picture: the thumbnail, the site's tile and what it saves (film / note). */
@Composable
fun ThumbBox(thumb: String, site: String, mode: String, width: Dp = 100.dp) {
    Box(Modifier.width(width).height(width * 0.56f).clip(RoundedCornerShape(8.dp)).background(C.NeutralBg)) {
        Thumbs.ready[thumb]  // (redraws when the picture arrives)
        val bmp = Thumbs.get(thumb)
        if (bmp != null) {
            Image(bmp.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        }
        Box(Modifier.padding(5.dp)) { SiteBadge(site) }
        Row(Modifier.align(Alignment.BottomStart).padding(5.dp).clip(RoundedCornerShape(5.dp))
                .background(Color.Black.copy(alpha = 0.6f)).padding(horizontal = 4.dp, vertical = 2.dp),
            horizontalArrangement = Arrangement.spacedBy(3.dp)) {
            if (mode == "Chapters only") Icon(Ico.List, Color.White, 12.dp)
            else {
                if (mode != "Audio only") Icon(Ico.Film, Color.White, 12.dp)
                if (mode != "Video only") Icon(Ico.Note, Color.White, 12.dp)
            }
        }
    }
}

// ---- main screen ---------------------------------------------------------------------------------------------------
@Composable
fun MainScreen(screen: Screen?, starting: String?, act: Actions) {
    var activity by remember { mutableStateOf(false) }
    // Back doesn't leave the app (user's choice, 2026-12-22): it closes the Activity panel, else nothing. (Menus,
    // dialogs, the keyboard and the Defaults screen take Back first.) Home leaves.
    BackHandler { if (activity) activity = false }
    Column(Modifier.fillMaxSize().background(C.Bg)) {
        TopBar(act)
        LinkRow(act)
        if (screen == null) {
            Text(starting ?: "Starting…", color = C.Muted, fontSize = 14.sp, modifier = Modifier.padding(20.dp))
            return@Column
        }
        Row(Modifier.fillMaxWidth().height(44.dp).padding(start = 16.dp, end = 2.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("Queue", color = C.Text, fontSize = 16.sp, fontWeight = FontWeight.Medium)
            val n = screen.cards.size
            Text("$n video${if (n == 1) "" else "s"}", color = C.Muted, fontSize = 13.sp, maxLines = 1,
                 softWrap = false, modifier = Modifier.padding(start = 8.dp).weight(1f))
            Btn("Clear finished", act::clearFinished, kind = "ghost", height = 36.dp)
            Btn("Remove all", act::removeAll, kind = "ghost", height = 36.dp)
        }
        if (screen.reading > 0) {  // (the desktop's busy row under the link box)
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text(if (screen.reading == 1) "Reading playlist…" else "Reading ${screen.reading} playlists…",
                     color = C.Muted, fontSize = 13.sp)
                androidx.compose.material3.LinearProgressIndicator(
                    Modifier.padding(start = 12.dp).weight(1f).height(4.dp).clip(RoundedCornerShape(2.dp)),
                    color = C.Accent, trackColor = C.Field)
            }
        }
        screen.updateProgress?.let { p ->  // (an update downloading: Menu > Check for app updates / Update yt-dlp)
            val frac = p.getDouble(1).toFloat()
            // (its own box, like a card: user 2026-12-22)
            Column(Modifier.padding(horizontal = 12.dp, vertical = 4.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp))
                    .background(C.Surface).border(1.dp, C.Border, RoundedCornerShape(12.dp))
                    .padding(horizontal = 14.dp, vertical = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${p.getString(0)}…", color = C.Text, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                         maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    Text("${(frac * 100).toInt()}%", color = C.Muted, fontSize = 13.sp,
                         modifier = Modifier.padding(start = 8.dp))
                }
                Box(Modifier.padding(top = 10.dp, bottom = 8.dp)) { Bar(frac, C.Accent) }
                if (p.getString(2).isNotEmpty()) Text(p.getString(2), color = C.Muted, fontSize = 12.sp)
            }
        }
        Box(Modifier.weight(1f)) {
            if (screen.cards.isEmpty()) {
                Text("Paste a link above, or share one from the YouTube, Spotify or TikTok app.", color = C.Muted,
                     fontSize = 14.sp, modifier = Modifier.padding(24.dp))
            }
            LazyColumn(contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(screen.cards, key = { it.uid }) { CardView(it, act) }
            }
        }
        BottomBar(screen, activity, { activity = !activity }, act)
    }
}

@Composable
fun TopBar(act: Actions) {
    var menu by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().height(56.dp).padding(start = 16.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Image(painterResource(R.mipmap.ic_launcher), null, Modifier.size(28.dp))
        // (a test build is its own app beside the released one, with the same look: it says which one this is)
        val test = androidx.compose.ui.platform.LocalContext.current.packageName.endsWith(".debug")
        Column(Modifier.padding(horizontal = 10.dp).weight(1f)) {
            Text("YouTube Downloader", color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium,
                 maxLines = 1, overflow = TextOverflow.Ellipsis, lineHeight = 20.sp)
            if (test) Text("Test build", color = Color(0xFFF5A524), fontSize = 11.sp, fontWeight = FontWeight.Medium,
                           maxLines = 1, lineHeight = 13.sp)
        }
        Btn("Defaults", act::openDefaults, height = 36.dp)
        Box {
            Box(Modifier.size(40.dp, 48.dp).clickable { menu = true }, contentAlignment = Alignment.Center) {
                Icon(Ico.More, C.Text, 20.dp)
            }
            DropdownMenu(menu, { menu = false }, Modifier.background(C.Surface)) {
                // (the design's menu: the desktop's File, Queue, View and Help, in that order)
                DropdownMenuItem({ Text("Sign-ins…", color = C.Text) }, { menu = false; act.openSignins() })
                MenuLine()
                DropdownMenuItem({ Text("Retry failed", color = C.Text) }, { menu = false; act.retryFailed() })
                DropdownMenuItem({ Text("Clear finished", color = C.Text) }, { menu = false; act.clearFinished() })
                MenuLine()
                // (the View options stay open when ticked, as ticked menu items do)
                TickItem("Dark mode", C.dark) { act.setDark(!C.dark) }
                TickItem("Twitter bird and name for X posts", XBird.on) { act.setXBird(!XBird.on) }
                MenuLine()
                DropdownMenuItem({ Text("How to use", color = C.Text) }, { menu = false; act.openGuide() })
                val canUpdate = !MenuState.busy && !MenuState.updating
                DropdownMenuItem({ Text("Update yt-dlp…", color = if (canUpdate) C.Text else C.Muted) },
                                 { menu = false; act.updateYtdlp() }, enabled = canUpdate)
                DropdownMenuItem({ Text("Check for app updates…", color = if (!MenuState.updating) C.Text else C.Muted) },
                                 { menu = false; act.checkAppUpdate() }, enabled = !MenuState.updating)
                DropdownMenuItem({ Text("About", color = C.Text) }, { menu = false; act.openAbout() })
            }
        }
    }
}

@Composable
fun LinkRow(act: Actions) {
    var text by remember { mutableStateOf("") }
    fun add() {
        if (text.isNotBlank()) {
            act.add(text)
            text = ""
        }
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp).clip(RoundedCornerShape(14.dp)).background(C.Surface)
            .padding(8.dp), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.weight(1f).height(48.dp).clip(RoundedCornerShape(10.dp)).background(C.Field)
                .padding(horizontal = 12.dp), contentAlignment = Alignment.CenterStart) {
            if (text.isEmpty()) Text("Paste a link", color = C.Muted, fontSize = 15.sp)
            BasicTextField(text, { text = it }, singleLine = true, cursorBrush = SolidColor(C.Accent),
                textStyle = TextStyle(color = C.Text, fontSize = 15.sp),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                keyboardActions = KeyboardActions(onGo = { add() }), modifier = Modifier.fillMaxWidth())
        }
        Btn("Paste", { act.paste().takeIf { it.isNotBlank() }?.let { act.add(it) } })
        Btn("Add", { add() }, kind = "primary")
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CardView(card: Card, act: Actions) {
    var menu by remember { mutableStateOf(false) }
    // tap a card: its video sheet (the desktop card's dropdowns, name, Subtitles and Chapters)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.Surface)
            .border(1.dp, C.Border, RoundedCornerShape(12.dp))
            .combinedClickable(onLongClick = { act.openPress(card.uid) }) { act.openSheet(card.uid) }.padding(10.dp)) {
        Row {
            Thumbnail(card)
            Column(Modifier.padding(start = 10.dp).weight(1f)) {
                Text(card.title, color = C.Text, fontSize = 15.sp, fontWeight = FontWeight.Medium, maxLines = 2,
                     overflow = TextOverflow.Ellipsis, lineHeight = 19.sp)
                Spacer(Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(card.meta, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                         modifier = Modifier.weight(1f))
                    Pill(card.status, card.pill)
                }
            }
            Box {
                Box(Modifier.size(28.dp, 40.dp).clickable { menu = true }, contentAlignment = Alignment.Center) {
                    Icon(Ico.More, C.Muted, 16.dp)
                }
                DropdownMenu(menu, { menu = false }, Modifier.background(C.Surface)) {
                    DropdownMenuItem({ Text("Remove", color = C.Error) }, {
                        android.util.Log.i("ytdown", "card Remove tapped")
                        menu = false
                        act.remove(card.uid)
                    })
                }
            }
        }
        if (card.error.isNotEmpty() && card.status in setOf("failed", "unavailable", "blocked")) {
            Row(Modifier.padding(top = 8.dp)) {
                Icon(Ico.Warn, if (card.status == "blocked") C.Warn else C.Error, 15.dp,
                     Modifier.padding(top = 2.dp))
                Text(card.error, color = if (card.status == "blocked") C.Warn else C.Error, fontSize = 13.sp,
                     maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 6.dp))
            }
        }
        Spacer(Modifier.height(8.dp))
        when (card.status) {
            "downloading", "processing" -> {
                Text(card.detail, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Spacer(Modifier.height(6.dp))
                Bar(if (card.status == "processing" && card.frac == 0.0) 1f else card.frac.toFloat(), C.Accent)
            }
            "done" -> {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(card.detail, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                         modifier = Modifier.weight(1f))
                    IconBtn(Ico.Play, { act.open(card) })
                    IconBtn(Ico.Folder, { act.showFolder(card) })
                }
                Spacer(Modifier.height(6.dp))
                Bar(1f, C.Success)
            }
            else -> Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(Modifier.weight(1f).height(40.dp).clip(RoundedCornerShape(10.dp)).background(C.Field)
                        .padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(card.line, color = C.Text, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                         modifier = Modifier.weight(1f))
                }
                when (card.status) {
                    "ready" -> IconBtn(Ico.Download, { act.downloadOne(card.uid) })
                    "failed", "cancelled", "blocked", "unavailable" -> IconBtn(Ico.Retry, { act.downloadOne(card.uid) })
                    else -> {}
                }
            }
        }
        // ready: e.g. YouTube's bot check (wait, then again); cancelled: "Continues where it stopped."
        if (card.status in setOf("ready", "cancelled") && card.detail.isNotEmpty()) {
            Text(card.detail, color = if (card.status == "ready") C.Warn else C.Muted, fontSize = 13.sp, maxLines = 2,
                 modifier = Modifier.padding(top = 6.dp))
        }
    }
}

@Composable
fun Bar(frac: Float, color: Color) {
    Box(Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(C.NeutralBg)) {
        Box(Modifier.fillMaxWidth(frac.coerceIn(0f, 1f)).height(4.dp).background(color))
    }
}

@Composable
fun BottomBar(screen: Screen, activity: Boolean, toggle: () -> Unit, act: Actions) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp)).background(C.Surface)
            .padding(horizontal = 16.dp, vertical = 8.dp)) {
        Box(Modifier.align(Alignment.CenterHorizontally).width(36.dp).height(4.dp).clip(RoundedCornerShape(2.dp))
                .background(C.BorderStrong))
        Row(Modifier.fillMaxWidth().clickable(onClick = toggle).padding(vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text(screen.summary, color = C.Muted, fontSize = 14.sp, modifier = Modifier.weight(1f))
            Icon(if (activity) Ico.ChevDown else Ico.ChevUp, C.Muted, 14.dp)
            Text(" Activity", color = C.Muted, fontSize = 14.sp)
        }
        if (activity) ActivityPanel(screen, act)
        Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (screen.busy) Btn("Downloading…", {}, Modifier.weight(1f), kind = "primary", enabled = false)
            else Btn(if (screen.startable > 0) "Download all (${screen.startable})" else "Download all",
                     act::downloadAll, Modifier.weight(1f), kind = "primary", enabled = screen.startable > 0)
            Btn("Cancel", act::cancel, kind = "danger", enabled = screen.busy)
        }
    }
}

@Composable
fun ActivityPanel(screen: Screen, act: Actions) {
    Column(Modifier.fillMaxWidth().heightIn(max = 320.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("${screen.log.size} entries", color = C.Muted, fontSize = 13.sp, modifier = Modifier.weight(1f))
            Btn("Copy", {
                act.copyLog(screen.log.joinToString("\n") { "${it.getString(0)}  ${it.getString(2)}  ${it.getString(3)}" })
            }, kind = "ghost", height = 36.dp)
            Btn("Clear", act::clearLog, kind = "ghost", height = 36.dp)
        }
        LazyColumn(Modifier.clip(RoundedCornerShape(10.dp)).background(C.Bg).padding(10.dp)) {
            items(screen.log.reversed()) { e ->
                val dot = when (e.getString(1)) { "ok" -> C.Success; "warn" -> C.Warn; "error" -> C.Error
                    else -> C.Accent }
                Row(Modifier.padding(vertical = 5.dp)) {
                    Text(e.getString(0), color = C.Muted, fontSize = 12.sp)
                    Box(Modifier.padding(horizontal = 8.dp, vertical = 6.dp).size(6.dp).clip(RoundedCornerShape(3.dp))
                            .background(dot))
                    Column {
                        Text(e.getString(2), color = C.Text, fontSize = 13.sp)
                        if (e.getString(3).isNotEmpty()) Text(e.getString(3), color = C.Muted, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}

/** A line between the menu's groups (the design's hr). */
@Composable
fun MenuLine() = Box(Modifier.padding(vertical = 4.dp).fillMaxWidth().height(1.dp).background(C.Border))

/** A menu item with a tick box (the desktop's checked View items). */
@Composable
fun TickItem(text: String, on: Boolean, toggle: () -> Unit) {
    DropdownMenuItem({ Text(text, color = C.Text) }, toggle, trailingIcon = {
        Box(Modifier.padding(start = 8.dp).size(20.dp).clip(RoundedCornerShape(5.dp))
                .background(if (on) C.Accent else Color.Transparent)
                .border(1.5.dp, if (on) C.Accent else C.Muted, RoundedCornerShape(5.dp)),
            contentAlignment = Alignment.Center) {
            if (on) Icon(Ico.Check, Color.White, 12.dp)
        }
    })
}

/** Menu > How to use: the desktop's guide with the phone's words (phone.GUIDE), as [[heading, [paragraphs]]]. */
@Composable
fun GuideScreen(sections: org.json.JSONArray, back: () -> Unit) {
    BackHandler(onBack = back)
    Column(Modifier.fillMaxSize().background(C.Bg)) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clickable(onClick = back), contentAlignment = Alignment.Center) {
                Icon(Ico.Back, C.Text, 22.dp)
            }
            Text("How to use", color = C.Text, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                   .padding(start = 16.dp, end = 16.dp, bottom = 28.dp)) {
            Text("How to use YouTube Downloader", color = C.Text, fontSize = 18.sp, fontWeight = FontWeight.Medium,
                 modifier = Modifier.padding(top = 4.dp, bottom = 2.dp))
            for (i in 0 until sections.length()) {
                val s = sections.getJSONArray(i)
                Text(s.getString(0), color = C.AccentText, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                     modifier = Modifier.padding(top = 16.dp))
                val ps = s.getJSONArray(1)
                for (j in 0 until ps.length()) {
                    Text(ps.getString(j), color = C.Text, fontSize = 14.sp, lineHeight = 20.sp,
                         modifier = Modifier.padding(top = 8.dp))
                }
            }
        }
    }
}

/** A question before something that can't be undone (the desktop's ChoiceDialog): [title, text, keep, do it]. */
class Question(val title: String, val text: String, val keep: String, val go: String,
               val goKind: String = "danger", val action: () -> Unit)

@Composable
fun QuestionDialog(q: Question, close: () -> Unit) {
    androidx.compose.ui.window.Dialog(onDismissRequest = close) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.Surface)
                .border(1.dp, C.Border, RoundedCornerShape(16.dp)).padding(20.dp)) {
            Text(q.title, color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium, lineHeight = 22.sp)
            Text(q.text, color = C.Muted, fontSize = 14.sp, lineHeight = 20.sp, modifier = Modifier.padding(top = 10.dp))
            Row(Modifier.fillMaxWidth().padding(top = 18.dp), horizontalArrangement = Arrangement.spacedBy(8.dp,
                Alignment.End)) {
                // (no "keep" answer: a message with only OK)
                if (q.keep.isNotEmpty()) Btn(q.keep, close, kind = "ghost", height = 40.dp)
                Btn(q.go, { close(); q.action() }, kind = if (q.keep.isEmpty()) "primary" else q.goKind, height = 40.dp)
            }
        }
    }
}

/** "Checking for app updates…" while GitHub is asked: it goes by itself when the answer (or the failure) is there. */
@Composable
fun CheckingDialog(text: String) {
    androidx.compose.ui.window.Dialog(onDismissRequest = {}) {
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.Surface)
                .border(1.dp, C.Border, RoundedCornerShape(16.dp)).padding(20.dp),
            verticalAlignment = Alignment.CenterVertically) {
            androidx.compose.material3.CircularProgressIndicator(Modifier.size(24.dp), color = C.Accent,
                                                                 strokeWidth = 3.dp, trackColor = C.Border)
            Text(text, color = C.Text, fontSize = 15.sp, lineHeight = 20.sp, modifier = Modifier.padding(start = 16.dp))
        }
    }
}

// ---- Defaults ------------------------------------------------------------------------------------------------------
class DefaultsState(j: JSONObject) {
    val site: String = j.getString("site")
    val sites = j.getJSONArray("sites").let { a -> List(a.length()) { a.getJSONArray(it).let { p -> p.getString(0) to p.getString(1) } } }
    val modes = j.getJSONArray("modes").let { a -> List(a.length()) { a.getString(it) } }
    val s: JSONObject = j.getJSONObject("settings")
    val qualities = j.getJSONArray("qualities").let { a -> List(a.length()) { a.getString(it) } }
    val videoFormats = j.getJSONArray("video_formats").let { a -> List(a.length()) { a.getString(it) } }
    val audioFormats = j.getJSONArray("audio_formats").let { a -> List(a.length()) { a.getString(it) } }
    val audioQualities = j.getJSONArray("audio_qualities").let { a -> List(a.length()) { a.getString(it) } }
    val chapterFormats = pairs(j.getJSONArray("chapter_formats"))
    val lossless = j.getJSONArray("lossless").let { a -> List(a.length()) { a.getString(it) } }
    val inQueue = j.getInt("in_queue")
}

@Composable
fun DefaultsScreen(d: DefaultsState, back: () -> Unit, setSite: (String) -> Unit, set: (String, Any) -> Unit,
                   apply: () -> Unit) {
    val s = d.s
    val mode = s.getString("mode")
    Column(Modifier.fillMaxSize().background(C.Bg).verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clickable(onClick = back), contentAlignment = Alignment.Center) {
                Icon(Ico.Back, C.Text, 22.dp)
            }
            Text("Defaults", color = C.Text, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
        }
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Label("Defaults for")
            Dropdown(d.sites.first { it.first == d.site }.second, d.sites.map { it.second }) { k ->
                setSite(d.sites[k].first)
            }
            ModeSwitch(d.modes, mode) { set("mode", it) }
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.Surface).padding(14.dp),
                   verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when (mode) {
                    "Chapters only" -> {
                        Label("Chapters format")
                        Dropdown(d.chapterFormats.firstOrNull { it.first == s.getString("chapters_format") }?.second
                                     ?: s.getString("chapters_format"), d.chapterFormats.map { it.second }) {
                            set("chapters_format", d.chapterFormats[it].first)
                        }
                    }
                    "Audio only" -> Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Column(Modifier.weight(1f)) {
                            Label("Audio format")
                            Dropdown(s.getString("audio_format"), d.audioFormats) { set("audio_format", d.audioFormats[it]) }
                        }
                        if (s.getString("audio_format") !in d.lossless) Column(Modifier.weight(1f)) {
                            Label("Quality")
                            Dropdown(s.getString("audio_quality"), d.audioQualities) { set("audio_quality", d.audioQualities[it]) }
                        }
                    }
                    else -> Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Column(Modifier.weight(0.42f)) {
                            Label("Max quality")
                            Dropdown(s.getString("quality"), d.qualities) { set("quality", d.qualities[it]) }
                        }
                        Column(Modifier.weight(0.58f)) {
                            Label("Video format")
                            Dropdown(s.getString("video_format"), d.videoFormats) { set("video_format", d.videoFormats[it]) }
                        }
                    }
                }
                if (mode != "Chapters only") {
                    Row(Modifier.fillMaxWidth().clickable { set("tags", !s.getBoolean("tags")) }.padding(vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        CheckBox(s.getBoolean("tags"))
                        Text("Save video info in the file", color = C.Text, fontSize = 15.sp,
                             modifier = Modifier.padding(start = 12.dp))
                    }
                }
                val name = d.sites.first { it.first == d.site }.second
                Btn(if (d.site == "other") "Apply to other sites' videos in queue" else "Apply to $name videos in queue",
                    apply, Modifier.fillMaxWidth(), enabled = d.inQueue > 0)
            }
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.Surface).padding(14.dp)) {
                Label("Save to")
                Text(if (mode == "Audio only") "Music/YouTubeDownloader" else "Download/YouTubeDownloader",
                     color = C.Text, fontSize = 15.sp, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}

@Composable
fun Label(text: String, modifier: Modifier = Modifier) =
    Text(text, color = C.Muted, fontSize = 13.sp, modifier = modifier.padding(bottom = 4.dp))

@Composable
fun CheckBox(on: Boolean) {
    Box(Modifier.size(22.dp).clip(RoundedCornerShape(5.dp)).background(if (on) C.Accent else Color.Transparent)
            .border(1.5.dp, if (on) C.Accent else C.BorderStrong, RoundedCornerShape(5.dp)),
        contentAlignment = Alignment.Center) { if (on) Icon(Ico.Check, Color.White, 14.dp) }
}

@Composable
fun Dropdown(current: String, choices: List<String>, enabled: Boolean = true, pick: (Int) -> Unit) {
    var open by remember { mutableStateOf(false) }
    var fieldWidth by remember { mutableStateOf(0.dp) }
    val density = LocalDensity.current
    Box {
        Row(Modifier.fillMaxWidth().height(48.dp).onSizeChanged { fieldWidth = with(density) { it.width.toDp() } }
                .clip(RoundedCornerShape(10.dp)).background(C.Field)
                .clickable(enabled = enabled) { open = true }.padding(horizontal = 14.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text(current, color = if (enabled) C.Text else C.Muted, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                 modifier = Modifier.weight(1f))
            Icon(Ico.ChevDown, C.Muted, 14.dp)
        }
        // (the list as wide as its field, as the desktop's dropdowns)
        DropdownMenu(open, { open = false }, Modifier.width(fieldWidth).background(C.Surface)) {
            choices.forEachIndexed { k, c ->
                DropdownMenuItem({ Text(c, color = if (c == current) C.AccentText else C.Text) },
                                 { open = false; pick(k) })
            }
        }
    }
}

@Composable
fun ModeSwitch(modes: List<String>, current: String, enabled: Boolean = true, bg: Color = C.Surface,
               pick: (String) -> Unit) {
    val all = listOf("Video + audio", "Video only", "Audio only", "Chapters only")
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(bg).padding(5.dp)) {
        for (row in all.chunked(2)) Row {
            for (m in row) {
                val on = m == current
                val can = m in modes && enabled
                Box(Modifier.weight(1f).height(48.dp).clip(RoundedCornerShape(10.dp))
                        .background(if (on) C.Accent else Color.Transparent)
                        .clickable(enabled = can && !on) { pick(m) }, contentAlignment = Alignment.Center) {
                    Text(m, color = if (on) Color.White else if (can) C.Text else C.Faint, fontSize = 15.sp,
                         fontWeight = if (on) FontWeight.Medium else null)
                }
            }
        }
    }
}
