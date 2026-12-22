package app.ytdown

import android.annotation.SuppressLint
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import org.json.JSONObject

/** phone.signins_state. */
class SigninsData(j: JSONObject) {
    val text: String = j.getString("text")
    val sites = j.getJSONArray("sites").let { a ->
        List(a.length()) { a.getJSONObject(it).let { s -> Triple(s.getString("key"), s.getString("name"), s.getBoolean("signed_in")) } }
    }
    val file = j.getBoolean("file")
}

/** phone.signin_page. */
class SigninPageData(j: JSONObject) {
    val key: String = j.getString("key")
    val name: String = j.getString("name")
    val page: String = j.getString("page")
    val reads = j.getJSONArray("reads").let { a -> List(a.length()) { a.getString(it) } }
}

/** Menu > Sign-ins (design screen "signins"): each site signs in on its own page, inside the app. */
@Composable
fun SigninsScreen(d: SigninsData, note: String, back: () -> Unit, signIn: (String) -> Unit, signOut: (String) -> Unit,
                  chooseFile: () -> Unit, removeFile: () -> Unit) {
    BackHandler(onBack = back)
    Column(Modifier.fillMaxSize().background(C.Bg).verticalScroll(rememberScrollState()).padding(bottom = 24.dp)) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clickable(onClick = back), contentAlignment = Alignment.Center) {
                Icon(Ico.Back, C.Text, 22.dp)
            }
            Text("Sign-ins", color = C.Text, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
        }
        Column(Modifier.padding(horizontal = 16.dp)) {
            Text(d.text, color = C.Muted, fontSize = 14.sp, lineHeight = 19.sp)
            if (note.isNotEmpty()) {  // (the page closed without a sign-in, or a file that couldn't be used)
                Text(note, color = C.Warn, fontSize = 14.sp, lineHeight = 19.sp, modifier = Modifier.padding(top = 10.dp))
            }
            Column(Modifier.padding(top = 12.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(C.Surface)
                       .padding(start = 14.dp, end = 8.dp)) {
                d.sites.forEachIndexed { i, (key, name, on) ->
                    if (i > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(C.Border))
                    Row(Modifier.fillMaxWidth().height(56.dp), verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        SiteBadge(key)
                        Text(name, color = C.Text, fontSize = 15.sp, modifier = Modifier.weight(1f))
                        if (on) Text("Signed in", color = C.Success, fontSize = 13.sp)
                        Btn(if (on) "Sign out" else "Sign in", { if (on) signOut(key) else signIn(key) },
                            Modifier.width(96.dp), height = 36.dp)
                    }
                }
            }
            Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(if (d.file) "A cookies.txt file is used for the sites not signed in to here." else
                         "Or use a cookies.txt file exported from a browser.",
                     color = C.Muted, fontSize = 14.sp, lineHeight = 19.sp, modifier = Modifier.weight(1f))
                Spacer(Modifier.width(10.dp))
                if (d.file) Btn("Remove", removeFile, kind = "red", height = 40.dp, sides = 12.dp)
                else Btn("Choose…", chooseFile, height = 40.dp, sides = 14.dp)
            }
            Text("Many downloads from one account in a short time can get the account limited: a second account is " +
                 "safer for long lists.", color = C.Faint, fontSize = 13.sp, lineHeight = 17.sp,
                 modifier = Modifier.padding(top = 14.dp))
        }
    }
}

/** The site's own sign-in page, inside the app. Closing it (Done, the arrow or Back) hands the page's cookies to
 *  `done` (address -> Android's cookie string), which keeps them when the page is signed in. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun SigninPage(p: SigninPageData, done: (Map<String, String>) -> Unit) {
    var progress by remember { mutableIntStateOf(0) }
    var closed by remember { mutableStateOf(false) }
    fun close() {
        if (closed) return
        closed = true
        val cm = CookieManager.getInstance()
        cm.flush()
        done(p.reads.associateWith { cm.getCookie(it) ?: "" })
    }
    BackHandler { close() }
    Column(Modifier.fillMaxSize().background(C.Bg)) {
        Row(Modifier.fillMaxWidth().height(56.dp).padding(start = 4.dp, end = 12.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clickable { close() }, contentAlignment = Alignment.Center) {
                Icon(Ico.Back, C.Text, 22.dp)
            }
            Column(Modifier.weight(1f).padding(start = 4.dp)) {
                Text("Sign in to ${p.name}", color = C.Text, fontSize = 17.sp, fontWeight = FontWeight.Medium)
                Text("Sign in on the page, then tap Done.", color = C.Muted, fontSize = 13.sp, maxLines = 1,
                     overflow = TextOverflow.Ellipsis)
            }
            Btn("Done", { close() }, kind = "primary", height = 40.dp)
        }
        if (progress in 1..99) {
            LinearProgressIndicator({ progress / 100f }, Modifier.fillMaxWidth().height(2.dp), color = C.Accent,
                                    trackColor = C.Bg)
        } else Spacer(Modifier.height(2.dp))
        AndroidView({ ctx ->
            // (debug builds: the page can be looked at from the PC's Chrome, chrome://inspect)
            if (ctx.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0) {
                WebView.setWebContentsDebuggingEnabled(true)
            }
            WebView(ctx).apply {
                // (fills its space: with the default "as tall as its content" the page's 100vh is 0, and pages
                // built on it, X's sign-in, lay their content out of sight)
                layoutParams = android.view.ViewGroup.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                                                                   android.view.ViewGroup.LayoutParams.MATCH_PARENT)
                settings.javaScriptEnabled = true
                settings.domStorageEnabled = true
                // (the page as the phone's Chrome would get it: some sites refuse a page marked as an app's view)
                settings.userAgentString = settings.userAgentString.replace("; wv)", ")")
                CookieManager.getInstance().setAcceptCookie(true)
                CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                webViewClient = object : WebViewClient() {
                    // (links stay in this page: signing in goes through several of the site's own pages)
                    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = false
                }
                webChromeClient = object : WebChromeClient() {
                    override fun onProgressChanged(view: WebView, newProgress: Int) { progress = newProgress }
                }
                loadUrl(p.page)
            }
        }, Modifier.fillMaxWidth().weight(1f), onRelease = { it.stopLoading(); it.destroy() })
    }
}

/** Sign out: the page's own cookies for the site go too (else its page would open signed in). */
fun clearSiteCookies(reads: List<String>) {
    val cm = CookieManager.getInstance()
    for (url in reads) {
        val host = android.net.Uri.parse(url).host ?: continue
        val base = host.removePrefix("www.").removePrefix("api.").removePrefix("gql.").removePrefix("account.")
        for (part in (cm.getCookie(url) ?: "").split(";")) {
            val name = part.substringBefore("=").trim()
            if (name.isEmpty()) continue
            for (domain in listOf("", "; Domain=.$base", "; Domain=$host")) {
                cm.setCookie(url, "$name=; Max-Age=0; Path=/$domain")
            }
        }
    }
    cm.flush()
}
