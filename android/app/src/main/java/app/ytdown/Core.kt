package app.ytdown

import android.content.Context
import android.util.Log
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File

/** The Python side, started once per app process for both the screen and the download service: ffmpeg, QuickJS
 *  and yt-dlp put in place (ytd_android.setup), then the queue loaded (phone.start). */
object Core {
    @Volatile private var phoneModule: PyObject? = null
    @Volatile var startError: String? = null
        private set
    var setupReport: String = ""
        private set

    /** The phone module, starting Python first if needed (slow the first time: call it off the UI thread). */
    fun phone(context: Context): PyObject? {
        phoneModule?.let { return it }
        synchronized(this) {
            phoneModule?.let { return it }
            return try {
                val app = context.applicationContext
                copyAssets(app)
                val setup = Python.getInstance().getModule("ytd_android")
                setupReport = setup.callAttr("setup", app.filesDir.path, app.applicationInfo.nativeLibraryDir,
                    app.cacheDir.path, File(app.filesDir, "ffmpeg-extra.zip").path).toString()
                val m = Python.getInstance().getModule("phone")
                m.callAttr("start", File(app.filesDir, "data").path)
                phoneModule = m
                m
            } catch (e: Throwable) {
                startError = e.toString()
                Log.e("ytdown", "start failed", e)
                null
            }
        }
    }

    /** The yt-dlp zip (later replaced by Update yt-dlp) and ffmpeg-extra.zip from the app's assets, copied to the
     *  app's files once per app version. */
    private fun copyAssets(context: Context) {
        val version = context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime.toString()
        for (name in listOf("yt-dlp.zip", "ffmpeg-extra.zip")) {
            val dest = File(context.filesDir, name)
            val stamp = File(context.filesDir, "$name.from")
            if (dest.isFile && stamp.isFile && stamp.readText() == version) continue
            context.assets.open(name).use { input -> dest.outputStream().use { input.copyTo(it) } }
            stamp.writeText(version)
        }
    }
}
