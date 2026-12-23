package app.ytdown

import android.graphics.Bitmap
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.text
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt

const val MIN_CUT = 0.5  // (cutter.py) shortest result allowed
const val MIN_SPAN = 2.0  // seconds across the timeline at the deepest zoom
const val PREVIEW_SECONDS = 4.0  // "Play" under End: how long before the end it starts
val TICK_STEPS = listOf(0.04, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 900.0,
                        1800.0, 3600.0, 7200.0)

/** engine.fmt_time: 1:02:03 / 4:05, with .250 milliseconds when ms. */
fun fmtTime(seconds: Double, ms: Boolean = false): String {
    val sec = max(0.0, seconds)
    var whole = sec.toLong()
    var millis = 0
    if (ms) {
        millis = ((sec - whole) * 1000).roundToInt()
        if (millis == 1000) { whole += 1; millis = 0 }
    }
    val h = whole / 3600
    val m = whole / 60 % 60
    val s = whole % 60
    val text = if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
    return if (ms) "$text.%03d".format(millis) else text
}

/** phone.cut_state: the open Cut screen. */
class CutState(j: JSONObject) {
    val uid: String = j.getString("uid")
    val v = j.getInt("v")
    val title: String = j.getString("title")
    val dur = j.getDouble("dur")
    val fps = j.getDouble("fps").let { if (it > 0) it else 30.0 }
    val video: String = j.getString("video")
    val audio: String = j.getString("audio")
    val aspect = j.getDouble("aspect").let { if (it > 0) it else 16.0 / 9 }
    val ready = j.getBoolean("ready")
    val error: String = j.getString("error")
    val note: String = j.getString("note")
    val wave = j.getInt("wave")
    val start = j.getDouble("start")
    val end = j.getDouble("end")
    val exact = j.getBoolean("exact")
    val hasCut = j.getBoolean("has_cut")
    val audioOnly = j.getBoolean("audio_only")
}

/** What the Cut screen asks of the app (the Python calls run off the screen's thread). */
interface CutActions {
    fun peaks(t0: Double, t1: Double, columns: Int, done: (FloatArray) -> Unit)
    fun tile(t: Double, w: Int, h: Int, done: (Bitmap?) -> Unit)
    fun findSound(done: (Pair<Double, Double>?) -> Unit)
    fun typed(which: String, text: String, start: Double, end: Double, dur: Double, done: (JSONObject) -> Unit)
    fun save(start: Double, end: Double, exact: Boolean)
    fun removeCut()
    fun close()
}

/** The editor's state and rules (cutter.CutDialog's, without the window). */
class CutModel(first: CutState) {
    var dur by mutableDoubleStateOf(first.dur)
    var fps = first.fps
    var start by mutableDoubleStateOf(first.start)
    var end by mutableDoubleStateOf(if (first.hasCut) first.end else first.dur)
    var exact by mutableStateOf(first.exact)
    var playhead by mutableDoubleStateOf(first.start)
    var v0 by mutableDoubleStateOf(0.0)
    var v1 by mutableDoubleStateOf(max(first.dur, MIN_SPAN))
    var ready by mutableStateOf(false)
    var playing by mutableStateOf(false)
    var loop by mutableStateOf(false)
    var stopAt: Double? = null  // where playing stops (null: the end of the video)
    var flash by mutableStateOf("")  // the desktop's status line
    var flashColor by mutableStateOf(C.Muted)
    var flashes by mutableIntStateOf(0)
    var player: ExoPlayer? = null

    /** The source is loaded: its exact length (cutter._source_ready). */
    fun loaded(s: CutState) {
        fps = s.fps
        if (s.dur > 0 && s.dur != dur) {
            val atEnd = end >= dur - 0.0005  // (the end isn't cut)
            dur = s.dur
            end = if (atEnd) dur else min(end, dur)
            start = max(0.0, min(start, end - MIN_CUT))
            playhead = min(playhead, dur)
        }
        v0 = 0.0
        v1 = max(dur, MIN_SPAN)
        ready = true
    }

    fun snap(t: Double): Double {
        val c = max(0.0, min(dur, t))
        if (c >= dur - 0.5 / fps) return dur  // the very end isn't always on a frame
        return if (ready) min(dur, (c * fps).roundToInt() / fps) else (c * 1000).roundToInt() / 1000.0
    }

