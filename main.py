#!/usr/bin/env python3
"""Raspberry Pi 4: YuNet yüz algılama + duygu analizi + sesli çıktı.

Akış: her PERIOD saniyede bir her kameradan taze kare al -> yüzleri bul ->
mesafe kapısını geçen her yüzü kırp -> kişi başına tanı/duygu (EMA) ->
yeni duygu CONFIRM_N tarama üst üste çıkarsa hazır WAV dosyalarını çal.
Duygu motoru: "hsemotion" (daha doğru, hafif) veya "deepface".
Ses dosyaları gen_voices.py ile Wi-Fi üzerinden (Edge TTS) üretilir (sounds/ klasörü).
"""
import os
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import json
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from distance_config import get_max_distance_m
from face_memory import BASE, FaceMemory

# ---------------- Ayarlar ----------------
EMOTION_BACKEND = "hsemotion"   # "hsemotion" veya "deepface"
HSE_MODEL = "enet_b0_8_best_vgaf"   # alternatif: enet_b0_8_best_afew, enet_b2_8 (daha yavaş)
CAM_IDS = [0]             # ikinci kamera için [0, 1] (v4l2-ctl --list-devices ile kontrol et)
CAM_W, CAM_H = 1920, 1080
DETECT_W = 960            # algılama için küçültülmüş genişlik (hız)
PERIOD = 1.0              # saniye, döngü aralığı
SCORE_THR = 0.7           # YuNet yüz güven eşiği
EMA_ALPHA = 0.5           # 1.0 = yumuşatma yok, düşük değer = daha yavaş/kararlı
MIN_CONF = 35             # yumuşatılmış duygu olasılığı (%) bunun altı söylenmez
CONFIRM_N = 2             # aynı duygu üst üste bu kadar taramada çıkarsa onayla
CLEAR_AFTER = 8.0         # sn yüz görünmezse geçmişi sıfırla
WAKE_LEAD = 0.8           # sn, ses kartı uyansın diye baştaki hışırtı (harf yutarsa artır)
WORD_GAP = 0.15           # sn, isim ile duygu arası
SPEAK_GAP = 2.5           # iki konuşma arası minimum süre (sn)
BIAS = {}                 # duygu ağırlıkları, ör. {"neutral": 1.3, "sad": 0.8}; log'a bakıp ayarla
# Mesafe kapısı: uzaklık = FOCAL_PX * FACE_WIDTH_M / yüz_kutusu_genişliği (DETECT_W karesinde px).
# Uyguladan ayarlanır (distance.json); daha uzaktaki yüz taranmaz. Kamera değişirse FOCAL_PX'i kalibre edin.
FACE_WIDTH_M = 0.16       # ortalama yüz genişliği (m)
FOCAL_PX = 800.0          # DETECT_W genişliğindeki kare için odak uzaklığı (px, Pi kamera ~62° HFOV)

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "face_detection_yunet_2023mar.onnx")
MODEL_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
SOUND_DIR = os.path.join(HERE, "sounds")

STREAM_PORT = 8080      # Wi-Fi üzerinden canlı kamera (JPEG): /frame.jpg, /stream
STREAM_W = 960          # yayındaki kare genişliği
STREAM_DETECT_W = 640   # akış algılama genişliği
EMOTION_TR = {"happy": "Mutlu", "sad": "Üzgün", "angry": "Kızgın",
              "surprise": "Şaşkın", "fear": "Korkmuş",
              "disgust": "Tiksinmiş", "neutral": "Nötr"}

# HSEmotion 8 sınıf sırası ve bizim anahtarlarımız (Contempt kullanılmıyor)
HSE_CLASSES = ["Anger", "Contempt", "Disgust", "Fear",
               "Happiness", "Neutral", "Sadness", "Surprise"]
HSE_MAP = {"Anger": "angry", "Disgust": "disgust", "Fear": "fear",
           "Happiness": "happy", "Neutral": "neutral",
           "Sadness": "sad", "Surprise": "surprise"}

running = True
# Akış etiketleri: taranan her yüz için {box:(nx,ny,nw,nh), person, emotion, t}
_live_faces = []
_live_lock = threading.Lock()
_latest_jpeg = None
_frame_cond = threading.Condition()
_frame_seq = 0


