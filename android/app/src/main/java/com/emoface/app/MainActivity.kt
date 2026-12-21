package com.emoface.app

import android.app.AlertDialog
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.widget.ArrayAdapter
import androidx.appcompat.app.AppCompatActivity
import com.emoface.app.databinding.ActivityMainBinding
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStreamReader
import java.io.PrintWriter
import java.util.UUID

const val SERVICE_UUID_STRING = "944f5320-3b8a-11ee-be56-0242ac120002"
const val SERVICE_NAME = "EmoFace"
const val SOCKET_READ_TIMEOUT_MS = 300_000

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding

    private val btAdapter by lazy { BluetoothAdapter.getDefaultAdapter() }
    private val mainHandler = Handler(Looper.getMainLooper())
    private val workerThread = HandlerThread("EmoFaceWorker").apply { start() }
    private val workerHandler = Handler(workerThread.looper)

    private var socket: BluetoothSocket? = null
    private var out: PrintWriter? = null
    private var inReader: BufferedReader? = null
    private var connectedDevice: BluetoothDevice? = null

    // Permission launcher for BLUETOOTH_CONNECT (Android 12+).
    private val requestConnectPermission =
        registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                log("Bluetooth izni verildi.")
                pickAndConnect()
            } else {
                log("Bluetooth izni reddedildi - ayarlardan etkinleştirmelisiniz.", error = true)
            }
        }

    private val requestEnableBt =
        registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult()) { result ->
            if (result.resultCode == android.app.Activity.RESULT_OK) {
                log("Bluetooth etkinleştirildi.")
                pickAndConnect()
            } else {
                log("Bluetooth etkinleştirilmedi.", error = true)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        if (btAdapter == null) {
            log("Bu cihazda Bluetooth bulunamadı.", error = true)
            setConnectEnabled(false)
            return
        }

        binding.btnConnect.setOnClickListener {
            ensureConnectPermission { pickAndConnect() }
        }
        binding.btnDisconnect.setOnClickListener { disconnect() }
        binding.btnRefresh.setOnClickListener { runCommand("LIST") }
        binding.btnAdd.setOnClickListener { runCommand("ENROLL ${binding.etAddName.text.toString().trim()}") }
        binding.btnRename.setOnClickListener {
            runCommand("RENAME ${binding.etRenameOld.text.toString().trim()} ${binding.etRenameNew.text.toString().trim()}")
        }
        binding.btnDelete.setOnClickListener {
            val name = binding.etDeleteName.text.toString().trim()
            if (name.isNotEmpty()) {
                confirmDelete(name) { runCommand("DELETE $name") }
            }
        }
        binding.btnRetrain.setOnClickListener { runCommand("RETRAIN") }
        binding.btnVoice.setOnClickListener { runCommand("VOICE ${binding.etAddName.text.toString().trim()}") }
        binding.btnRollback.setOnClickListener { runCommand("ROLLBACK") }

        refreshFaces()
        updateUi(connected = false)
    }

    override fun onDestroy() {
        disconnect()
        workerThread.quitSafely()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ UI

    private fun log(msg: String, error: Boolean = false) {
        mainHandler.post {
            val tv = binding.tvLog
            val prefix = if (error) "[HATA] " else ""
            tv.append("$prefix$msg\n")
        }
    }

    private fun showToast(msg: String) {
        mainHandler.post {
            android.widget.Toast.makeText(this, msg, android.widget.Toast.LENGTH_SHORT).show()
        }
    }

    private fun setConnectEnabled(enabled: Boolean) {
        binding.btnConnect.isEnabled = enabled
    }

    private fun updateUi(connected: Boolean, device: BluetoothDevice? = null) {
        connectedDevice = device
        binding.btnDisconnect.isEnabled = connected
        binding.btnConnect.isEnabled = !connected
        binding.btnRefresh.isEnabled = connected
        binding.btnAdd.isEnabled = connected
        binding.btnRename.isEnabled = connected
        binding.btnDelete.isEnabled = connected
        binding.btnRetrain.isEnabled = connected
        binding.btnVoice.isEnabled = connected
        binding.btnRollback.isEnabled = connected

        val statusTv = binding.tvStatus
        if (connected) {
            statusTv.text = getString(R.string.status_connected, device?.name ?: device?.address ?: "?")
            statusTv.setTextColor(android.graphics.Color.parseColor("#2E7D32"))
        } else {
            statusTv.text = getString(R.string.status_disconnected)
            statusTv.setTextColor(android.graphics.Color.parseColor("#C62828"))
        }
    }

    private fun refreshFaces() {
        // Last known list is shown after LIST command; clear until then.
        binding.listFaces.adapter = null
    }

    private fun showFaces(json: String) {
        try {
            val obj = org.json.JSONObject(json)
            val arr = obj.getJSONArray("faces")
            val items = mutableListOf<String>()
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val name = o.getString("name")
                val photos = o.getInt("photos")
                val hasVoice = o.getBoolean("has_voice")
                val voiceTxt = if (hasVoice) "var" else "yok"
                items.add(getString(R.string.face_item, name, photos, voiceTxt))
            }
            mainHandler.post {
                val adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1, items)
                binding.listFaces.adapter = adapter
                if (items.isEmpty()) {
                    log(getString(R.string.no_faces))
                }
            }
        } catch (e: Exception) {
            log("Liste çözümlenemedi: $json", error = true)
        }
    }

    // ------------------------------------------------------------------ Permission

    private fun ensureConnectPermission(action: () -> Unit) {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
            if (checkSelfPermission(android.Manifest.permission.BLUETOOTH_CONNECT) ==
                android.content.pm.PackageManager.PERMISSION_GRANTED
            ) {
                action()
            } else {
                requestConnectPermission.launch(android.Manifest.permission.BLUETOOTH_CONNECT)
            }
        } else {
            action()
        }
    }

    // ------------------------------------------------------------------ Bluetooth

    private fun pickAndConnect() {
        val paired = btAdapter?.bondedDevices ?: emptySet()
        if (paired.isEmpty()) {
            log(getString(R.string.no_paired_devices), error = true)
            showToast(getString(R.string.no_paired_devices))
            return
        }
        val names = paired.map { it.name ?: it.address }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.choose_device))
            .setItems(names) { _, which ->
                val device = paired.toList()[which]
                connect(device)
            }
            .setNegativeButton(getString(android.R.string.cancel)) { _, _ -> }
            .show()
    }

    private fun connect(device: BluetoothDevice) {
        disconnect()
        log("${getString(R.string.status_connecting)} ${device.name ?: device.address}")
        workerHandler.post {
            try {
                val uuid = UUID.fromString(SERVICE_UUID_STRING)
                val s = device.createRfcommSocketToServiceRecord(uuid)
                s.connect()
                s.soTimeout = SOCKET_READ_TIMEOUT_MS
                out = PrintWriter(s.outputStream, true)
                inReader = BufferedReader(InputStreamReader(s.inputStream, "UTF-8"))
                socket = s
                connectedDevice = device
                mainHandler.post { updateUi(connected = true, device = device) }
                log("Bağlandı: ${device.name ?: device.address}")
                // fetch initial face list
                sendAndReceive("LIST")?.let { response ->
                    if (response.startsWith("OK ")) showFaces(response.removePrefix("OK "))
                }
            } catch (e: IOException) {
                mainHandler.post {
                    log("Bağlantı başarısız: ${e.message}", error = true)
                    updateUi(connected = false)
                }
            }
        }
    }

    private fun disconnect() {
        workerHandler.post {
            try { inReader?.close() } catch (_: Exception) {}
            try { out?.close() } catch (_: Exception) {}
            try { socket?.close() } catch (_: Exception) {}
            inReader = null
            out = null
            socket = null
        }
        mainHandler.post { updateUi(connected = false) }
        log("Bağlantı kesildi.")
    }

    /** Send one command and return the single-line response (blocking). */
    private fun sendAndReceive(cmd: String): String? {
        return try {
            out?.let { writer ->
                writer.println(cmd)
                writer.flush()
                inReader?.readLine()
            }
        } catch (e: IOException) {
            mainHandler.post {
                log("İletişim hatası: ${e.message}", error = true)
                updateUi(connected = false)
            }
            null
        }
    }

    private fun runCommand(cmd: String) {
        if (cmd.isBlank()) {
            log("Boş komut gönderilemez.", error = true)
            return
        }
        if (out == null || socket == null) {
            log("Önce Pi ile bağlanın.", error = true)
            return
        }
        log("Gönderildi: $cmd")
        workerHandler.post {
            val response = sendAndReceive(cmd) ?: return@workerHandler
            mainHandler.post {
                log("Yanıt: $response")
                when {
                    response.startsWith("OK ") -> {
                        val payload = response.removePrefix("OK ")
                        when {
                            cmd.startsWith("LIST") -> showFaces(payload)
                            cmd.startsWith("STATUS") -> {
                                try {
                                    val obj = org.json.JSONObject(payload)
                                    val active = obj.getBoolean("service_active")
                                    log("Durum: emo servis ${if (active) "çalışıyor" else "durduruldu"}")
                                } catch (_: Exception) {}
                            }
                        }
                    }
                    response.startsWith("ERR ") -> log("Hata: ${response.removePrefix("ERR ")}", error = true)
                    response == "BYE" -> { /* connection closed by peer */ }
                    else -> log("Bilinmeyen yanıt: $response")
                }
            }
        }
    }

    private fun confirmDelete(name: String, onConfirm: () -> Unit) {
        AlertDialog.Builder(this)
            .setTitle(getString(R.string.confirm_delete, name))
            .setPositiveButton(getString(R.string.yes)) { _, _ -> onConfirm() }
            .setNegativeButton(getString(R.string.no)) { _, _ -> }
            .show()
    }
}
