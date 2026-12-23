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

    private fun pollLoop(ip: String) {
        val url = URL("http://$ip:8080/frame.jpg")
        val loggedFailure = AtomicBoolean(false)
        while (!stop.get() && !isDestroyed) {
            try {
                val conn = url.openConnection() as HttpURLConnection
                conn.connectTimeout = 3000
                conn.readTimeout = 3000
                conn.useCaches = false
                val bmp = conn.inputStream.use { BitmapFactory.decodeStream(it) }
                conn.disconnect()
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
            } catch (e: Exception) {
                if (loggedFailure.compareAndSet(false, true)) {
                    Log.e("SosyalGozlukCam", "frame alinamadi: $url", e)
                }
            }
            try { Thread.sleep(200) } catch (e: InterruptedException) { break }
        }
    }

    override fun onDestroy() {
        stop.set(true)
        poller.shutdownNow()
        super.onDestroy()
    }
}
