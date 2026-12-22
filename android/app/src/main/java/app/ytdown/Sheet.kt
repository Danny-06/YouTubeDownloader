package app.ytdown

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONArray
import org.json.JSONObject

/** [value, label] pairs from the Python side. */
fun pairs(a: JSONArray): List<Pair<String, String>> =
    List(a.length()) { a.getJSONArray(it).let { p -> p.getString(0) to p.getString(1) } }

class Control(j: JSONObject) {
    val key: String = j.getString("key")
    val label: String = j.getString("label")
    val values = pairs(j.getJSONArray("values"))
    val current: String = j.getString("current")
    val enabled = j.getBoolean("enabled")
}

class Toggle(j: JSONObject) {
    val label: String = j.getString("label")
    val on = j.getBoolean("on")
    val enabled = j.getBoolean("enabled")
}

/** One card's sheet (phone.sheet). */
class SheetData(j: JSONObject) {
    val uid: String = j.getString("uid")
    val url: String = j.getString("url")
    val site: String = j.getString("site")
    val title: String = j.getString("title")
    val meta: String = j.getString("meta")
    val thumb: String = j.getString("thumb")
    val status: String = j.getString("status")
    val mode: String = j.getString("mode")
    val filename: String = j.getString("filename")
    val ext: String = j.getString("ext")
    val editable = j.getBoolean("editable")
    val controls = j.getJSONArray("controls").let { a -> List(a.length()) { Control(a.getJSONObject(it)) } }
    val subtitles = j.optJSONObject("subtitles")?.let { Toggle(it) }
    val chapters = j.optJSONObject("chapters")?.let { Toggle(it) }
    val cut = j.optJSONObject("cut")?.let { Toggle(it) }
    val error: String = j.getString("error")
}

class SubsData(j: JSONObject) {
    val prefs = j.getBoolean("prefs")
    val audio = j.getBoolean("audio")
    val embed = j.getBoolean("embed")
    val file = j.getBoolean("file")
    val format: String = j.getString("format")
    val formats = pairs(j.getJSONArray("formats"))
    val rows = j.getJSONArray("rows").let { a ->
        List(a.length()) { a.getJSONArray(it).let { r -> Triple(r.getString(0), r.getString(1), r.getBoolean(2)) } }
    }
}

class ChapData(j: JSONObject) {
    val canEmbed = j.getBoolean("can_embed")
    val whyNot: String = j.getString("why_not")
    val inside = j.getBoolean("inside")
    val file: String = j.getString("file")
    val formats = pairs(j.getJSONArray("formats"))
}

/** What the sheet asks the app to do. */
interface SheetActions {
    fun close()
    fun choose(key: String, value: String)
    fun rename(name: String)
    fun openSubtitles()
    fun subtitlesDone(embed: Boolean, file: Boolean, format: String, codes: List<String>)
    fun openChapters()
    fun chaptersDone(inside: Boolean, file: String)
    fun openCut()
    fun back()
    fun download()
    fun copyLink()
    fun remove()
}

