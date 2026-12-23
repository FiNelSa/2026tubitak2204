"""Face memory: OpenCV SFace embeddings on top of YuNet detections.

Enroll:  python face_memory.py <name>   (captures from the camera)
         or put photos in faces/<name>/*.jpg and run  python face_memory.py
Use:     name = memory.identify(frame, face)   # face = one YuNet output row
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

BASE = Path(__file__).resolve().parent
SFACE = BASE / "face_recognition_sface_2021dec.onnx"
YUNET = BASE / "face_detection_yunet_2023mar.onnx"
DB = BASE / "faces.json"
ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models/"
URLS = {SFACE: ZOO + "face_recognition_sface/" + SFACE.name,
        YUNET: ZOO + "face_detection_yunet/" + YUNET.name}
THRESHOLD = 0.363  # cosine similarity, OpenCV's reference value


def download_models():
    for path, url in URLS.items():
        if not path.exists():
            print("indiriliyor:", path.name, flush=True)
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.replace(path)


class FaceMemory:
    def __init__(self):
        download_models()
        self.rec = cv2.FaceRecognizerSF.create(str(SFACE), "")
        self.db = json.loads(DB.read_text("utf-8")) if DB.exists() else {}
        self._db_stamp = self._stamp()

    @staticmethod
    def _stamp():
        """(mtime_ns, size) of faces.json, or None if missing."""
        try:
            st = DB.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def reload_if_changed(self):
        """Re-read faces.json if bt_server rewrote it (delete/rename/rollback).

        The emo process otherwise keeps serving the startup snapshot, so a
        deleted/renamed face keeps being recognized until restart. Returns
        True if the db was refreshed; keeps the old db on read errors.
        """
        stamp = self._stamp()
        if stamp == self._db_stamp:
            return False
        try:
            data = json.loads(DB.read_text("utf-8")) if DB.exists() else {}
        except (OSError, json.JSONDecodeError):
            return False
        self.db = data
        self._db_stamp = stamp
        print(f"faces.json yenilendi: {sorted(self.db)}", flush=True)
        return True

    def embed(self, frame, face):
        aligned = self.rec.alignCrop(frame, face)
        v = self.rec.feature(aligned).flatten()
        return v / np.linalg.norm(v)

    def identify(self, frame, face):
        """Return the best matching name, or None if unknown."""
        self.reload_if_changed()
        v = self.embed(frame, face)
        best_name, best = None, THRESHOLD
        for name, vectors in self.db.items():
            score = float(np.max(np.array(vectors) @ v))
            if score >= best:
                best_name, best = name, score
        return best_name

    def add(self, name, frame, face):
        self.db.setdefault(name, []).append(self.embed(frame, face).tolist())

    def save(self):
        tmp = DB.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.db, ensure_ascii=False), "utf-8")
        tmp.replace(DB)  # atomic: survives power loss mid-write
        self._db_stamp = self._stamp()

    def names(self):
        """Sorted list of enrolled person names."""
        return sorted(self.db.keys())

    def detail(self):
        """List of {name, photos, has_voice} for each enrolled person."""
        sounds = BASE / "sounds"
        out = []
        for name in self.names():
            v = self.db.get(name, [])
            out.append({
                "name": name,
                "photos": len(v),
                "has_voice": (sounds / f"name_{name}.wav").exists(),
            })
        return out

    def delete(self, name):
        """Remove a person and their photos/voice; return True if removed."""
        removed = self.db.pop(name, None) is not None
        folder = BASE / "faces" / name
        if folder.exists():
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
        voice = BASE / "sounds" / f"name_{name}.wav"
        if voice.exists():
            voice.unlink(missing_ok=True)
        if removed:
            self.save()
        return removed

    def rename(self, old_name, new_name):
        """Rename an enrolled person (db key + face folder + voice file)."""
        if old_name not in self.db:
            return False
        if new_name in self.db and new_name != old_name:
            return False
        self.db[new_name] = self.db.pop(old_name)
        folder = BASE / "faces" / old_name
        if folder.exists():
            folder.rename(BASE / "faces" / new_name)
        voice = BASE / "sounds" / f"name_{old_name}.wav"
        if voice.exists():
            voice.rename(BASE / "sounds" / f"name_{new_name}.wav")
        self.save()
        return True


    def rebuild_person(self, name):
        """Re-embed one person's vectors from their current photos on disk.

        Call after adding/deleting a photo file so faces.json stays in sync
        with faces/<name>/. A person with no usable photos is forgotten.
        Returns the number of embeddings now stored for the person.
        """
        folder = BASE / "faces" / name
        vecs = []
        if folder.exists():
            det = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.8)
            for path in sorted(folder.glob("*.jpg")):
                img = cv2.imread(str(path))
                if img is None:
                    continue
                scale = min(1.0, 640 / max(img.shape[:2]))
                img = cv2.resize(img, None, fx=scale, fy=scale)
                det.setInputSize((img.shape[1], img.shape[0]))
                _, faces = det.detect(img)
                if faces is None or len(faces) != 1:
                    continue
                vecs.append(self.embed(img, faces[0]).tolist())
        if vecs:
            self.db[name] = vecs
        else:
            self.db.pop(name, None)
        self.save()
        return len(vecs)


def enroll_folder(root=BASE / "faces"):
    memory = FaceMemory()
    memory.db = {}  # rebuild from photos, so deleting a folder forgets that person
    detector = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.8)
    for path in sorted(root.glob("*/*")):
        img = cv2.imread(str(path))
        if img is None:
            continue
        scale = min(1.0, 640 / max(img.shape[:2]))
        img = cv2.resize(img, None, fx=scale, fy=scale)
        detector.setInputSize((img.shape[1], img.shape[0]))
        _, faces = detector.detect(img)
        if faces is None or len(faces) != 1:
            print(f"skipped (need exactly 1 face): {path}")
            continue
        memory.add(path.parent.name, img, faces[0])
        print(f"added: {path}")
    memory.save()
    print({name: len(v) for name, v in memory.db.items()})


def capture(name, count=8):
    """Cihazın kamerasından fotoğraf çeker (önce: sudo systemctl stop emo)."""
    folder = BASE / "faces" / name
    folder.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    if not cap.isOpened():
        raise RuntimeError("kamera açılamadı")
    saved = 0
    for i in range(count):
        print(f"{i + 1}/{count}: kameraya bak, başını hafif çevir", flush=True)
        end = time.time() + 2
        while time.time() < end:
            cap.grab()
        ok, frame = cap.read()
        if ok:
            cv2.imwrite(str(folder / f"{int(time.time())}.jpg"), frame)
            saved += 1
    cap.release()
    if not saved:
        raise RuntimeError("kameradan görüntü alınamadı")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        capture(sys.argv[1])
    enroll_folder()
