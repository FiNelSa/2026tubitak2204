#!/usr/bin/env python3
"""Bluetooth RFCOMM server for remote face management (Android app).

Pairs with one Android phone over classic Bluetooth (SPP/RFCOMM) and serves
a tiny line-oriented protocol:

  Client -> Server (one command per line, newline-terminated):
    LIST                -> OK <json faces list>
    ENROLL <isim>       -> OK / ERR
    RENAME <eski> <yeni>-> OK / ERR
    DELETE <isim>       -> OK / ERR
    RETRAIN             -> OK / ERR   (reloads faces.json, restarts emo)
    VOICE <isim>        -> OK / ERR   (online Turkish voice; Wi-Fi gerekir)
    ADD_PHOTO <isim>    -> OK / ERR   (kameradan 1 foto ekle)
    DISTANCE            -> OK <metre> (gecerli tarama mesafesi)
    SETDISTANCE <metre> -> OK <metre> / ERR
    STATUS              -> OK <json>
    ROLLBACK [yedek]    -> OK / ERR
    QUIT                -> closes connection

  Server -> Client:
    OK <payload>
    ERR <message>

Run on the Pi:  python3 bt_server.py
It advertises as "Sosyal Gözlük" and prints the RFCOMM channel on startup.
Pair the phone, then connect to this service.
"""
from __future__ import annotations

import json
import subprocess
import sys
import traceback
from pathlib import Path

try:
    import bluetooth  # PyBluez
except Exception as exc:  # pragma: no cover - only missing on non-Pi/dev boxes
    print(f"PyBluez yok / yuklenemedi: {exc}")
    print("Pi'de kur:  sudo apt install python3-bluez  &&  "
          "cp -r /usr/lib/python3/dist-packages/bluetooth /home/pi/emo/lib/python3.11/site-packages/")
    print("(PyPI'daki pybluez/pybluez2 Python 3.11'de derlenmez; Debian paketi yamali.)")
    sys.exit(1)

import wifi
from distance_config import get_max_distance_m, set_max_distance_m
from face_mgmt import (
    list_faces, enroll, rename_face, delete_face, retrain,
    synth_voice_online, status, rollback, list_backups, restart, add_photo,
)

# Fixed service UUID so the Android app can find "Sosyal Gözlük" by UUID after pairing.
SERVICE_NAME = "Sosyal Gözlük"
SERVICE_UUID = "944f5320-3b8a-11ee-be56-0242ac120002"
DESCRIPTION = "Sosyal Gözlük — yüz yönetimi (Android uygulaması)"


def _set_discoverable(on):
    """Best-effort: hide the adapter while a client is connected (discoverability
    is only needed for initial pairing); show it again when idle."""
    try:
        subprocess.run(["bluetoothctl", "discoverable", "on" if on else "off"],
                       capture_output=True, timeout=5)
    except Exception:
        pass


def _resp_ok(payload=""):
    return f"OK {payload}\n" if payload else "OK\n"


def _resp_err(msg):
    return f"ERR {msg}\n"


def handle_command(line):
    parts = line.strip().split()
    if not parts:
        return _resp_err("bos komut")
    cmd = parts[0].upper()
    args = parts[1:]

    try:
        if cmd == "WIFI_LIST":
            return _resp_ok(json.dumps(wifi.scan(), ensure_ascii=False))
        if cmd == "WIFI_CONNECT":
            data = json.loads(line.strip().split(None, 1)[1])
            return _resp_ok(wifi.connect(data["ssid"], data.get("password", "")))
        if cmd == "LIST":
            return _resp_ok(json.dumps(list_faces(), ensure_ascii=False))
        if cmd == "STATUS":
            return _resp_ok(json.dumps(status(), ensure_ascii=False))
        if cmd == "ENROLL":
            if not args:
                return _resp_err("kullanim: ENROLL <isim>")
            ok, msg = enroll(args[0])
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "RENAME":
            if len(args) < 2:
                return _resp_err("kullanim: RENAME <eski> <yeni>")
            ok, msg = rename_face(args[0], args[1])
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "DELETE":
            if not args:
                return _resp_err("kullanim: DELETE <isim>")
            ok, msg = delete_face(args[0])
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "RETRAIN":
            ok, msg = retrain()
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "VOICE":
            if not args:
                return _resp_err("kullanim: VOICE <isim>")
            ok, msg = synth_voice_online(args[0])
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "ADD_PHOTO":
            if not args:
                return _resp_err("kullanim: ADD_PHOTO <isim>")
            ok, msg = add_photo(args[0])
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "DISTANCE":
            return _resp_ok(str(get_max_distance_m()))
        if cmd == "SETDISTANCE":
            if not args:
                return _resp_err("kullanim: SETDISTANCE <metre>")
            try:
                return _resp_ok(str(set_max_distance_m(args[0])))
            except ValueError as exc:
                return _resp_err(str(exc))
        if cmd == "ROLLBACK":
            ok, msg = rollback(args[0] if args else None)
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "RESTART":
            ok, msg = restart()
            return _resp_ok(msg) if ok else _resp_err(msg)
        if cmd == "BACKUPS":
            return _resp_ok(json.dumps(list_backups(), ensure_ascii=False))
        if cmd == "QUIT":
            return "BYE\n"
        return _resp_err(f"bilinmeyen komut: {cmd}")
    except Exception as exc:
        return _resp_err(f"hata: {exc}")


def serve():
    server_sock = bluetooth.BluetoothSocket(bluetooth.RFCOMM)
    server_sock.bind(("", bluetooth.PORT_ANY))
    server_sock.listen(1)
    port = server_sock.getsockname()[1]

    try:
        bluetooth.advertise_service(
            server_sock, SERVICE_NAME,
            service_id=SERVICE_UUID,
            service_classes=[SERVICE_UUID, bluetooth.SERIAL_PORT_CLASS],
            profiles=[bluetooth.SERIAL_PORT_PROFILE],
            description=DESCRIPTION,
        )
    except Exception as exc:
        print(f"SDP reklami basarisiz: {exc}")
        print("Adapter acik ve kesfedilebilir olmali:")
        print("  bluetoothctl power on && bluetoothctl discoverable on && bluetoothctl pairable on")
        raise

    print(f"Sosyal Gözlük Bluetooth sunucu basladi, RFCOMM kanali {port}")
    print("Telefonu eşleştir (pair) ve bu servise baglan.")
    print("Durdurmak icin Ctrl+C")

    try:
        while True:
            client_sock, addr = server_sock.accept()
            print(f"Baglanti: {addr}")
            _set_discoverable(False)
            try:
                client_sock.settimeout(None)
                buf = ""
                while True:
                    data = client_sock.recv(1024)
                    if not data:
                        break
                    buf += data.decode("utf-8", errors="replace")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        print(f"<- {line.split()[0]}")  # argumanlar (parola) loglanmaz
                        if line.upper() == "QUIT":
                            client_sock.send("BYE\n")
                            break
                        resp = handle_command(line)
                        print(f"-> {resp.strip()}")
                        client_sock.send(resp.encode("utf-8"))
            except Exception as exc:
                print(f"Baglanti hatasi: {exc}")
            finally:
                try:
                    client_sock.close()
                except Exception:
                    pass
                _set_discoverable(True)
                print("Baglanti kapatildi, yeni baglanti bekleniyor...")
    except KeyboardInterrupt:
        print("\nDurduruluyor...")
    finally:
        server_sock.close()
        try:
            bluetooth.stop_advertising(server_sock)
        except Exception:
            pass
        print("Sunucu kapatildi.")


if __name__ == "__main__":
    serve()