    fun say(text: String, color: Color) {
        flash = text
        flashColor = color
        flashes++
    }

    fun seek(t: Double, exactFrame: Boolean = true) {
        val p = player ?: return
        p.setSeekParameters(if (exactFrame) SeekParameters.EXACT else SeekParameters.CLOSEST_SYNC)
        p.seekTo((t * 1000).toLong())
    }

    fun setPlayhead(t: Double, scrub: Boolean = false) {
        if (playing) stop()
        playhead = snap(t)
        follow(playhead)
        seek(playhead, !scrub)
    }

    fun step(dt: Double) = setPlayhead(playhead + dt)

    fun follow(t: Double) {
        if (t < v0 || t > v1) {
            val span = v1 - v0
            setView(t - span * 0.2, t + span * 0.8)
        }
    }

    fun moveHandle(which: String, t: Double) {
        val s = snap(t)
        if (which == "start") {
            start = max(0.0, min(s, end - MIN_CUT))
            playhead = start
        } else {
            end = min(dur, max(s, start + MIN_CUT))
            playhead = end
        }
        seek(playhead, false)
    }

    fun markAtPlayhead(which: String) {
        if (which == "start") {
            if (playhead >= end - MIN_CUT) return say("The start must be before the end", C.Warn)
            start = playhead
        } else {
            if (playhead <= start + MIN_CUT) return say("The end must be after the start", C.Warn)
            end = playhead
        }
    }

    fun setView(a: Double, b: Double) {
        if (!ready) return  // (no zooming or scrolling the timeline before the video has loaded)
        val whole = max(dur, MIN_SPAN)
        val span = max(MIN_SPAN, min(b - a, whole))
        val s = max(0.0, min(a, whole - span))
        v0 = s
        v1 = s + span
    }

    fun zoomTo(which: String) {
        if (!ready) return
        val t = if (which == "start") start else end
        setView(t - 5, t + 5)
        setPlayhead(t)
    }

    fun reset() {
        start = 0.0
        end = dur
    }

    // ---- playing ----
    fun play(t0: Double, t1: Double?) {
        val p = player ?: return
        stopAt = t1
        p.setSeekParameters(SeekParameters.EXACT)
        p.seekTo((t0 * 1000).toLong())
        playhead = t0
        p.play()
        playing = true
    }

    fun stop() {
        player?.pause()
        playing = false
    }

    /** Up to the end marker; from the marker on (to hear past it), up to the end of the video. */
    fun togglePlay() {
        if (playing) return stop()
        val beforeEnd = playhead < end - 0.25 && end < dur - 0.0005
        play(playhead, if (beforeEnd) end else null)
    }

    /** While playing: the playhead follows the sound; at the stop it stops, or the loop starts the cut again. */
    fun tick() {
        val p = player ?: return
        if (!playing) return
        val t = p.currentPosition / 1000.0
        val stop = stopAt ?: dur
        if (t >= stop - 0.01 || p.playbackState == Player.STATE_ENDED) {
            if (loop) {
                play(start, end)
            } else {
                stop()
                playhead = snap(stop)
                seek(playhead)
            }
            return
        }
        playhead = t
        follow(t)
    }
}

@OptIn(UnstableApi::class)
private fun buildPlayer(context: android.content.Context, s: CutState, at: Double): ExoPlayer {
    val ds = DefaultDataSource.Factory(context)
    fun source(u: String): MediaSource = ProgressiveMediaSource.Factory(ds).createMediaSource(
        MediaItem.fromUri(if (u.startsWith("/")) Uri.fromFile(File(u)) else Uri.parse(u)))
    val media = when {
        s.video.isEmpty() -> source(s.audio)
        s.audio.isEmpty() || s.audio == s.video -> source(s.video)
        // (picture and sound are separate streams on YouTube: played together, cut to the shorter)
        else -> MergingMediaSource(false, true, source(s.video), source(s.audio))
    }
    return ExoPlayer.Builder(context).build().apply {
        setMediaSource(media)
        setSeekParameters(SeekParameters.EXACT)
        seekTo((at * 1000).toLong())
        prepare()
    }
}