def _set_live_faces(items):
    with _live_lock:
        _live_faces[:] = items


def _live_faces_snapshot():
    with _live_lock:
        return list(_live_faces)


face_pad = 0.05           # yüz kutusuna eklenen pay (motora göre ayarlanır)
_hse = None
DeepFace = None
memory = None


def _stop(*_):
    global running
    running = False


signal.signal(signal.SIGINT, _stop)
signal.signal(signal.SIGTERM, _stop)


def log(*a):
    print(*a, flush=True)


# ---------------- Ses ----------------
_speaker = None
_last_speak_t = 0.0
_warned_missing_wav = False


def _join_wavs(paths, out="/tmp/emo_say.wav"):
    """Sessizlikleri kırpıp tek WAV yapar (16 bit mono, aynı örnekleme hızı)."""
    parts, rate = [], None
    for p in paths:
        with wave.open(p, "rb") as w:
            r = w.getframerate()
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        if rate is None:
            rate = r
        elif r != rate and a.size:  # karışık hızlarda dosyaları ilk hıza yeniden örnekle
            a = np.interp(np.linspace(0, a.size - 1, int(a.size * rate / r)),
                          np.arange(a.size), a).astype(np.int16)
        loud = np.flatnonzero(np.abs(a.astype(np.int32)) > 150)
        if loud.size:
            pad = int(rate * 0.04)
            a = a[max(loud[0] - pad, 0):loud[-1] + pad]
        if parts:
            parts.append(np.zeros(int(rate * WORD_GAP), np.int16))
        parts.append(a)
    # tam sıfır bazı kartları uyandırmıyor: çok kısık gürültü
    lead = np.random.randint(-20, 21, int(rate * WAKE_LEAD)).astype(np.int16)
    tail = np.zeros(int(rate * 0.2), np.int16)
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.concatenate([lead, *parts, tail]).tobytes())
    return out


def _play_cmd(*keys):
    """Hazır WAV'lar varsa aplay; yoksa None (ses yok, çevrimdışı yedek yok)."""
    wavs = [os.path.join(SOUND_DIR, k + ".wav") for k in keys]
    if all(os.path.exists(w) for w in wavs):
        return ["aplay", "-q", _join_wavs(wavs)]
    return None


def speak(*keys):
    """Önceki konuşma bitmediyse veya aralık dolmadıysa konuşmaz. True: çalındı."""
    global _speaker, _last_speak_t, _warned_missing_wav
    if _speaker is not None and _speaker.poll() is None:
        return False
    if time.time() - _last_speak_t < SPEAK_GAP:
        return False
    cmd = _play_cmd(*keys)
    if cmd is None:
        if not _warned_missing_wav:
            _warned_missing_wav = True
            log(f"UYARI: ses dosyası yok {keys}; Wi-Fi ile `python gen_voices.py` çalıştırın.")
        return False
    _speaker = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    _last_speak_t = time.time()
    return True


