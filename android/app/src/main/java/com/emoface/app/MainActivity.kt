package com.emoface.app

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.emoface.app.databinding.ActivityMainBinding
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.button.MaterialButton
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.snackbar.Snackbar
import org.json.JSONObject
import java.io.BufferedReader
import java.io.IOException
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors

private val SERVICE_UUID: UUID = UUID.fromString("944f5320-3b8a-11ee-be56-0242ac120002")
private val NAME_RULE = Regex("[\\p{L}\\p{N}_-]+")

private data class Face(val name: String, val photos: Int, val hasVoice: Boolean)

class MainActivity : AppCompatActivity() {

    private lateinit var ui: ActivityMainBinding
    private val adapter by lazy { BluetoothAdapter.getDefaultAdapter() }
    private val io = Executors.newSingleThreadExecutor()
    private val history = StringBuilder()

    // Main-thread state. A non-null socket with a null reader means "connecting".
    private var socket: BluetoothSocket? = null
    private var reader: BufferedReader? = null
    private var deviceName = ""
    private var busyText: String? = null
    private var faces = listOf<Face>()

    private val askPermission = registerForActivityResult(RequestPermission()) { granted ->
        if (granted) pickDevice() else notify(getString(R.string.no_permission))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = ActivityMainBinding.inflate(layoutInflater)
        setContentView(ui.root)

        ui.btnConnect.setOnClickListener {
            if (socket != null) disconnect()
            else if (Build.VERSION.SDK_INT >= 31 &&
                checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED
            ) askPermission.launch(Manifest.permission.BLUETOOTH_CONNECT)
            else pickDevice()
        }
        ui.btnAdd.setOnClickListener {
            askName(R.string.add_face, R.string.start, getString(R.string.add_help), "") {
                send("ENROLL $it", getString(R.string.busy_add))
            }
        }
        ui.btnRestart.setOnClickListener { send("RESTART") }
        ui.btnMore.setOnClickListener { showMenu() }
        ui.listFaces.setOnItemClickListener { _, _, i, _ -> showPerson(faces[i]) }
        render()
    }

    override fun onDestroy() {
        close()
        io.shutdown()
        super.onDestroy()
    }

    // ---------------------------------------------------------------- UI

    private fun render() {
        val connected = reader != null
        val idle = connected && busyText == null
        ui.tvStatus.text = when {
            connected -> getString(R.string.status_connected, deviceName)
            socket != null -> getString(R.string.status_connecting)
            else -> getString(R.string.status_disconnected)
        }
        ui.dot.background.mutate().setTint(
            ContextCompat.getColor(this, if (connected) R.color.ok else R.color.secondary))
        ui.btnConnect.setText(if (socket != null) R.string.disconnect else R.string.connect)
        ui.btnAdd.isEnabled = idle
        ui.listFaces.isEnabled = idle
        ui.btnRestart.isEnabled = idle
        ui.busy.visibility = if (busyText != null) View.VISIBLE else View.GONE
        ui.tvBusy.text = busyText
        ui.listFaces.visibility = if (faces.isEmpty()) View.GONE else View.VISIBLE
        ui.tvEmpty.visibility = if (faces.isEmpty()) View.VISIBLE else View.GONE
        ui.tvEmpty.setText(if (connected) R.string.empty else R.string.empty_off)
    }