/** Cut the start and end (docs/android_design, "cut"; the desktop's Cut window at phone size). */
@OptIn(UnstableApi::class)
@Composable
fun CutScreen(s: CutState, act: CutActions) {
    val m = remember(s.uid) { CutModel(s) }
    val context = LocalContext.current
    BackHandler { act.close() }
    LaunchedEffect(s.ready, s.dur) { if (s.ready && !m.ready) m.loaded(s) }
    // the player, once the streams are known
    val player = remember(s.uid, s.video, s.audio) {
        if (s.ready && (s.video.isNotEmpty() || s.audio.isNotEmpty())) buildPlayer(context, s, m.playhead) else null
    }
    DisposableEffect(player) {
        m.player = player
        onDispose { player?.release(); if (m.player === player) m.player = null }
    }
    LaunchedEffect(player) {
        while (true) {
            m.tick()
            delay(30)
        }
    }
    LaunchedEffect(m.flashes) { if (m.flash.isNotEmpty()) { delay(5000); m.flash = "" } }

    Column(Modifier.fillMaxSize().background(C.Bg)) {
        // header
        Row(Modifier.fillMaxWidth().height(60.dp).padding(start = 4.dp, end = 16.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clip(RoundedCornerShape(24.dp)).clickable { act.close() },
                contentAlignment = Alignment.Center) { Icon(Ico.Close, C.Text, 18.dp) }
            Column(Modifier.padding(start = 4.dp)) {
                Text("Cut the start and end", color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium)
                Row {  // (a long title is shortened, the length stays)
                    Text(s.title, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                         modifier = Modifier.weight(1f, fill = false))
                    Text(" · ${fmtTime(m.dur)}", color = C.Muted, fontSize = 13.sp, maxLines = 1)
                }
            }
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
            Preview(s, m, player)
            Transport(m)
            Timeline(s, m, act)
            CutFields(s, m, act)
        }
        // footer
        Row(Modifier.fillMaxWidth().background(C.Surface).padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            if (s.hasCut) Btn("Remove cut", { act.removeCut() }, kind = "ghost-red", sides = 8.dp)
            Spacer(Modifier.weight(1f))
            Btn("Cancel", { act.close() }, kind = "ghost")
            Spacer(Modifier.width(8.dp))
            Btn("Save cut", { act.save(m.start, m.end, m.exact) }, kind = "primary", enabled = m.dur > 0)
        }
    }
}

/** A time whose digits all take the widest digit's room, so the text keeps its place while the numbers run
 *  (the phone's own font may draw a 1 narrower than an 8). */
@Composable
private fun SteadyTime(text: String, color: Color, size: TextUnit, weight: FontWeight? = null) {
    val style = LocalTextStyle.current.merge(TextStyle(color = color, fontSize = size, fontWeight = weight))
    val measurer = rememberTextMeasurer()
    val digit = with(LocalDensity.current) {
        remember(style) { ('0'..'9').maxOf { measurer.measure(it.toString(), style).size.width } }.toDp()
    }
    Row(Modifier.clearAndSetSemantics { this.text = AnnotatedString(text) }) {  // (read out as one time, not digit by digit)
        for (ch in text) {
            if (ch.isDigit()) Box(Modifier.width(digit), contentAlignment = Alignment.Center) { Text(ch.toString(), style = style) }
            else Text(ch.toString(), style = style)
        }
    }
}