def say_blocking(key, timeout=8):
    """Bitene kadar bekler (açılış/kapanış bildirimi için)."""
    cmd = _play_cmd(key)
    if cmd is None:
        return
    try:
        subprocess.run(cmd, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def system_stopping():
    """Sistem kapanırken True (servis sadece yeniden başlatılırken False)."""
    try:
        out = subprocess.run(["systemctl", "is-system-running"],
                             capture_output=True, text=True, timeout=3)
        return out.stdout.strip() == "stopping"
    except Exception:
        return False


# ---------------- Kamera ----------------
class Cam:
    def __init__(self, idx):
        self.idx = idx
        self._lock = threading.Lock()   # akış iş parçacığıyla paylaşılan kamera
        self.cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        # Kişi başına durum: anahtar = kayıtlı isim ya da bilinmeyen yuvası ("Bilinmiyor#0"..)
        # değer: ema, cand/cand_n (duygu onayı), name_n (isim onayı), last_spoken, last_seen, last_scan
        self.identities = {}
        self.scan_seq = 0
        self.last_face_t = 0.0

    def opened(self):
        return self.cap.isOpened()

    def frame(self):
        """Tamponlanmış eski kareleri atıp taze kare döndürür."""
        with self._lock:
            for _ in range(4):
                self.cap.grab()
            ok, f = self.cap.retrieve()
        return f if ok else None

    def reset(self):
        self.identities = {}
        self.scan_seq = 0

    def release(self):
        self.cap.release()


# ---------------- Duygu motoru ----------------
def init_emotion():
    """Motoru yükler ve ısındırır. hsemotion yüklenemezse DeepFace'e döner."""
    global EMOTION_BACKEND, _hse, DeepFace, face_pad
    if EMOTION_BACKEND == "hsemotion":
        try:
            from hsemotion_onnx.facial_emotions import HSEmotionRecognizer
            _hse = HSEmotionRecognizer(model_name=HSE_MODEL)
            _hse.predict_emotions(np.zeros((224, 224, 3), np.uint8), logits=False)
            face_pad = 0.12
            log(f"Duygu motoru: HSEmotion ({HSE_MODEL})")
            return
        except Exception as e:
            log(f"HSEmotion yüklenemedi ({e}); DeepFace'e dönülüyor")
            EMOTION_BACKEND = "deepface"
    try:
        from deepface import DeepFace as _DF
    except Exception as e:
        raise RuntimeError(
            "duygu motoru yok: hsemotion yüklenemedi ve deepface kurulu değil "
            "(pip install -r requirements-deepface.txt)") from e
    DeepFace = _DF
    DeepFace.analyze(np.zeros((224, 224, 3), np.uint8), actions=["emotion"],
                     detector_backend="skip", enforce_detection=False,
                     silent=True)
    face_pad = 0.05
    log("Duygu motoru: DeepFace")


def emotion_probs(crop):
    """Duygu olasılıkları (%), 7 anahtar: happy, sad, angry, ..."""
    if EMOTION_BACKEND == "hsemotion":
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        _, scores = _hse.predict_emotions(rgb, logits=False)
        s = np.asarray(scores, dtype=np.float64).ravel()
        if len(s) != len(HSE_CLASSES):
            raise ValueError(f"beklenmeyen çıktı boyutu: {len(s)}")
        if s.min() < 0 or abs(s.sum() - 1.0) > 0.05:   # logit geldiyse softmax
            e = np.exp(s - s.max())
            s = e / e.sum()
        probs = {HSE_MAP[c]: float(v) for c, v in zip(HSE_CLASSES, s)
                 if c in HSE_MAP}
    else:
        r = DeepFace.analyze(crop, actions=["emotion"],
                             detector_backend="skip",
                             enforce_detection=False, silent=True)
        if isinstance(r, list):
            r = r[0]
        probs = {k: float(v) / 100.0 for k, v in r["emotion"].items()}

    for k, w in BIAS.items():
        if k in probs:
            probs[k] *= w
    tot = sum(probs.values()) or 1.0
    return {k: v * 100.0 / tot for k, v in probs.items()}


# ---------------- Algılama + analiz ----------------
def estimate_distance_m(face_w_det):
    """Yüz kutusu genişliğinden (DETECT_W karesinde px) yaklaşık uzaklık (m)."""
    if face_w_det <= 0:
        return float("inf")
    return FOCAL_PX * FACE_WIDTH_M / face_w_det


def find_faces(det, frame):
    """Tüm yüzler: crop, YuNet satırı, normalize kutu, algılama genişliği/alanı içeren dict listesi."""
    h, w = frame.shape[:2]
    s = DETECT_W / w if w > DETECT_W else 1.0
    small = cv2.resize(frame, (int(w * s), int(h * s))) if s < 1.0 else frame
    det.setInputSize((small.shape[1], small.shape[0]))
    _, faces = det.detect(small)
    if faces is None:
        return [], small
    out = []
    for f in faces:
        x, y, bw, bh = f[:4] / s
        px, py = bw * face_pad, bh * face_pad
        x0, y0 = int(max(x - px, 0)), int(max(y - py, 0))
        x1, y1 = int(min(x + bw + px, w)), int(min(y + bh + py, h))
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0 or crop.shape[0] < 20 or crop.shape[1] < 20:
            continue
        out.append({"crop": crop, "row": f,
                    "box_norm": (x / w, y / h, bw / w, bh / h),
                    "w_det": float(f[2]), "area_det": float(f[2] * f[3])})
    return out, small


def _identity(cam, key):
    return cam.identities.setdefault(key, {
        "ema": None, "cand": None, "cand_n": 0, "name_n": 0,
        "last_spoken": None, "last_seen": 0.0, "last_scan": -1})


def handle_cam(cam, det):
    frame = cam.frame()
    if frame is None:
        return
    now = time.time()
    cam.scan_seq += 1
    # kişi başına süre dolumu: CLEAR_AFTER boyunca görülmeyen ismin/yuvanın durumu silinir
    for key in [k for k, v in cam.identities.items()
                if v["last_seen"] and now - v["last_seen"] > CLEAR_AFTER]:
        del cam.identities[key]

    found, small = find_faces(det, frame)
    if not found:
        _set_live_faces([])
        return
    cam.last_face_t = now

    # mesafe kapısı: uzaklıktan daha uzaktaki yüz taranmaz (sayı sınırı yok, hepsi taranır)
    max_d = get_max_distance_m()
    gated = []
    for f in found:
        f["dist_m"] = estimate_distance_m(f["w_det"])
        if f["dist_m"] <= max_d:
            gated.append(f)
    if not gated:
        _set_live_faces([])
        return

    gated.sort(key=lambda f: f["box_norm"][0])   # soldan sağa
    for f in gated:
        f["name"] = memory.identify(small, f["row"])

    # aynı taramada aynı isim: yalnızca en büyüğü ismi taşır, diğerleri bilinmeyene düşer
    by_name = {}
    for f in gated:
        if f["name"]:
            by_name.setdefault(f["name"], []).append(f)
    for group in by_name.values():
        if len(group) > 1:
            winner = max(group, key=lambda f: f["area_det"])
            for f in group:
                if f is not winner:
                    f["name"] = None

    # bilinmeyenler soldan sağa yuva anahtarına bağlanır (durum isme göre değil, yuvaya göre)
    slot = 0
    for f in gated:
        if f["name"]:
            f["key"] = f["name"]
        else:
            f["key"] = f"Bilinmiyor#{slot}"
            slot += 1

    live, pending = [], []
    for f in gated:
        st = _identity(cam, f["key"])
        if f["name"]:
            st["name_n"] = st["name_n"] + 1 if st["last_scan"] == cam.scan_seq - 1 else 1
        st["last_seen"], st["last_scan"] = now, cam.scan_seq
        name_confirmed = bool(f["name"]) and st["name_n"] >= CONFIRM_N

        try:
            probs = emotion_probs(f["crop"])
        except Exception as e:
            log(f"cam{cam.idx} analiz hatası: {e}")
            continue

        # zamanla yumuşat: tek karedeki titreşimi azaltır (kişi başına EMA)
        if st["ema"] is None:
            st["ema"] = dict(probs)
        else:
            for k, v in probs.items():
                st["ema"][k] = EMA_ALPHA * v + (1 - EMA_ALPHA) * st["ema"][k]

        raw = max(probs, key=probs.get)
        top = max(st["ema"], key=st["ema"].get)
        conf = st["ema"][top]
        log(f"cam{cam.idx}: {f['key']} {f['dist_m']:.1f}m ham={raw} {probs[raw]:.0f}% | yumuşak={top} {conf:.0f}%")
        live.append({"box": f["box_norm"],
                     "person": f["name"] if name_confirmed else None,
                     "emotion": top, "t": now})

        if conf < MIN_CONF:
            st["cand"], st["cand_n"] = None, 0
            continue
        if top == st["cand"]:
            st["cand_n"] += 1
        else:
            st["cand"], st["cand_n"] = top, 1

        # bu kişi için değiştiyse söyleme adayına ekle (tümü tek seferde söylenir)
        said = (f["name"] if name_confirmed else None, top)
        if st["cand_n"] >= CONFIRM_N and said != st["last_spoken"]:
            keys = []
            if name_confirmed:
                if os.path.exists(os.path.join(SOUND_DIR, "name_" + f["name"] + ".wav")):
                    keys.append("name_" + f["name"])
            elif os.path.exists(os.path.join(SOUND_DIR, "bilinmiyor.wav")):
                keys.append("bilinmiyor")
            keys.append(top)
            pending.append((st, said, keys))

    _set_live_faces(live)
    if pending:
        keys = [k for _, _, ks in pending for k in ks]
        if speak(*keys):
            for st, said, _ in pending:
                st["last_spoken"] = said


# ---------------- Canlı kamera akışı (Wi-Fi) ----------------
def _publish(jpeg):
    global _latest_jpeg, _frame_seq
    with _frame_cond:
        _latest_jpeg = jpeg
        _frame_seq += 1
        _frame_cond.notify_all()


def _draw_label(img, text, x, y):
    """Kutunun üstüne siyah zeminli etiket yazar (Türkçe için PIL varsa onu kullanır)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil)
        font = None
        for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            if os.path.exists(fp):
                font = ImageFont.truetype(fp, 26)
                break
        if font is None:
            font = ImageFont.load_default()
        tw = d.textlength(text, font=font)
        y0 = y - 34 if y >= 40 else y + 2   # üste yakınsa kutunun içine çiz
        d.rectangle([x, y0, x + tw + 12, y0 + 34], fill=(0, 0, 0))
        d.text((x + 6, y0 + 4), text, font=font, fill=(255, 255, 255))
        return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
    except Exception:
        folded = text.encode("ascii", "replace").decode("ascii").replace("?", "")
        ty = y - 8 if y >= 28 else y + 24
        cv2.putText(img, folded, (x, ty), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 200, 0), 2)
        return img


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x0, y0 = max(ax, bx), max(ay, by)
    x1, y1 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _stream_loop(cam):
    """Yalnızca algılama yapan hafif döngü: kutular + son tanı/duygu etiketi basar."""
    try:
        det = cv2.FaceDetectorYN.create(MODEL, "", (STREAM_DETECT_W, 360), SCORE_THR)
    except Exception as e:
        log(f"Akış başlatılamadı: {e}")
        return
    while running:
        t0 = time.time()
        frame = cam.frame()
        if frame is None:
            time.sleep(0.05)
            continue
        h, w = frame.shape[:2]
        s = STREAM_DETECT_W / w
        small = cv2.resize(frame, (STREAM_DETECT_W, int(h * s)))
        det.setInputSize((small.shape[1], small.shape[0]))
        _, faces = det.detect(small)
        out = cv2.resize(frame, (STREAM_W, int(h * STREAM_W / w)))
        k = STREAM_W / small.shape[1]
        if faces is not None and len(faces):
            boxes = [(int(f[0] * k), int(f[1] * k), int(f[2] * k), int(f[3] * k))
                     for f in faces]
            oh, ow = out.shape[:2]
            live = [it for it in _live_faces_snapshot() if time.time() - it["t"] < 5]
            # akış kutularını son tarama etiketleriyle IoU ile eşle (bire bir, en iyi eşleşme önce)
            pairs = []
            for bi, b in enumerate(boxes):
                bn = (b[0] / ow, b[1] / oh, b[2] / ow, b[3] / oh)
                for li, it in enumerate(live):
                    v = _iou(bn, it["box"])
                    if v >= 0.3:
                        pairs.append((v, bi, li))
            pairs.sort(reverse=True)
            matched, used = {}, set()
            for _, bi, li in pairs:
                if bi not in matched and li not in used:
                    matched[bi] = live[li]
                    used.add(li)
            for bi, (x, y, bw, bh) in enumerate(boxes):
                col = (0, 200, 0) if bi in matched else (0, 180, 180)
                cv2.rectangle(out, (x, y), (x + bw, y + bh), col, 3 if bi in matched else 2)
            for bi in sorted(matched, key=lambda i: boxes[i][0]):
                it = matched[bi]
                label = f"{it['person'] or 'Bilinmiyor'}, {EMOTION_TR.get(it['emotion'], it['emotion'])}"
                out = _draw_label(out, label, boxes[bi][0], boxes[bi][1])
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 65])
        if ok:
            _publish(buf.tobytes())
        time.sleep(max(0.0, 0.1 - (time.time() - t0)))


def _photo_path(name, filename=None):
    """faces/<name>[/<file>] yolunu çözer; dizin dışına taşmayı yasaklar."""
    faces = (BASE / "faces").resolve()
    folder = (faces / name).resolve()
    if not folder.is_relative_to(faces):
        return None
    if filename is None:
        return folder
    path = (folder / filename).resolve()
    return path if path.is_relative_to(folder) else None


class _StreamHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _face_parts(self):
        parts = [urllib.parse.unquote(p) for p in
                 urllib.parse.urlparse(self.path).path.split("/") if p]
        return parts[1:] if parts and parts[0] == "faces" else None

    def do_DELETE(self):
        parts = self._face_parts()
        if not parts or len(parts) != 2:
            return self._send_json({"error": "not found"}, 404)
        name, filename = parts
        path = _photo_path(name, filename)
        if path is None or not filename.endswith(".jpg") or not path.is_file():
            return self._send_json({"error": "not found"}, 404)
        path.unlink()
        n = memory.rebuild_person(name) if memory is not None else -1
        log(f"Fotoğraf silindi: {name}/{filename} (kalan: {n})")
        self._send_json({"photos": n, "exists": memory is not None and name in memory.db})

    def do_GET(self):
        face_parts = self._face_parts()
        if face_parts is not None:
            if len(face_parts) == 1:
                folder = _photo_path(face_parts[0])
                if folder is None or not folder.is_dir():
                    return self._send_json({"error": "not found"}, 404)
                files = sorted(p.name for p in folder.glob("*.jpg"))
                return self._send_json(files)
            if len(face_parts) == 2:
                name, filename = face_parts
                path = _photo_path(name, filename)
                if path is None or not filename.endswith(".jpg") or not path.is_file():
                    return self._send_json({"error": "not found"}, 404)
                data = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            return self._send_json({"error": "not found"}, 404)
        if self.path in ("/frame.jpg", "/frame"):
            with _frame_cond:
                jpeg = _latest_jpeg
            if not jpeg:
                self.send_response(503); self.end_headers(); return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpeg)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(jpeg)
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type",
                             "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            sent = -1
            try:
                while running:
                    with _frame_cond:
                        _frame_cond.wait_for(lambda: _frame_seq != sent, timeout=5)
                        jpeg, seq = _latest_jpeg, _frame_seq
                    if not jpeg or seq == sent:
                        continue
                    sent = seq
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n"
                                     b"Content-Length: " + str(len(jpeg)).encode()
                                     + b"\r\n\r\n" + jpeg + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            body = (b"<!doctype html><title>Sosyal Gozluk kamera</title>"
                    b"<img src=/stream style='width:100%;background:#000'>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


def _serve_stream(cam):
    threading.Thread(target=_stream_loop, args=(cam,), daemon=True).start()
    try:
        ThreadingHTTPServer(("0.0.0.0", STREAM_PORT), _StreamHandler).serve_forever()
    except Exception as e:
        log(f"Kamera ağ sunucusu başlatılamadı: {e}")


# ---------------- Ana ----------------
def main():
    if not os.path.exists(MODEL):
        log("YuNet modeli indiriliyor...")
        urllib.request.urlretrieve(MODEL_URL, MODEL)

    if not os.path.isdir(SOUND_DIR):
        log("UYARI: sounds/ klasörü yok, ses çalınmayacak. "
            "Wi-Fi ile: python gen_voices.py")

    det = cv2.FaceDetectorYN.create(MODEL, "", (DETECT_W, 540), SCORE_THR)

    cams = [Cam(i) for i in CAM_IDS]
    cams = [c for c in cams if c.opened()]
    if not cams:
        log("Hiç kamera açılamadı. CAM_IDS değerlerini kontrol et.")
        sys.exit(1)
    log(f"Açılan kameralar: {[c.idx for c in cams]}")

    log("Duygu motoru yükleniyor...")
    init_emotion()
    global memory
    memory = FaceMemory()
    log(f"Tanınan kişiler: {list(memory.db)}")
    threading.Thread(target=_serve_stream, args=(cams[0],), daemon=True).start()
    log(f"Kamera akışı: http://<pi-ip>:{STREAM_PORT}/stream")
    log("Hazır.")
    say_blocking("hazir")

    try:
        while running:
            t0 = time.time()
            for cam in cams:
                handle_cam(cam, det)
            time.sleep(max(0.0, PERIOD - (time.time() - t0)))
    finally:
        for c in cams:
            c.release()
        log("Kapatıldı.")
        if system_stopping():
            say_blocking("kapaniyor")


if __name__ == "__main__":
    main()