/** The video sheet: everything the desktop card holds, at finger size (docs/android_design, "videoSheet").
 *  page: "main", "subtitles" or "chapters" (those two take the sheet's place until Done or Cancel). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VideoSheet(d: SheetData, page: String, subs: SubsData?, chap: ChapData?, copied: Boolean, act: SheetActions) {
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = act::close, sheetState = state, containerColor = C.Surface,
                     shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
                     dragHandle = {
                         Box(Modifier.padding(top = 8.dp, bottom = 6.dp).width(36.dp).height(4.dp)
                                 .clip(RoundedCornerShape(2.dp)).background(C.BorderStrong))
                     }) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 16.dp)
                   .navigationBarsPadding()) {
            when {
                page == "subtitles" && subs != null -> SubtitlesPage(d, subs, act)
                page == "chapters" && chap != null -> ChaptersPage(d, chap, act)
                else -> MainPage(d, copied, act)
            }
        }
    }
}

@Composable
private fun MainPage(d: SheetData, copied: Boolean, act: SheetActions) {
    Row {
        ThumbBox(d.thumb, d.site, d.mode, 96.dp)
        Column(Modifier.padding(start = 12.dp).weight(1f)) {
            Text(d.title, color = C.Text, fontSize = 15.sp, fontWeight = FontWeight.Medium, maxLines = 2,
                 overflow = TextOverflow.Ellipsis, lineHeight = 20.sp)
            Text(d.meta, color = C.Muted, fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.padding(top = 3.dp))
        }
    }
    if (!d.editable) {
        val why = when (d.status) {
            "downloading", "processing", "queued" -> "Its choices can't change while it downloads."
            "done" -> "It's downloaded."
            "fetching" -> "Reading the video…"
            else -> d.error.ifEmpty { "This video can't be downloaded." }
        }
        Text(why, color = if (d.status in setOf("unavailable", "blocked")) C.Warn else C.Muted, fontSize = 13.sp,
             modifier = Modifier.padding(top = 10.dp))
    }
    // the file name: typed here, checked and fixed when it's saved (the desktop's rules)
    Label("File name", Modifier.padding(top = 12.dp))
    NameField(d, act)
    val mode = d.controls.firstOrNull { it.key == "mode" }
    if (mode != null) {
        Spacer(Modifier.height(12.dp))
        ModeSwitch(mode.values.map { it.first }, mode.current, enabled = mode.enabled, bg = C.Field) {
            act.choose("mode", it)
        }
    }
    val rest = d.controls.filter { it.key != "mode" }
    for (row in rest.chunked(2)) {
        Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for (c in row) Column(Modifier.weight(if (c.key == "quality" || c.key == "aquality") 0.42f else 0.58f)) {
                Label(c.label)
                val shown = c.values.firstOrNull { it.first == c.current }?.second ?: c.current
                Dropdown(shown, c.values.map { it.second }, enabled = c.enabled) { k -> act.choose(c.key, c.values[k].first) }
            }
            if (row.size == 1) Spacer(Modifier.weight(0.58f))
        }
    }
    val rows = listOfNotNull(d.subtitles?.let { Triple(Ico.Subtitles, "Subtitles", it) to act::openSubtitles },
                             d.chapters?.let { Triple(Ico.List, "Chapters", it) to act::openChapters },
                             d.cut?.let { Triple(Ico.Scissors, "Cut", it) to act::openCut })
    if (rows.isNotEmpty()) {
        Column(Modifier.padding(top = 12.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.Field)) {
            rows.forEachIndexed { i, (r, open) ->
                if (i > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(C.Border))
                SheetRow(r.first, r.second, r.third, open)
            }
        }
    }
    Row(Modifier.padding(top = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Btn("Remove", act::remove, kind = "red", icon = Ico.Trash, sides = 12.dp,
            enabled = d.status !in setOf("downloading", "processing"))
        Btn(if (copied) "Copied" else "Copy link", act::copyLink, icon = if (copied) Ico.Check else Ico.Link,
            sides = 12.dp)
        val (label, can) = when (d.status) {
            "ready" -> "Download" to d.editable
            "failed", "cancelled" -> "Retry" to d.editable
            "blocked", "unavailable" -> "Retry" to true
            "queued" -> "Queued" to false
            "downloading", "processing" -> "Downloading…" to false
            "done" -> "Done" to false
            else -> "Download" to false
        }
        Btn(label, act::download, Modifier.weight(1f), kind = "primary", enabled = can, sides = 12.dp)
    }
}

@Composable
private fun NameField(d: SheetData, act: SheetActions) {
    var name by remember(d.uid) { mutableStateOf(d.filename) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f).height(48.dp).clip(RoundedCornerShape(10.dp)).background(C.Field)
                .padding(horizontal = 12.dp), contentAlignment = Alignment.CenterStart) {
            BasicTextField(name, { name = it; act.rename(it) }, singleLine = true, enabled = d.editable,
                cursorBrush = SolidColor(C.Accent), modifier = Modifier.fillMaxWidth(),
                textStyle = TextStyle(color = if (d.editable) C.Text else C.Muted, fontSize = 15.sp))
        }
        Text(".${d.ext}", color = C.Muted, fontSize = 15.sp, modifier = Modifier.padding(start = 8.dp))
    }
}

@Composable
private fun SheetRow(icon: Ico, title: String, t: Toggle, open: () -> Unit) {
    Row(Modifier.fillMaxWidth().height(48.dp).clickable(enabled = t.enabled, onClick = open).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, if (t.enabled) C.Text else C.Faint, 18.dp)
        Text(title, color = if (t.enabled) C.Text else C.Faint, fontSize = 15.sp,
             modifier = Modifier.padding(start = 12.dp).weight(1f))
        Text(t.label, color = if (t.on) C.AccentText else C.Muted, fontSize = 14.sp)
        if (t.enabled) Icon(Ico.ChevRight, C.Muted, 14.dp, Modifier.padding(start = 6.dp))
    }
}

@Composable
private fun PageHead(title: String, video: String) {
    Text(title, color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium)
    Text(video, color = C.Muted, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
         modifier = Modifier.padding(top = 2.dp, bottom = 6.dp))
}

@Composable
private fun CheckRow(text: String, on: Boolean, enabled: Boolean = true, toggle: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 44.dp).clickable(enabled = enabled, onClick = toggle)
            .padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        CheckBox(on && enabled)
        Text(text, color = if (enabled) C.Text else C.Faint, fontSize = 15.sp, modifier = Modifier.padding(start = 12.dp))
    }
}

/** The desktop's Subtitles window for a card, as a page of the sheet. */
@Composable
private fun SubtitlesPage(d: SheetData, s: SubsData, act: SheetActions) {
    var embed by remember(d.uid) { mutableStateOf(s.embed) }
    var file by remember(d.uid) { mutableStateOf(s.file) }
    var format by remember(d.uid) { mutableStateOf(s.format) }
    val ticked = remember(d.uid) { mutableStateListOf<String>().apply { addAll(s.rows.filter { it.third }.map { it.first }) } }
    PageHead("Subtitles", d.title)
    CheckRow(if (s.audio) "In the file (audio files can't hold subtitles)" else
             "In the video file, as tracks the player can switch on", embed, enabled = !s.audio) { embed = !embed }
    CheckRow("As files next to it (name.es.srt…)", file) { file = !file }
    Label("Format", Modifier.padding(top = 6.dp))
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(C.Field).padding(3.dp)) {
        for ((v, label) in s.formats) {
            val on = v == format
            Box(Modifier.weight(1f).height(40.dp).clip(RoundedCornerShape(8.dp))
                    .background(if (on) C.Accent else Color.Transparent).clickable { format = v },
                contentAlignment = Alignment.Center) {
                Text(label, color = if (on) Color.White else C.Text, fontSize = 13.sp, maxLines = 1)
            }
        }
    }
    Text("Files are saved in this format; MKV holds it too, MP4 and WebM their own.", color = C.Muted,
         fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.padding(top = 6.dp))
    Label(if (s.prefs) "Preferred languages" else "Languages (${s.rows.size})", Modifier.padding(top = 12.dp))
    if (s.rows.isEmpty()) Text("None to choose", color = C.Muted, fontSize = 14.sp)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).border(1.dp, C.Border, RoundedCornerShape(10.dp))
               .padding(horizontal = 12.dp)) {
        for ((code, name, _) in s.rows) {
            CheckRow(name, code in ticked) { if (code in ticked) ticked.remove(code) else ticked.add(code) }
        }
    }
    val note = if (s.prefs) "Its languages are read when it's downloaded: the ticked ones are taken if it has them. "
               else ""
    Text(note + "Only subtitles the creator uploaded: YouTube's automatic ones are never downloaded. With a cut, " +
         "they're cut too.", color = C.Muted, fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.padding(top = 8.dp))
    if (s.audio && !file && ticked.isNotEmpty()) {
        Text("Audio files can't hold subtitles, so nothing is saved this way. Tick \"As files next to it\" to get " +
             "them as files.", color = C.Warn, fontSize = 12.sp, lineHeight = 16.sp, modifier = Modifier.padding(top = 6.dp))
    }
    Row(Modifier.padding(top = 16.dp), verticalAlignment = Alignment.CenterVertically) {
        Btn("None", { ticked.clear() }, kind = "ghost")
        Spacer(Modifier.weight(1f))
        Btn("Cancel", act::back, kind = "ghost")
        Spacer(Modifier.width(8.dp))
        Btn("Done", { act.subtitlesDone(embed, file, format, ticked.toList()) }, kind = "primary")
    }
}

