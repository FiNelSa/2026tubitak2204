"""Face-management operations reachable remotely (Bluetooth/Android app).

Runs on the Pi. Wraps FaceMemory + camera capture + online (Wi-Fi) voice synthesis
so an Android app can add/list/rename/delete/retrain saved faces over a
Bluetooth serial link without touching a terminal.

Every mutating operation backs up faces.json first so it can be rolled back
on failure. Operations that need the camera stop the `emo` systemd service
first (the detector holds /dev/video0) and restart it when done.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import cv2

from face_memory import BASE, DB, FaceMemory, YUNET, capture
from gen_voices import synth_single

# Resolve paths locally so this module imports cleanly.
HERE = Path(__file__).resolve().parent
SOUNDS = HERE / "sounds"
FACES_DIR = HERE / "faces"
BACKUPS = HERE / "backups"
SERVICE = "emo"

BACKUPS.mkdir(parents=True, exist_ok=True)


def _run(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def service_active():
    r = _run(["systemctl", "is-active", "--quiet", SERVICE], timeout=5)
    return r.returncode == 0


def _systemctl(action, timeout=20):
    """pi kullanicisi icin sudo gerekir (bkz. update.sh). Hata sessizce yutulmaz."""
    r = _run(["sudo", "-n", "/usr/bin/systemctl", action, SERVICE], timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"emo {action} basarisiz: {r.stderr.strip()}")


def service_stop():
    _systemctl("stop")


def service_start():
    _systemctl("start")


def restart():
    _systemctl("restart")
    return True, "emo yeniden baslatildi"


def backup_db():
    """Copy faces.json (and faces/) into backups/ with a timestamp stamp."""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUPS / f"faces-{ts}"
    dest.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        shutil.copy2(DB, dest / "faces.json")
    if FACES_DIR.exists():
        shutil.copytree(FACES_DIR, dest / "faces", dirs_exist_ok=True)
    (dest / "meta.json").write_text(
        json.dumps({"time": ts, "service_was_active": service_active()},
                   ensure_ascii=False), encoding="utf-8")
    return dest


def list_backups(limit=10):
    return sorted([p.name for p in BACKUPS.iterdir() if p.is_dir()])[-limit:]


def rollback(backup_name=None):
    """Restore faces.json + faces/ from a backup. Latest by default."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    if backup_name is None:
        b = list_backups(1)
        if not b:
            return False, "no backups"
        backup_name = b[0]
    src = BACKUPS / backup_name
    if not src.exists():
        return False, f"backup {backup_name} not found"
    # restart-safe: stop service while restoring
    was_active = service_active()
    if was_active:
        service_stop()
    try:
        if (src / "faces.json").exists():
            shutil.copy2(src / "faces.json", DB)
        faces_src = src / "faces"
        if faces_src.exists():
            if FACES_DIR.exists():
                shutil.rmtree(FACES_DIR)
            shutil.copytree(faces_src, FACES_DIR)
    finally:
        if was_active:
            service_start()
    return True, f"rolled back to {backup_name}"


# --------------------------------------------------------------------------- voice

def synth_voice_online(name):
    """Generate sounds/name_<name>.wav online (Edge TTS, Wi-Fi gerekir). Returns (ok, msg)."""
    try:
        synth_single(name)
        return True, f"voice ready -> sounds/name_{name}.wav"
    except Exception as e:
        return False, f"ses olusturulamadi: {e}"


# --------------------------------------------------------------------------- operations

def list_faces():
    mem = FaceMemory()  # downloads + loads models
    return {"faces": mem.detail()}


def enroll(name, photos=8):
    """Enroll a new person: stop emo, capture, embed, save, voice, restart."""
    name = name.strip()
    if not name:
        return False, "isim bos olamaz"
    mem = FaceMemory()
    if name in mem.db:
        return False, f"{name} zaten kayitli"

    backup_db()
    was_active = service_active()
    if was_active:
        service_stop()

    try:
        capture(name, count=photos)            # uses Pi camera
        # embed only the new photos; no full DB rebuild (enroll_folder re-embeds everyone)
        folder = FACES_DIR / name
        detector = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.8)
        for path in sorted(folder.glob("*.jpg")):
            img = cv2.imread(str(path))
            if img is None:
                continue
            scale = min(1.0, 640 / max(img.shape[:2]))
            img = cv2.resize(img, None, fx=scale, fy=scale)
            detector.setInputSize((img.shape[1], img.shape[0]))
            _, faces = detector.detect(img)
            if faces is None or len(faces) != 1:
                continue
            mem.add(name, img, faces[0])
        mem.save()
        ok, msg = synth_voice_online(name)     # online Turkish voice (Wi-Fi gerekir)
        if not ok:
            # keep the face but report voice failure (non-fatal)
            pass
        if was_active:
            service_start()
        return True, f"{name} kaydedildi ({msg})"
    except Exception as e:
        if was_active:
            service_start()
        return False, f"kayit basarisiz: {e}"


def rename_face(old_name, new_name):
    old_name = old_name.strip(); new_name = new_name.strip()
    backup_db()
    was_active = service_active()
    if was_active:
        service_stop()
    try:
        mem = FaceMemory()
        ok = mem.rename(old_name, new_name)
        if was_active:
            service_start()
        if not ok:
            return False, "isim degistirilemedi"
        # regenerate voice for the new name (online; Wi-Fi yoksa eski ses dosyası kalır)
        synth_voice_online(new_name)
        return True, f"{old_name} -> {new_name}"
    except Exception as e:
        if was_active:
            service_start()
        return False, f"degistirme basarisiz: {e}"


def add_photo(name):
    """Capture one extra photo for an existing person and re-embed them."""
    name = name.strip()
    mem = FaceMemory()
    if name not in mem.db:
        return False, f"{name} bulunamadi"
    backup_db()
    was_active = service_active()
    if was_active:
        service_stop()
    try:
        capture(name, count=1)            # uses Pi camera
        n = mem.rebuild_person(name)
        if was_active:
            service_start()
        if n == 0:
            return False, "fotograf cekildi ama yuz bulunamadi"
        return True, f"{name} icin fotograf eklendi ({n} fotograf)"
    except Exception as e:
        if was_active:
            service_start()
        return False, f"fotograf eklenemedi: {e}"


def delete_face(name):
    name = name.strip()
    backup_db()
    was_active = service_active()
    if was_active:
        service_stop()
    try:
        mem = FaceMemory()
        ok = mem.delete(name)
        if was_active:
            service_start()
        if not ok:
            return False, f"{name} bulunamadi"
        return True, f"{name} silindi"
    except Exception as e:
        if was_active:
            service_start()
        return False, f"silme basarisiz: {e}"


def retrain():
    """Reload faces.json into the running detector (restart emo)."""
    backup_db()
    was_active = service_active()
    if was_active:
        service_stop()
    try:
        mem = FaceMemory()  # force reload from faces.json
        _ = mem.detail()
        if was_active:
            service_start()
        return True, "bellek yuklendi"
    except Exception as e:
        if was_active:
            service_start()
        return False, f"yukleme basarisiz: {e}"


def status():
    import wifi
    return {
        "service_active": service_active(),
        "faces": [f["name"] for f in list_faces()["faces"]],
        "ip": wifi.local_ip(),
    }
