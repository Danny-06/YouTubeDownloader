package app.ytdown

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import kotlin.concurrent.thread

/** Downloads the queued videos one by one while the app is closed or the screen is off (Android stops an app's
 *  network in the background unless it runs a foreground service). Its notification shows the progress and has
 *  Cancel. Android 15 gives such a service 6 hours a day: then it stops, and the rest wait for the next start. */
class DownloadService : Service() {
    companion object {
        private const val CHANNEL = "downloads"
        private const val ID = 1
        private const val ACTION_CANCEL = "app.ytdown.CANCEL"
        @Volatile var running = false
            private set

        fun start(context: Context) {
            ContextCompat.startForegroundService(context, Intent(context, DownloadService::class.java))
        }
    }

    @Volatile private var stopping = false
    private val lock = Any()
    private var lastStart = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_CANCEL) {
            Core.phone(this)?.callAttr("cancel")
            return START_NOT_STICKY
        }
        synchronized(lock) {
            lastStart = startId
            startForegroundNow(notification("Starting…", "", -1))
            if (!running) {
                running = true
                stopping = false
                thread(name = "downloads") { work() }
                thread(name = "notice") { notices() }
            }
        }
        return START_NOT_STICKY
    }

    private fun startForegroundNow(n: Notification) {
        if (Build.VERSION.SDK_INT >= 29) startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(ID, n)
    }

    private fun work() {
        var handedOver = false  // (this run said it's over: a start after that began a new run of its own)
        try {
            val phone = Core.phone(this) ?: return
            val outdir = File(cacheDir, "downloads").apply { mkdirs() }
            while (!stopping) {
                val uid = phone.callAttr("next_job").toString()
                if (uid.isEmpty()) {
                    synchronized(lock) { running = false; stopping = true; handedOver = true }
                    break
                }
                val result = JSONObject(phone.callAttr("run", uid, outdir.path).toString())
                if (result.optString("status") != "done") continue
                try {
                    val saved = Saver.publish(this, File(result.getString("path")), result.getString("mime"),
                                              result.optBoolean("audio"))
                    // subtitle and chapters files: always in Download/YouTubeDownloader (Android keeps the Music
                    // folder for sound files)
                    // (named after the video as Android saved it: "Name (1).mp4" gets "Name (1).en.srt", and a CUE
                    // sheet's FILE line points at that name)
                    val video = File(result.getString("path"))
                    val savedName = saved.where.substringAfterLast('/')
                    val oldStem = video.nameWithoutExtension
                    val newStem = savedName.substringBeforeLast('.')
                    val extras = result.optJSONArray("extras") ?: org.json.JSONArray()
                    for (k in 0 until extras.length()) {
                        val f = File(extras.getJSONArray(k).getString(0))
                        val name = if (f.name.startsWith("$oldStem.")) newStem + f.name.substring(oldStem.length) else f.name
                        if (newStem != oldStem && f.extension.lowercase() == "cue") {
                            f.writeText(f.readText().replace("\"${video.name}\"", "\"$savedName\""))
                        }
                        // (the type Android itself gives the ending, or it renames name.cue to name.cue.txt)
                        val mime = android.webkit.MimeTypeMap.getSingleton()
                            .getMimeTypeFromExtension(f.extension.lowercase()) ?: "application/octet-stream"
                        Saver.publish(this, f, mime, audio = false, name = name)
                    }
                    phone.callAttr("saved", uid, saved.where, saved.size, saved.uri.toString(), extras.length())
                } catch (e: Throwable) {
                    Log.e("ytdown", "save failed", e)
                    phone.callAttr("save_failed", uid, e.message ?: e.toString())
                }
            }
        } catch (e: Throwable) {
            Log.e("ytdown", "download service failed", e)
        } finally {
            synchronized(lock) {
                if (!handedOver) {  // (an error, Python not starting, or Android's time limit)
                    running = false
                    stopping = true
                }
                if (!running) {  // (else a Download tapped meanwhile started a new run: it keeps the service)
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelfResult(lastStart)
                }
            }
        }
    }

    /** The notification follows the running video (once a second). */
    private fun notices() {
        val nm = getSystemService(NotificationManager::class.java)
        while (!stopping) {
            try {
                val n = JSONArray(Core.phone(this)?.callAttr("notice")?.toString() ?: "[]")
                if (n.length() == 3 && n.getString(0).isNotEmpty() && !stopping) {
                    nm.notify(ID, notification(n.getString(0), n.getString(1), n.getInt(2)))
                }
            } catch (e: Throwable) {
                Log.w("ytdown", "notice", e)
            }
            Thread.sleep(1000)
        }
    }

    override fun onTimeout(startId: Int, fgsType: Int) {  // (Android 15: the day's 6 hours are used up)
        Core.phone(this)?.callAttr("cancel")
        Core.phone(this)?.callAttr("log", "warn", "Downloads paused",
            "Android allows 6 hours of background downloading a day; open the app to go on")
        stopping = true
        stopSelf()
    }

    private fun notification(title: String, text: String, percent: Int): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26 && nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Downloads", NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val cancel = PendingIntent.getService(this, 1, Intent(this, DownloadService::class.java)
            .setAction(ACTION_CANCEL), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(title.ifEmpty { "Downloading" })
            .setContentText(text)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setContentIntent(open)
            .setProgress(100, percent.coerceAtLeast(0), percent < 0)
            .addAction(0, "Cancel", cancel)
            .build()
    }
}