/** The desktop's Chapters menu for a card: two choices, so it stays open until Done (the design's rule). */
@Composable
private fun ChaptersPage(d: SheetData, c: ChapData, act: SheetActions) {
    var inside by remember(d.uid) { mutableStateOf(c.inside) }
    var file by remember(d.uid) { mutableStateOf(c.file) }
    PageHead("Chapters", d.title)
    CheckRow(if (c.canEmbed) "Chapters in the file" else "Chapters in the file (${c.whyNot})", inside,
             enabled = c.canEmbed) { inside = true }
    CheckRow("No chapters in the file", !inside, enabled = c.canEmbed) { inside = false }
    Box(Modifier.padding(vertical = 6.dp).fillMaxWidth().height(1.dp).background(C.Border))
    CheckRow("Don't save a chapters file", file.isEmpty()) { file = "" }
    for ((v, label) in c.formats) CheckRow("Also save $label", file == v) { file = v }
    Row(Modifier.padding(top = 16.dp), verticalAlignment = Alignment.CenterVertically) {
        Spacer(Modifier.weight(1f))
        Btn("Cancel", act::back, kind = "ghost")
        Spacer(Modifier.width(8.dp))
        Btn("Done", { act.chaptersDone(inside, file) }, kind = "primary")
    }
}