@OptIn(UnstableApi::class)
@Composable
private fun Preview(s: CutState, m: CutModel, player: ExoPlayer?) {
    BoxWithConstraints(Modifier.fillMaxWidth().background(Color.Black)) {
        val h = min(maxWidth.value / s.aspect.toFloat(), 240f).dp
        Box(Modifier.fillMaxWidth().height(h).clickable(enabled = player != null) { m.togglePlay() }) {
            if (player != null) {
                AndroidView({ ctx ->
                    PlayerView(ctx).apply {
                        useController = false
                        resizeMode = AspectRatioFrameLayout.RESIZE_MODE_FIT
                        setShutterBackgroundColor(android.graphics.Color.BLACK)
                        this.player = player
                    }
                }, Modifier.fillMaxSize(), update = { it.player = player })
            }
            val message = when {
                s.error.isNotEmpty() -> s.error
                !s.ready -> "Loading video…"
                else -> ""
            }
            if (message.isNotEmpty()) {
                Text(message, color = C.Muted, fontSize = 14.sp, textAlign = TextAlign.Center, lineHeight = 19.sp,
                     modifier = Modifier.align(Alignment.Center).padding(24.dp))
            }
            Box(Modifier.align(Alignment.BottomStart).padding(10.dp).clip(RoundedCornerShape(6.dp))
                    .background(Color.Black.copy(alpha = 0.7f)).padding(horizontal = 8.dp, vertical = 4.dp)) {
                SteadyTime("${fmtTime(m.playhead, true)} / ${fmtTime(m.dur, true)}", Color.White, 13.sp, FontWeight.Medium)
            }
        }
    }
}

@Composable
private fun Transport(m: CutModel) {
    @Composable
    fun IconBtn(icon: Ico, on: Boolean = false, enabled: Boolean = true, click: () -> Unit) {
        Box(Modifier.size(42.dp, 44.dp).clip(RoundedCornerShape(10.dp))
                .background(if (on) C.AccentBg else C.Field).clickable(enabled = enabled, onClick = click),
            contentAlignment = Alignment.Center) {
            Icon(icon, if (!enabled) C.Faint else if (on) C.AccentText else C.Text, 16.dp)
        }
    }
    val can = m.ready
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        IconBtn(Ico.ToStart, enabled = can) { m.setPlayhead(m.start) }
        IconBtn(Ico.Prev, enabled = can) { m.step(-1 / m.fps) }
        Btn(if (m.playing) "Pause" else "Play", { m.togglePlay() }, Modifier.weight(1f), kind = "primary",
            height = 44.dp, icon = if (m.playing) Ico.Pause else Ico.Play, enabled = can, sides = 8.dp)
        IconBtn(Ico.Next, enabled = can) { m.step(1 / m.fps) }
        IconBtn(Ico.ToEnd, enabled = can) { m.setPlayhead(m.end) }
        IconBtn(Ico.Loop, on = m.loop) { m.loop = !m.loop }
    }
}

// the timeline's rows, in dp (the design's)
private const val L = 14f
private const val OV0 = 6f
private const val OV1 = 12f
private const val RU0 = 16f
private const val RU1 = 32f
private const val ST0 = 34f
private const val ST1 = 62f
private const val WV0 = 64f
private const val WV1 = 90f
private const val LB0 = 95f
private const val LB1 = 115f

