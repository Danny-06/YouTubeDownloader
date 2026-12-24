import java.net.URI
import java.security.MessageDigest
import java.util.Properties
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

// youtubedl-android's Python package: only read at build time, for four libraries ffmpeg's own zip lacks
val ffmpegExtra: Configuration by configurations.creating
val ffmpegExtraLibs = listOf("libandroid-posix-semaphore.so", "libandroid-support.so", "libcrypto.so.3", "libexpat.so.1")

val repo = rootDir.parentFile  // the Windows app's folder: ytdown\ and dist\yt-dlp are shared with it
val generated = layout.buildDirectory.dir("generated/ytd").get().asFile

android {
    namespace = "app.ytdown"
    compileSdk = 35
    ndkVersion = "27.0.12077973"  // (only its libc++_shared.so, which ffmpeg's libraries need)
    defaultConfig {
        applicationId = "app.ytdown"
        minSdk = 26
        targetSdk = 35
        // the Android app's own version (the desktop's is ytdown/version.py); releases are tagged android-v<this>,
        // and the app's update check compares it. versionCode goes up by one with each release
        versionCode = 11
        versionName = "1.0.10"
        ndk { abiFilters += listOf("arm64-v8a") }  // 64-bit ARM phones only (the plan)
    }
    // The release key lives outside the repo (..\YouTubeDownloader-signing, see its README.txt): every release must
    // be signed with it, or phones refuse it as an update. Without the folder, release builds stay unsigned.
    val keyProps = File(repo.parentFile, "YouTubeDownloader-signing/keystore.properties")
    signingConfigs {
        if (keyProps.isFile) create("release") {
            val p = Properties().apply { keyProps.inputStream().use { load(it) } }
            storeFile = File(keyProps.parentFile, p.getProperty("storeFile"))
            storePassword = p.getProperty("storePassword")
            keyAlias = p.getProperty("keyAlias")
            keyPassword = p.getProperty("keyPassword")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false  // (Chaquopy and the Python side call Kotlin by name: no shrinking)
            if (keyProps.isFile) signingConfig = signingConfigs.getByName("release")
        }
        // Test builds are their own app, "YouTube Downloader (test)" (src/debug/res), installed beside the release
        // without touching it or its data: a different key can't replace the release, and its data stays private
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-test"
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
    // ffmpeg, ffprobe and QuickJS are programs shipped as "native libraries": Android unpacks them to the one
    // folder apps may run programs from (Android 10+ won't run them from the app's own data folder)
    packaging { jniLibs { useLegacyPackaging = true } }
    sourceSets["main"].assets.srcDir(File(generated, "assets"))
    sourceSets["main"].jniLibs.srcDir(File(generated, "jniLibs"))
}

chaquopy {
    defaultConfig {
        version = "3.13"
        buildPython("C:/Python313/python.exe")
        pip {
            // what the core and yt-dlp use (yt-dlp itself is the separate zip, as on Windows)
            install("mutagen")
            install("pillow")
            install("certifi")
            install("websockets")
            install("brotli")
            install("pycryptodomex")
            install("yt-dlp-ejs")
            // browser impersonation, as on Windows (sites whose bot check refuses Python's own connections:
            // SpankBang, Dailymotion); 0.17.1 is the first with an Android package
            // (it asks for cffi 2.1.1, which has no Android package yet; Chaquopy's own 1.17.1 is given instead, so
            // pip mustn't look for what the packages ask for themselves: everything they need is listed here)
            options("--no-deps")
            install("curl_cffi==0.17.1")
            install("cffi==1.17.1")
            install("chaquopy-libffi")  // (what Chaquopy's cffi itself asks for)
            install("pycparser")
            // --no-deps holds for the WHOLE list, the packages above it too: what Chaquopy's Pillow asks for has to
            // be named as well. Without these PIL doesn't load on the phone ("libjpeg_chaquopy.so not found") and
            // with it ytdown.media: no cut preview at all (1.0.3 to 1.0.6 went out like that).
            install("chaquopy-libjpeg")
            install("chaquopy-freetype")
        }
    }
    sourceSets {
        getByName("main") { srcDir(File(generated, "python")) }
    }
}

dependencies {
    // youtubedl-android's ffmpeg build (what Seal uses): libffmpeg.so, libffprobe.so and their libraries (a zip)
    implementation("io.github.junkfood02.youtubedl-android:ffmpeg:0.18.1")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    // the cutter's preview: picture and sound from the core's local relay (media.RangeProxy)
    implementation("androidx.media3:media3-exoplayer:1.5.1")
    implementation("androidx.media3:media3-ui:1.5.1")
    ffmpegExtra("io.github.junkfood02.youtubedl-android:library:0.18.1@aar")
}

// QuickJS-ng (static Linux build, runs on Android as it is): yt-dlp's JavaScript runtime for YouTube's checks
val quickjsVersion = "v0.18.0"
val quickjsSha256 = "2c005c7171424a598d31c53c8dc4a0ae2e4958eb6fbb37908c885a307c78187c"
val core = listOf("__init__.py", "engine.py", "spotify.py", "sites.py", "extractors.py", "names.py", "selfrepair.py",
                  "item.py", "queue_store.py", "media.py", "ytdlp_loader.py",
                  "version.py")

val prepareShared by tasks.registering {
    description = "Copies the shared Python core, the yt-dlp zip and QuickJS into the build"
    inputs.files(core.map { File(repo, "ytdown/$it") })
    inputs.file(File(repo, "dist/yt-dlp"))
    outputs.dir(generated)
    doLast {
        val py = File(generated, "python/ytdown").apply { mkdirs() }
        core.forEach { File(repo, "ytdown/$it").copyTo(File(py, it), overwrite = true) }
        val assets = File(generated, "assets").apply { mkdirs() }
        File(repo, "dist/yt-dlp").copyTo(File(assets, "yt-dlp.zip"), overwrite = true)
        // ffmpeg-extra.zip: those four, real files under the names ffmpeg asks for (the app unpacks it beside
        // ffmpeg's libraries)
        val outer = ZipFile(ffmpegExtra.singleFile)
        val pyZip = outer.getInputStream(outer.getEntry("jni/arm64-v8a/libpython.zip.so")).use { it.readBytes() }
        outer.close()
        val entries = mutableMapOf<String, Pair<Boolean, ByteArray>>()  // name -> (is link, bytes)
        ZipInputStream(pyZip.inputStream()).use { zin ->
            while (true) {
                val e = zin.nextEntry ?: break
                if (e.name.startsWith("usr/lib/") && !e.isDirectory) entries[e.name.removePrefix("usr/lib/")] =
                    Pair(false, zin.readBytes())
            }
        }
        // (ZipInputStream can't tell links; a link's bytes are its target's name, and real libraries start with ELF)
        fun resolve(name: String, depth: Int = 0): ByteArray? {
            val b = entries[name]?.second ?: return null
            if (b.size > 4 && b[0] == 0x7f.toByte() && b[1] == 'E'.code.toByte()) return b
            return if (depth < 5) resolve(String(b).trim(), depth + 1) else null
        }
        val found = ffmpegExtraLibs.associateWith { resolve(it) ?: error("$it not in youtubedl-android Python package") }
        ZipOutputStream(File(assets, "ffmpeg-extra.zip").outputStream()).use { zout ->
            found.forEach { (name, bytes) ->
                zout.putNextEntry(ZipEntry("usr/lib/$name")); zout.write(bytes); zout.closeEntry()
            }
        }
        File(android.ndkDirectory, "toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so")
            .copyTo(File(generated, "jniLibs/arm64-v8a/libc++_shared.so"), overwrite = true)
        val qjs = File(generated, "jniLibs/arm64-v8a/libqjs.so")
        if (!qjs.isFile) {
            qjs.parentFile.mkdirs()
            val url = "https://github.com/quickjs-ng/quickjs/releases/download/$quickjsVersion/qjs-linux-aarch64"
            val bytes = URI(url).toURL().openStream().use { it.readBytes() }
            val sum = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
            check(sum == quickjsSha256) { "QuickJS download: SHA-256 $sum, expected $quickjsSha256" }
            qjs.writeBytes(bytes)
        }
    }
}
tasks.named("preBuild") { dependsOn(prepareShared) }
// Chaquopy's Python tasks don't run after preBuild: they need it said too
tasks.matching { it.name.endsWith("PythonSources") || it.name.endsWith("PythonRequirementsAssets") }
    .configureEach { dependsOn(prepareShared) }