/** A card's long-press menu (phone.press_menu): the desktop's right-click menu, plus Remove. */
class PressData(j: JSONObject) {
    val uid: String = j.getString("uid")
    val title: String = j.getString("title")
    val meta: String = j.getString("meta")
    val url: String = j.getString("url")
    val channel: String = j.getString("channel")
    val thumb: String = j.getString("thumb")
    val site: String = j.getString("site")
    val mode: String = j.getString("mode")
    val rows = pairs(j.getJSONArray("rows"))
}

/** The long-press sheet (docs/android_design, "press"): the menu's groups as the desktop's, split by lines. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PressSheet(d: PressData, close: () -> Unit, pick: (String) -> Unit) {
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val group = mapOf("download" to 0, "copy_link" to 1, "copy_title" to 1, "copy_channel" to 1, "thumb" to 2,
                      "site_thumb" to 2, "browser" to 3, "remove" to 4)
    ModalBottomSheet(onDismissRequest = close, sheetState = state, containerColor = C.Surface,
                     shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
                     dragHandle = {
                         Box(Modifier.padding(top = 8.dp, bottom = 6.dp).width(36.dp).height(4.dp)
                                 .clip(RoundedCornerShape(2.dp)).background(C.BorderStrong))
                     }) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 12.dp).navigationBarsPadding()) {
            Row(Modifier.padding(horizontal = 16.dp).padding(bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                ThumbBox(d.thumb, d.site, d.mode, 80.dp)
                Column(Modifier.padding(start = 12.dp).weight(1f)) {
                    Text(d.title, color = C.Text, fontSize = 15.sp, fontWeight = FontWeight.Medium, maxLines = 2,
                         overflow = TextOverflow.Ellipsis, lineHeight = 20.sp)
                    if (d.meta.isNotEmpty()) Text(d.meta, color = C.Muted, fontSize = 12.sp, maxLines = 1,
                                                  overflow = TextOverflow.Ellipsis)
                }
            }
            var last = -1
            for ((key, label) in d.rows) {
                val g = group[key] ?: 9
                if (last >= 0 && g != last) {
                    Box(Modifier.padding(vertical = 4.dp).fillMaxWidth().height(1.dp).background(C.Border))
                }
                last = g
                Box(Modifier.fillMaxWidth().height(48.dp).clickable { close(); pick(key) }.padding(horizontal = 20.dp),
                    contentAlignment = Alignment.CenterStart) {
                    Text(label, color = if (key == "remove") C.Error else C.Text, fontSize = 15.sp)
                }
            }
        }
    }
}