@Composable
private fun Timeline(s: CutState, m: CutModel, act: CutActions) {
    val density = LocalDensity.current
    var size by remember { mutableStateOf(IntSize.Zero) }
    val tiles = remember(s.uid) { mutableStateMapOf<String, ImageBitmap>() }
    val asked = remember(s.uid) { HashSet<String>() }
    var peaks by remember(s.uid) { mutableStateOf(FloatArray(0)) }
    var peaksFor by remember(s.uid) { mutableStateOf(Triple(0.0, 0.0, 0)) }
    val dp = density.density
    // the waveform for the columns in view (asked again when the view moves or more sound has loaded)
    val cols = ((size.width - 2 * L * dp) / (2 * dp)).toInt()  // (one value per 2 dp)
    LaunchedEffect(m.v0, m.v1, s.wave, cols, m.ready) {
        if (!m.ready || cols <= 0) return@LaunchedEffect
        delay(40)  // (a drag moves the view many times a second: only the last asks)
        val want = Triple(m.v0, m.v1, cols)
        act.peaks(m.v0, m.v1, cols) { p -> peaks = p; peaksFor = want }
    }
    var dragging by remember { mutableStateOf("") }

    Column(Modifier.padding(horizontal = 12.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.Surface)
               .border(1.dp, C.Border, RoundedCornerShape(12.dp))) {
        Canvas(Modifier.fillMaxWidth().height(LB1.dp + 4.dp).onSizeChanged { size = it }
                   .pointerInput(s.uid) {
                       detectTapGestures { o ->
                           if (!m.ready) return@detectTapGestures
                           val l = L * dp
                           val r = size.width - L * dp
                           if (o.y < (OV1 + 2) * dp) {  // the overview: the view centres there
                               val t = (o.x - l) / (r - l) * max(m.dur, MIN_SPAN)
                               val span = m.v1 - m.v0
                               m.setView(t - span / 2, t + span / 2)
                           } else {
                               m.setPlayhead(m.v0 + (o.x - l) / (r - l) * (m.v1 - m.v0))
                           }
                       }
                   }
                   .pointerInput(s.uid) {
                       var grabX = 0f
                       var viewAt = 0.0
                       detectDragGestures(
                           onDragStart = { o ->
                               val l = L * dp
                               val r = size.width - L * dp
                               fun x(t: Double) = (l + (t - m.v0) / (m.v1 - m.v0) * (r - l)).toFloat()
                               dragging = when {
                                   !m.ready -> ""
                                   o.y < (OV1 + 2) * dp -> "overview"
                                   o.y > ST0 * dp && abs(o.x - x(m.start)) < 22 * dp &&
                                       abs(o.x - x(m.start)) <= abs(o.x - x(m.end)) -> "start"
                                   o.y > ST0 * dp && abs(o.x - x(m.end)) < 22 * dp -> "end"
                                   o.y > LB0 * dp - 2 * dp -> "view"  // (under the track: the view scrolls)
                                   else -> "playhead"
                               }
                               grabX = o.x
                               viewAt = m.v0
                               if (dragging == "start" || dragging == "end") m.stop()
                           },
                           onDrag = { change, _ ->
                               change.consume()
                               val l = L * dp
                               val r = size.width - L * dp
                               val px = change.position.x
                               val t = m.v0 + (px - l) / (r - l) * (m.v1 - m.v0)
                               when (dragging) {
                                   "start", "end" -> m.moveHandle(dragging, t)
                                   "playhead" -> m.setPlayhead(t, scrub = true)
                                   "overview" -> {
                                       val c = (px - l) / (r - l) * max(m.dur, MIN_SPAN)
                                       val span = m.v1 - m.v0
                                       m.setView(c - span / 2, c + span / 2)
                                   }
                                   "view" -> {
                                       val span = m.v1 - m.v0
                                       val a = viewAt - (px - grabX) / (r - l) * span
                                       m.setView(a, a + span)
                                   }
                               }
                           },
                           onDragEnd = {
                               if (dragging != "" && dragging != "overview" && dragging != "view") m.seek(m.playhead)
                               dragging = ""
                           })
                   }) {
            val l = L * dp
            val r = this.size.width - L * dp
            if (m.dur <= 0 || r <= l) return@Canvas
            fun x(t: Double) = (l + (t - m.v0) / (m.v1 - m.v0) * (r - l)).toFloat()
            fun ox(t: Double) = (l + t / max(m.dur, MIN_SPAN) * (r - l)).toFloat()
            fun d(v: Float) = v * dp
            // overview: the whole video, the kept part, what the timeline shows
            drawRoundRect(C.Field, Offset(l, d(OV0 + 1)), Size(r - l, d(4f)), CornerRadius(d(2f)))
            drawRect(C.AccentBg, Offset(ox(m.start), d(OV0 + 1)), Size(ox(m.end) - ox(m.start), d(4f)))
            val vx0 = ox(m.v0)
            val vx1 = max(ox(m.v1), vx0 + d(6f))
            drawRoundRect(C.Accent, Offset(vx0, d(OV0 - 2)), Size(vx1 - vx0, d(10f)), CornerRadius(d(3f)),
                          style = Stroke(d(1.5f)))
            // ruler
            val step = TICK_STEPS.firstOrNull { it >= (m.v1 - m.v0) / (r - l) * d(70f) } ?: TICK_STEPS.last()
            val paint = android.graphics.Paint().apply {
                color = android.graphics.Color.rgb(0x98, 0x9A, 0xA4); textSize = d(11f); isAntiAlias = true
            }
            var t = (m.v0 / step).toInt() * step
            while (t <= m.v1 + step) {
                val tx = x(t)
                if (tx >= l - 1 && tx <= r + 1) {
                    drawLine(C.Faint, Offset(tx, d(RU1 - 5)), Offset(tx, d(RU1)), d(1f))
                    drawContext.canvas.nativeCanvas.drawText(fmtTime(t, step < 1), tx + d(3f), d(RU0 + 10), paint)
                }
                t += step
            }
            clipRect(l, d(ST0), r, d(WV1)) {
                // filmstrip
                val th = d(ST1 - ST0)
                val tw = max(d(20f), th * s.aspect.toFloat())
                drawRect(C.Field, Offset(l, d(ST0)), Size(r - l, th))
                if (m.ready) {
                    val tileDur = (m.v1 - m.v0) * tw / (r - l)
                    val k0 = (m.v0 / tileDur).toInt()
                    val n = ((r - l) / tw).toInt() + 2
                    val wpx = tw.roundToInt()
                    val hpx = th.roundToInt()
                    for (k in k0 until k0 + n) {
                        val t0 = k * tileDur
                        if (x(t0) > r || t0 > m.dur) break
                        val tm = t0 + tileDur / 2
                        val key = "%.2f-%d".format(tm, wpx)
                        val img = tiles[key]
                        if (img != null) {
                            drawImage(img, dstOffset = androidx.compose.ui.unit.IntOffset(x(t0).roundToInt(), d(ST0).roundToInt()),
                                      dstSize = IntSize(wpx, hpx))
                        } else if (asked.add(key)) {
                            act.tile(tm, wpx, hpx) { bmp -> if (bmp != null) tiles[key] = bmp.asImageBitmap() }
                        }
                    }
                }
                // waveform
                val mid = d((WV0 + WV1) / 2)
                val half = d((WV1 - WV0) / 2 - 2)
                drawRect(C.Field, Offset(l, d(WV0)), Size(r - l, d(WV1 - WV0)))
                val (pa, pb, pc) = peaksFor
                if (peaks.isNotEmpty() && pc > 0) {
                    // (drawn where those peaks belong, while newer ones for a moved view load)
                    val path = Path()
                    val top = ArrayList<Offset>()
                    for (i in peaks.indices) {
                        val v = peaks[i]
                        if (v < 0) continue
                        val tt = pa + (pb - pa) * (i + 0.5) / pc
                        val hh = max(d(1f), v.toDouble().pow(0.6).toFloat() * half)
                        top.add(Offset(x(tt), hh))
                    }
                    if (top.size >= 2) {
                        path.moveTo(top[0].x, mid - top[0].y)
                        for (p in top) path.lineTo(p.x, mid - p.y)
                        for (p in top.asReversed()) path.lineTo(p.x, mid + p.y)
                        path.close()
                        drawPath(path, C.AccentText)
                    }
                }
                if (s.note.isNotEmpty() && s.ready) {
                    val np = android.graphics.Paint(paint).apply { textAlign = android.graphics.Paint.Align.CENTER }
                    drawContext.canvas.nativeCanvas.drawText(s.note, (l + r) / 2, mid + d(4f), np)
                }
                // the removed parts, shaded
                val xs = x(m.start)
                val xe = x(m.end)
                if (xs > l) drawRect(C.Surface.copy(alpha = 0.78f), Offset(l, d(ST0)), Size(min(xs, r) - l, d(WV1 - ST0)))
                if (xe < r) drawRect(C.Surface.copy(alpha = 0.78f), Offset(max(xe, l), d(ST0)), Size(r - max(xe, l), d(WV1 - ST0)))
            }
            // the handles, with their times (the start's label left of its handle, the end's right of it; pushed
            // apart when the handles are close)
            val lp = android.graphics.Paint(paint).apply {
                color = android.graphics.Color.WHITE; textSize = d(12f); isFakeBoldText = true
                textAlign = android.graphics.Paint.Align.CENTER
            }
            val w = this.size.width
            val ls = fmtTime(m.start, true)
            val le = fmtTime(m.end, true)
            val ws = lp.measureText(ls) + d(12f)
            val we = lp.measureText(le) + d(12f)
            var xs = max(d(2f), x(m.start) - ws)
            var xe = min(w - we - d(2f), x(m.end))
            if (xe < xs + ws + d(4f)) {  // (overlapping: the end's goes right, as far as it fits, then the start's left)
                xe = min(w - we - d(2f), xs + ws + d(4f))
                xs = max(d(2f), min(xs, xe - ws - d(4f)))
            }
            for ((which, t0) in listOf("start" to m.start, "end" to m.end)) {
                val hx = x(t0)
                if (hx < l - d(14f) || hx > r + d(14f)) continue
                handle(which, hx, if (which == "start") ls else le, if (which == "start") xs else xe, lp, dp)
            }
            // playhead
            val ph = x(m.playhead)
            if (ph in l..r) {
                drawLine(C.Text, Offset(ph, d(RU0)), Offset(ph, d(WV1)), d(1.5f))
                val tri = Path().apply {
                    moveTo(ph - d(5f), d(RU0)); lineTo(ph + d(5f), d(RU0)); lineTo(ph, d(RU0 + 7)); close()
                }
                drawPath(tri, C.Text)
            }
        }
        Row(Modifier.padding(start = 10.dp, end = 4.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Zoom", color = C.Muted, fontSize = 13.sp, modifier = Modifier.padding(end = 2.dp))
            Btn("Whole video", { m.setView(0.0, m.dur) }, kind = "ghost", height = 36.dp, enabled = m.ready)
            Btn("Around start", { m.zoomTo("start") }, kind = "ghost", height = 36.dp, enabled = m.ready)
            Btn("Around end", { m.zoomTo("end") }, kind = "ghost", height = 36.dp, enabled = m.ready)
        }
    }
}

private fun DrawScope.handle(which: String, hx: Float, label: String, lx: Float, lp: android.graphics.Paint,
                             dp: Float) {
    fun d(v: Float) = v * dp
    drawLine(C.Accent, Offset(hx, d(ST0 - 2)), Offset(hx, d(WV1 + 2)), d(2f))
    val tx = if (which == "start") hx - d(14f) else hx
    val ty = d((ST0 + WV1) / 2 - 13)
    drawRoundRect(C.Accent, Offset(tx, ty), Size(d(14f), d(26f)), CornerRadius(d(3f)))
    for (dy in listOf(-5f, 0f, 5f)) {
        drawLine(Color.White, Offset(tx + d(4f), ty + d(13 + dy)), Offset(tx + d(10f), ty + d(13 + dy)), d(1.5f))
    }
    val lw = lp.measureText(label) + d(12f)
    drawRoundRect(C.Accent, Offset(lx, d(LB0)), Size(lw, d(19f)), CornerRadius(d(4f)))
    drawContext.canvas.nativeCanvas.drawText(label, lx + lw / 2, d(LB0 + 13.5f), lp)
}

@Composable
private fun CutFields(s: CutState, m: CutModel, act: CutActions) {
    Column(Modifier.padding(horizontal = 16.dp).padding(top = 12.dp, bottom = 12.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for (which in listOf("start", "end")) Column(Modifier.weight(1f)) {
                TimeField(which, s, m, act)
                Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Btn("Mark", { m.markAtPlayhead(which) }, Modifier.weight(1f), height = 44.dp, sides = 8.dp,
                        icon = if (which == "start") Ico.MarkIn else Ico.MarkOut, enabled = m.dur > 0)
                    Btn("Play", {
                        if (which == "start") m.play(m.start, m.end)
                        else m.play(max(m.start, m.end - PREVIEW_SECONDS), m.end)
                    }, Modifier.weight(1f), height = 44.dp, sides = 8.dp, icon = Ico.Play, enabled = m.ready)
                }
            }
        }
        val removed = m.start + (m.dur - m.end)
        Row(Modifier.padding(top = 10.dp)) {
            Text("Result: ", color = C.Text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            SteadyTime(fmtTime(m.end - m.start, true), C.Text, 14.sp, FontWeight.Medium)
            if (removed > 0.0005) {
                Text(" · ", color = C.Muted, fontSize = 14.sp)
                SteadyTime(fmtTime(removed, true), C.Muted, 14.sp)
                Text(" removed", color = C.Muted, fontSize = 14.sp)
            }
        }
        if (m.flash.isNotEmpty()) {
            Text(m.flash, color = m.flashColor, fontSize = 13.sp, lineHeight = 17.sp, modifier = Modifier.padding(top = 4.dp))
        }
        Row(Modifier.padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            if (!s.audioOnly) {
                Row(Modifier.width(150.dp).clip(RoundedCornerShape(10.dp)).background(C.Field).padding(3.dp)) {
                    for ((label, value) in listOf("Exact" to true, "Fast" to false)) {
                        val on = m.exact == value
                        Box(Modifier.weight(1f).height(34.dp).clip(RoundedCornerShape(8.dp))
                                .background(if (on) C.Accent else Color.Transparent).clickable { m.exact = value },
                            contentAlignment = Alignment.Center) {
                            Text(label, color = if (on) Color.White else C.Text, fontSize = 14.sp,
                                 fontWeight = if (on) FontWeight.Medium else null)
                        }
                    }
                }
            }
            Spacer(Modifier.weight(1f))
            Btn("Trim silence", {
                act.findSound { found ->
                    if (found == null) return@findSound m.say("No sound found to trim to", C.Warn)
                    m.start = m.snap(max(0.0, found.first - 0.15))
                    m.end = m.snap(min(m.dur, found.second + 0.25))
                    m.setPlayhead(m.start)
                    val cut = m.start + (m.dur - m.end)
                    m.say(if (cut > 0.05) "Silence trimmed: ${fmtTime(m.start, true)} at the start, " +
                          "${fmtTime(m.dur - m.end, true)} at the end" else "There's no silence at the start or end",
                          C.Success)
                }
            }, height = 40.dp, sides = 12.dp, enabled = m.ready && s.wave > 0 && s.note.isEmpty())
            Btn("Reset", { m.reset() }, kind = "ghost", height = 40.dp)
        }
        Text(when {
            s.audioOnly -> "Audio cuts are always exact."
            m.exact -> "Starts on the exact frame. The video is re-encoded after downloading, which takes a while " +
                       "for long videos."
            else -> "No re-encoding, so it's quick, but the video starts at the keyframe before the start (usually " +
                    "up to a few seconds earlier)."
        }, color = C.Muted, fontSize = 13.sp, lineHeight = 17.sp, modifier = Modifier.padding(top = 8.dp))
    }
}

/** Start / End: shows the handle's time; a typed time is checked with the desktop's rules when it's done. */
@Composable
private fun TimeField(which: String, s: CutState, m: CutModel, act: CutActions) {
    val value = if (which == "start") m.start else m.end
    var text by remember(s.uid, which) { mutableStateOf(fmtTime(value, true)) }
    var focused by remember { mutableStateOf(false) }
    var bad by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    LaunchedEffect(value, focused) { if (!focused) { text = fmtTime(value, true); bad = false } }
    var applied by remember { mutableStateOf("") }  // (Done, then losing focus: checked once)
    fun apply(revert: Boolean) {
        if (text.trim() == fmtTime(value, true) || text == applied) return
        applied = text
        act.typed(which, text, m.start, m.end, m.dur) { j ->
            if (j.has("error")) {
                if (revert) { text = fmtTime(value, true); bad = false } else { bad = true; m.say(j.getString("error"), C.Error) }
                return@typed
            }
            bad = false
            m.start = m.snap(j.getDouble("start"))
            m.end = m.snap(j.getDouble("end"))
            m.setPlayhead(if (which == "start") m.start else m.end)
        }
    }
    Row(Modifier.fillMaxWidth().height(48.dp).clip(RoundedCornerShape(10.dp)).background(C.Field)
            .border(1.dp, if (bad) C.Error else C.Field, RoundedCornerShape(10.dp)).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(if (which == "start") "Start" else "End", color = C.Muted, fontSize = 13.sp)
        BasicTextField(text, { text = it }, singleLine = true, enabled = m.dur > 0,
            textStyle = TextStyle(color = C.Text, fontSize = 17.sp, textAlign = TextAlign.End),
            cursorBrush = SolidColor(C.Accent),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { apply(false); focus.clearFocus() }),
            modifier = Modifier.weight(1f).padding(start = 8.dp).onFocusChanged { f ->
                if (focused && !f.isFocused) apply(true)
                if (f.isFocused) applied = ""
                focused = f.isFocused
            })
    }
}
