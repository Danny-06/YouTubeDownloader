package app.ytdown

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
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
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.json.JSONObject

/** One row of a playlist: [index, title, "10:29 · channel", unavailable ("" = fine), link, thumbnail]. */
class PickRow(val index: Int, val title: String, val line: String, val unavailable: String, val url: String,
              val thumb: String)

/** A read playlist (phone.playlist). */
class PickerData(j: JSONObject) {
    val id: String = j.getString("id")
    val title: String = j.getString("title")
    val meta: String = j.getString("meta")
    val bad: String = j.getString("bad")
    val available = j.getInt("available")
    val rows = j.getJSONArray("rows").let { a ->
        List(a.length()) {
            a.getJSONArray(it).let { r -> PickRow(r.getInt(0), r.getString(1), r.getString(2), r.getString(3),
                                                  r.getString(4), r.getString(5)) }
        }
    }
}

/** Choose videos: the desktop's playlist window at phone size (docs/android_design, "picker"). All available videos
 *  start ticked; Select all / none act on what the filter shows; Add adds the ticked ones in the list's order. */
@Composable
fun PickerScreen(d: PickerData, add: (List<Int>) -> Unit, cancel: () -> Unit, copy: (List<String>) -> Unit) {
    BackHandler(onBack = cancel)
    val chosen = remember(d.id) { mutableStateListOf<Int>().apply { addAll(d.rows.filter { it.unavailable.isEmpty() }.map { it.index }) } }
    var query by remember(d.id) { mutableStateOf("") }
    var show by remember(d.id) { mutableStateOf("all") }
    var flash by remember(d.id) { mutableStateOf("") }
    val bad = d.rows.filter { it.unavailable.isNotEmpty() }
    val q = query.trim().lowercase()
    val view = d.rows.filter { r ->
        !(show == "available" && r.unavailable.isNotEmpty() || show == "unavailable" && r.unavailable.isEmpty()) &&
            (q.isEmpty() || q in r.title.lowercase() || q in r.unavailable.lowercase())
    }
    val list = rememberLazyListState()
    LaunchedEffect(q, show) { list.scrollToItem(0) }
    LaunchedEffect(flash) { if (flash.isNotEmpty()) { delay(1800); flash = "" } }
    fun copyLinks(rows: List<PickRow>) {
        val urls = rows.map { it.url }.filter { it.isNotEmpty() }
        if (urls.isEmpty()) return
        copy(urls)
        flash = if (urls.size > 1) "Copied ${urls.size} links" else "Link copied"
    }

    Column(Modifier.fillMaxSize().background(C.Bg)) {
        Row(Modifier.fillMaxWidth().height(64.dp).padding(start = 4.dp, end = 16.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clip(RoundedCornerShape(24.dp)).clickable(onClick = cancel),
                contentAlignment = Alignment.Center) { Icon(Ico.Close, C.Text, 18.dp) }
            Column(Modifier.padding(start = 4.dp)) {
                Text("Choose videos", color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium)
                Text(d.title, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Column(Modifier.padding(horizontal = 16.dp)) {
            Text(d.meta, color = C.Muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (bad.isNotEmpty()) {
                Row(Modifier.fillMaxWidth().height(36.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(d.bad, color = C.Warn, fontSize = 13.sp, maxLines = 2, lineHeight = 16.sp,
                         modifier = Modifier.weight(1f))
                    val links = bad.count { it.url.isNotEmpty() }  // (an unreadable row has none)
                    if (links > 0) {
                        Text(if (links == 1) "Copy its link" else "Copy $links links", color = C.AccentText,
                             fontSize = 13.sp, modifier = Modifier.clip(RoundedCornerShape(6.dp))
                                 .clickable { copyLinks(bad) }.padding(horizontal = 6.dp, vertical = 8.dp))
                    }
                }
            }
            // the filter
            Row(Modifier.padding(top = 8.dp).fillMaxWidth().height(48.dp).clip(RoundedCornerShape(10.dp))
                    .background(C.Field).padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Ico.Search, C.Muted, 16.dp)
                Box(Modifier.padding(start = 10.dp).weight(1f)) {
                    if (query.isEmpty()) Text("Filter by title…", color = C.Muted, fontSize = 15.sp)
                    BasicTextField(query, { query = it }, singleLine = true, cursorBrush = SolidColor(C.Accent),
                        textStyle = TextStyle(color = C.Text, fontSize = 15.sp), modifier = Modifier.fillMaxWidth())
                }
                if (query.isNotEmpty()) {
                    Box(Modifier.size(36.dp).clickable { query = "" }, contentAlignment = Alignment.Center) {
                        Icon(Ico.Close, C.Muted, 12.dp)
                    }
                }
            }
            if (bad.isNotEmpty()) {
                Row(Modifier.padding(top = 8.dp).fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(C.Field)
                        .padding(3.dp)) {
                    for ((key, label) in listOf("all" to "All ${d.rows.size}", "available" to "Available ${d.available}",
                                                "unavailable" to "Can't download ${bad.size}")) {
                        val on = key == show
                        Box(Modifier.weight(1f).height(34.dp).clip(RoundedCornerShape(8.dp))
                                .background(if (on) C.Accent else Color.Transparent).clickable { show = key },
                            contentAlignment = Alignment.Center) {
                            Text(label, color = if (on) Color.White else C.Text, fontSize = 13.sp, maxLines = 1,
                                 fontWeight = if (on) FontWeight.Medium else null)
                        }
                    }
                }
            }
            Row(Modifier.padding(top = 8.dp, bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                fun pickable() = view.filter { it.unavailable.isEmpty() }.map { it.index }
                Btn("Select all", { pickable().forEach { if (it !in chosen) chosen.add(it) } }, height = 36.dp)
                Btn("Select none", { chosen.removeAll(pickable().toSet()) }, height = 36.dp)
            }
        }
        Box(Modifier.weight(1f).fillMaxWidth().background(C.Surface)) {
            if (view.isEmpty()) {
                Text(when {
                    q.isNotEmpty() -> "No titles contain “$q”"
                    show == "unavailable" -> "Every video in this playlist can be downloaded"
                    else -> "Nothing to show"
                }, color = C.Muted, fontSize = 15.sp, modifier = Modifier.align(Alignment.TopCenter).padding(top = 40.dp))
            }
            LazyColumn(state = list) {
                items(view, key = { it.index }) { r ->
                    PickRowView(r, r.index in chosen, { if (r.index in chosen) chosen.remove(r.index) else chosen.add(r.index) },
                                { copyLinks(listOf(r)) })
                }
            }
        }
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(top = 10.dp, bottom = 12.dp)) {
            val n = chosen.size
            Text(if (flash.isNotEmpty()) "✓  $flash" else "$n of ${d.available} available videos selected",
                 color = if (flash.isNotEmpty()) C.Success else C.Muted, fontSize = 13.sp)
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Btn("Cancel", cancel, kind = "ghost")
                Spacer(Modifier.width(8.dp))
                Btn(if (n > 0) "Add $n video${if (n == 1) "" else "s"}" else "Add",
                    { add(d.rows.map { it.index }.filter { it in chosen }) }, Modifier.weight(1f), kind = "primary",
                    enabled = n > 0)
            }
        }
    }
}

@Composable
private fun PickRowView(r: PickRow, on: Boolean, toggle: () -> Unit, copyLink: () -> Unit) {
    val bad = r.unavailable.isNotEmpty()
    Column {
        Row(Modifier.fillMaxWidth().height(68.dp).clickable(enabled = !bad, onClick = toggle)
                .padding(start = 14.dp, end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            if (bad) Box(Modifier.size(22.dp).clip(RoundedCornerShape(5.dp)).background(C.Field))
            else CheckBox(on)
            // the thumbnail with the video's place in the list
            Box(Modifier.padding(start = 14.dp).width(80.dp).height(45.dp).clip(RoundedCornerShape(6.dp))
                    .background(C.Field)) {
                Thumbs.ready[r.thumb]  // (redraws when the picture arrives)
                val bmp = Thumbs.get(r.thumb)
                if (bmp != null) Image(bmp.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                Text("${r.index}", color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.Medium,
                     modifier = Modifier.padding(4.dp).clip(RoundedCornerShape(4.dp))
                         .background(Color.Black.copy(alpha = 0.7f)).padding(horizontal = 4.dp))
            }
            Column(Modifier.padding(start = 12.dp).weight(1f)) {
                Text(r.title, color = if (bad) C.Faint else C.Text, fontSize = 14.sp, maxLines = if (bad) 1 else 2,
                     overflow = TextOverflow.Ellipsis, lineHeight = 18.sp)
                if (bad) {
                    val (fg, bg) = if (r.unavailable in setOf("Private", "Members only")) C.Warn to C.WarnBg
                                   else C.Error to C.ErrorBg
                    Text(r.unavailable, color = fg, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1,
                         modifier = Modifier.padding(top = 3.dp).clip(RoundedCornerShape(50)).background(bg)
                             .padding(horizontal = 9.dp, vertical = 2.dp))
                } else if (r.line.isNotEmpty()) {
                    Text(r.line, color = C.Muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            if (bad && r.url.isNotEmpty()) {
                Box(Modifier.size(44.dp).clip(RoundedCornerShape(22.dp)).clickable(onClick = copyLink),
                    contentAlignment = Alignment.Center) { Icon(Ico.Link, C.Muted, 18.dp) }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(C.Border))
    }
}

/** "This video is part of a playlist" (the desktop's three-button question). */
@Composable
fun PlaylistQuestion(answer: (String) -> Unit) {
    androidx.compose.ui.window.Dialog(onDismissRequest = { answer("") }) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.Surface).padding(20.dp)) {
            Text("This video is part of a playlist", color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium)
            Text("Download just this video, or open the playlist and choose which videos you want?", color = C.Muted,
                 fontSize = 14.sp, lineHeight = 20.sp, modifier = Modifier.padding(top = 10.dp))
            Btn("Just this video", { answer("video") }, Modifier.fillMaxWidth().padding(top = 18.dp), kind = "primary")
            Btn("Choose from playlist", { answer("playlist") }, Modifier.fillMaxWidth().padding(top = 8.dp))
            Btn("Cancel", { answer("") }, Modifier.fillMaxWidth().padding(top = 4.dp), kind = "ghost")
        }
    }
}
