package app.ytdown

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File

/** Finished files go into Download/YouTubeDownloader (video, chapters) or Music/YouTubeDownloader (audio) through
 *  MediaStore: no storage permission, and they show up in the gallery and music apps. */
object Saver {
    const val FOLDER = "YouTubeDownloader"

    class Saved(val where: String, val uri: Uri, val size: Long)

    /** name: what it's called there (default: the file's own name). */
    fun publish(context: Context, file: File, mime: String, audio: Boolean, name: String = file.name): Saved {
        val size = file.length()
        val base = if (audio) Environment.DIRECTORY_MUSIC else Environment.DIRECTORY_DOWNLOADS
        if (Build.VERSION.SDK_INT < 29) {  // (Android 8 and 9: the app's own folder, no permission needed)
            val dir = File(context.getExternalFilesDir(null), FOLDER).apply { mkdirs() }
            val out = File(dir, name)
            file.copyTo(out, overwrite = true)
            file.delete()
            return Saved(out.path, Uri.fromFile(out), size)
        }
        val resolver = context.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, "$base/$FOLDER")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val collection = if (audio) MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                         else MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val uri = resolver.insert(collection, values) ?: error("Android refused the file")
        try {
            resolver.openOutputStream(uri)!!.use { out -> file.inputStream().use { it.copyTo(out) } }
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
        } catch (e: Throwable) {
            resolver.delete(uri, null, null)
            throw e
        }
        file.delete()
        // (a file of that name was there already: Android gave this one a name of its own, "Name (1).mp4")
        val given = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        } ?: name
        return Saved("$base/$FOLDER/$given", uri, size)
    }
}