    private fun showFaces(json: String) {
        val array = JSONObject(json).getJSONArray("faces")
        faces = (0 until array.length()).map {
            val o = array.getJSONObject(it)
            Face(o.getString("name"), o.getInt("photos"), o.getBoolean("has_voice"))
        }
        ui.listFaces.adapter = object : ArrayAdapter<Face>(this, R.layout.list_item_face, R.id.name, faces) {
            override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
                val row = convertView ?: layoutInflater.inflate(R.layout.list_item_face, parent, false)
                val face = faces[position]
                row.findViewById<TextView>(R.id.avatar).text = face.name.take(1).uppercase(Locale("tr"))
                row.findViewById<TextView>(R.id.name).text = face.name
                row.findViewById<TextView>(R.id.detail).text = getString(
                    R.string.detail, face.photos,
                    getString(if (face.hasVoice) R.string.voice_yes else R.string.voice_no))
                return row
            }
        }
    }

    private fun showNetworks(json: JSONObject) {
        val array = json.getJSONArray("networks")
        val names = (0 until array.length()).map { array.getString(it) }
        val current = json.getString("current")
        val title = if (current.isEmpty()) getString(R.string.wifi_none)
            else getString(R.string.wifi_current, current)
        MaterialAlertDialogBuilder(this)
            .setTitle(title)
            .setItems((names + getString(R.string.wifi_other)).toTypedArray()) { _, i ->
                askWifi(names.getOrNull(i))
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    /** ssid null ise ağ adı da elle girilir (gizli ağ). */
    private fun askWifi(ssid: String?) {
        val name = EditText(this).apply {
            setHint(R.string.wifi_name)
            inputType = InputType.TYPE_CLASS_TEXT
        }
        val password = EditText(this).apply {
            setHint(R.string.wifi_password)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val pad = (20 * resources.displayMetrics.density).toInt()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, 0, pad, 0)
            if (ssid == null) addView(name)
            addView(password)
        }
        MaterialAlertDialogBuilder(this)
            .setTitle(ssid ?: getString(R.string.wifi_other))
            .setView(box)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.wifi_join) { _, _ ->
                val json = JSONObject()
                    .put("ssid", ssid ?: name.text.toString())
                    .put("password", password.text.toString())
                send("WIFI_CONNECT $json", getString(R.string.busy_wifi))
            }
            .show()
    }

    private fun warnStale() {
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.warn_title)
            .setMessage(R.string.warn_msg)
            .setNegativeButton(R.string.later, null)
            .setPositiveButton(R.string.restart) { _, _ -> send("RESTART") }
            .show()
    }

    private fun sheet(title: String, actions: List<Pair<Int, () -> Unit>>) {
        val dialog = BottomSheetDialog(this)
        val pad = (16 * resources.displayMetrics.density).toInt()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        box.addView(TextView(this).apply {
            text = title
            textSize = 20f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(pad, 0, pad, pad / 2)
        })
        for ((label, action) in actions) {
            box.addView(MaterialButton(this, null, com.google.android.material.R.attr.borderlessButtonStyle).apply {
                setText(label)
                textSize = 17f
                isAllCaps = false
                letterSpacing = 0f
                minHeight = pad * 3
                if (label == R.string.delete_face) setTextColor(ContextCompat.getColor(context, R.color.danger))
                setOnClickListener { dialog.dismiss(); action() }
            })
        }
        dialog.setContentView(box)
        dialog.show()
    }

    private fun showMenu() {
        val actions = mutableListOf<Pair<Int, () -> Unit>>()
        if (reader != null && busyText == null) {
            actions += R.string.wifi to { send("WIFI_LIST", getString(R.string.busy_scan)) }
            actions += R.string.refresh to { send("LIST") }
            actions += R.string.retrain to { send("RETRAIN") }
            actions += R.string.rollback to { send("ROLLBACK") }
        }
        actions += R.string.log to {
            MaterialAlertDialogBuilder(this).setTitle(R.string.log).setMessage(history.toString())
                .setPositiveButton(R.string.close, null).show()
            Unit
        }
        sheet(getString(R.string.more), actions)
    }

    private fun showPerson(face: Face) = sheet(face.name, listOf(
        R.string.rename_face to {
            askName(R.string.rename_face, R.string.save, null, face.name) { send("RENAME ${face.name} $it") }
        },
        R.string.voice to { send("VOICE ${face.name}") },
        R.string.delete_face to {
            val d = MaterialAlertDialogBuilder(this)
                .setTitle(getString(R.string.confirm_delete, face.name))
                .setMessage(R.string.confirm_delete_msg)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.delete_face) { _, _ -> send("DELETE ${face.name}") }
                .show()
            d.getButton(android.content.DialogInterface.BUTTON_POSITIVE)
                .setTextColor(ContextCompat.getColor(this, R.color.danger))
        }
    ))

    private fun askName(title: Int, ok: Int, help: String?, initial: String, done: (String) -> Unit) {
        val input = EditText(this).apply {
            setHint(R.string.hint_name)
            setText(initial)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
        }
        val pad = (20 * resources.displayMetrics.density).toInt()
        val box = FrameLayout(this).apply { setPadding(pad, 0, pad, 0); addView(input) }
        val dialog = MaterialAlertDialogBuilder(this)
            .setTitle(title).setMessage(help).setView(box)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(ok, null)
            .show()
        dialog.getButton(android.content.DialogInterface.BUTTON_POSITIVE).setOnClickListener {
            val name = input.text.toString().trim()
            if (NAME_RULE.matches(name)) { dialog.dismiss(); done(name) }
            else input.error = getString(R.string.bad_name)
        }
    }

    private fun notify(message: String) {
        history.appendLine(message)
        Snackbar.make(ui.root, message, Snackbar.LENGTH_LONG).setAnchorView(ui.btnAdd).show()
    }

    // ---------------------------------------------------------------- Bluetooth

    private fun pickDevice() {
        val bt = adapter ?: return notify(getString(R.string.no_bt))
        if (!bt.isEnabled) return notify(getString(R.string.bt_off))
        val paired = bt.bondedDevices.toList()
        if (paired.isEmpty()) return notify(getString(R.string.no_paired_devices))
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.choose_device)
            .setItems(paired.map { it.name ?: it.address }.toTypedArray()) { _, i -> connect(paired[i]) }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun connect(device: BluetoothDevice) {
        val s = try {
            device.createRfcommSocketToServiceRecord(SERVICE_UUID)
        } catch (e: IOException) {
            return notify(getString(R.string.connect_failed))
        }
        socket = s
        deviceName = device.name ?: device.address
        render()
        io.execute {
            try {
                s.connect()
                val input = s.inputStream.bufferedReader()
                runOnUiThread {
                    if (socket === s) { reader = input; send("LIST") }
                }
            } catch (e: IOException) {
                runOnUiThread { drop(s, getString(R.string.connect_failed)) }
            }
        }
    }

    private fun send(cmd: String, busy: String = getString(R.string.busy)) {
        val s = socket ?: return
        val input = reader ?: return
        busyText = busy
        history.appendLine("> ${cmd.substringBefore(' ')}")
        render()
        io.execute {
            val reply = try {
                s.outputStream.write("$cmd\n".toByteArray())
                input.readLine()
            } catch (e: IOException) {
                null
            }
            runOnUiThread { handle(s, cmd, reply) }
        }
    }

    private fun handle(s: BluetoothSocket, cmd: String, reply: String?) {
        if (socket !== s || isDestroyed) return
        if (reply == null) return drop(s, getString(R.string.lost))
        history.appendLine(reply)
        busyText = null
        if (!reply.startsWith("OK")) {
            notify(getString(R.string.failed, reply.removePrefix("ERR ")))
        } else if (cmd == "LIST") {
            try { showFaces(reply.removePrefix("OK ")) }
            catch (e: org.json.JSONException) { notify(getString(R.string.failed, reply)) }
        } else if (cmd == "WIFI_LIST") {
            try { showNetworks(JSONObject(reply.removePrefix("OK "))) }
            catch (e: org.json.JSONException) { notify(getString(R.string.failed, reply)) }
        } else {
            notify(getString(R.string.done))
            if (listOf("DELETE", "RENAME", "ROLLBACK").any { cmd.startsWith(it) }) warnStale()
            return send("LIST")
        }
        render()
    }

    /** Closing from the main thread also unblocks a pending connect or read. */
    private fun close() {
        try { socket?.close() } catch (_: IOException) {}
        socket = null
        reader = null
        busyText = null
        faces = emptyList()
    }

    private fun disconnect() {
        close()
        render()
    }

    private fun drop(s: BluetoothSocket, message: String) {
        if (socket !== s || isDestroyed) return
        disconnect()
        notify(message)
    }
}
