package com.emoface.app

import android.graphics.BitmapFactory
import android.os.Bundle
import android.util.Log
import android.view.View
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.emoface.app.databinding.ActivityCamBinding
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/** Full-screen live Pi camera (landscape, immersive). Polls annotated JPEGs
 *  over Wi-Fi; boxes/labels are burned in by the Pi. */
class CamActivity : AppCompatActivity() {

    private lateinit var ui: ActivityCamBinding
    private val stop = AtomicBoolean(false)
    private val poller = Executors.newSingleThreadExecutor()
    private var firstFrame = true

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        ui = ActivityCamBinding.inflate(layoutInflater)
        setContentView(ui.root)
        ui.btnCamClose.setOnClickListener { finish() }

        val ip = intent.getStringExtra("ip").orEmpty()
        if (ip.isBlank()) {
            finish()
            return
        }
        poller.execute { pollLoop(ip) }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideBars()
    }

    private fun hideBars() {
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior =
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    /** MJPEG stream client: one connection, each part is a JPEG frame. */
    private fun pollLoop(ip: String) {
        val url = URL("http://$ip:8080/stream")
        val loggedFailure = AtomicBoolean(false)
        while (!stop.get() && !isDestroyed) {
            try {
                val conn = url.openConnection() as HttpURLConnection
                conn.connectTimeout = 5000
                conn.readTimeout = 10000
                conn.useCaches = false
                conn.inputStream.use { raw ->
                    val input = java.io.BufferedInputStream(raw)
                    while (!stop.get() && !isDestroyed) {
                        val jpeg = readPart(input) ?: break
                        val bmp = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)
                        if (bmp != null && !stop.get()) {
                            runOnUiThread {
                                ui.camImage.setImageBitmap(bmp)
                                if (firstFrame) {
                                    firstFrame = false
                                    ui.camConnecting.visibility = View.GONE
                                    ui.camLivePill.visibility = View.VISIBLE
                                }
                            }
                        }
                    }
                }
                conn.disconnect()
            } catch (e: Exception) {
                if (loggedFailure.compareAndSet(false, true)) {
                    Log.e("SosyalGozlukCam", "stream alinamadi: $url", e)
                }
            }
            try { Thread.sleep(500) } catch (e: InterruptedException) { break }
        }
    }

    /** Reads one multipart chunk (headers until blank line, then Content-Length bytes). */
    private fun readPart(input: java.io.InputStream): ByteArray? {
        var contentLength = -1
        while (true) {
            val line = readLine(input) ?: return null
            if (line.isEmpty()) {
                if (contentLength >= 0) break
                continue  // part separator / stray blank line
            }
            if (line.startsWith("Content-Length:", ignoreCase = true)) {
                contentLength = line.substringAfter(":").trim().toIntOrNull() ?: -1
            }
        }
        val buf = ByteArray(contentLength)
        var read = 0
        while (read < buf.size) {
            val n = input.read(buf, read, buf.size - read)
            if (n < 0) return null
            read += n
        }
        // trailing CRLF before next boundary
        readLine(input)
        return buf
    }

    private fun readLine(input: java.io.InputStream): String? {
        val sb = StringBuilder()
        while (true) {
            val b = input.read()
            if (b < 0) return if (sb.isEmpty()) null else sb.toString()
            if (b == '\n'.code) break
            if (b != '\r'.code) sb.append(b.toChar())
        }
        return sb.toString()
    }

    override fun onDestroy() {
        stop.set(true)
        poller.shutdownNow()
        super.onDestroy()
    }
}
