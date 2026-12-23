#!/usr/bin/env python3
"""Raspberry Pi 4: YuNet yüz algılama + duygu analizi + sesli çıktı.

Akış: her PERIOD saniyede bir her kameradan taze kare al -> yüz bul ->
en büyük yüzü kırp -> duygu olasılıkları -> zamanla yumuşat (EMA) ->
yeni duygu CONFIRM_N tarama üst üste çıkarsa hazır WAV dosyasını çal.
Duygu motoru: "hsemotion" (daha doğru, hafif) veya "deepface".
Ses dosyaları gen_voices.py ile Wi-Fi üzerinden (Edge TTS) üretilir (sounds/ klasörü).
"""
import os
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import signal
import subprocess
import sys
import time
import urllib.request
import wave

import cv2
import numpy as np

from face_memory import FaceMemory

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

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "face_detection_yunet_2023mar.onnx")
MODEL_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
SOUND_DIR = os.path.join(HERE, "sounds")

# HSEmotion 8 sınıf sırası ve bizim anahtarlarımız (Contempt kullanılmıyor)
HSE_CLASSES = ["Anger", "Contempt", "Disgust", "Fear",
               "Happiness", "Neutral", "Sadness", "Surprise"]
HSE_MAP = {"Anger": "angry", "Disgust": "disgust", "Fear": "fear",
           "Happiness": "happy", "Neutral": "neutral",
           "Sadness": "sad", "Surprise": "surprise"}

running = True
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
        self.cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.ema = None           # yumuşatılmış duygu olasılıkları
        self.cand = None          # aday duygu
        self.cand_n = 0           # aday üst üste kaç tarama
        self.last_spoken = None
        self.last_face_t = 0.0
        self.person = None        # onaylanmış isim
        self.name_cand = None
        self.name_n = 0

    def opened(self):
        return self.cap.isOpened()

    def frame(self):
        """Tamponlanmış eski kareleri atıp taze kare döndürür."""
        for _ in range(4):
            self.cap.grab()
        ok, f = self.cap.retrieve()
        return f if ok else None

    def reset(self):
        self.ema = None
        self.cand = None
        self.cand_n = 0
        self.last_spoken = None
        self.person = None
        self.name_cand = None
        self.name_n = 0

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
def find_face(det, frame):
    """En büyük yüzün (kırpılmış görüntü, küçük kare, YuNet satırı) döndürür, yoksa None."""
    h, w = frame.shape[:2]
    s = DETECT_W / w if w > DETECT_W else 1.0
    small = cv2.resize(frame, (int(w * s), int(h * s))) if s < 1.0 else frame
    det.setInputSize((small.shape[1], small.shape[0]))
    _, faces = det.detect(small)
    if faces is None:
        return None
    f = max(faces, key=lambda r: r[2] * r[3])
    x, y, bw, bh = f[:4] / s
    px, py = bw * face_pad, bh * face_pad
    x0, y0 = int(max(x - px, 0)), int(max(y - py, 0))
    x1, y1 = int(min(x + bw + px, w)), int(min(y + bh + py, h))
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0 or crop.shape[0] < 20 or crop.shape[1] < 20:
        return None
    return crop, small, f


def handle_cam(cam, det):
    frame = cam.frame()
    if frame is None:
        return
    found = find_face(det, frame)
    now = time.time()

    if found is None:
        if now - cam.last_face_t > CLEAR_AFTER:
            cam.reset()
        return
    cam.last_face_t = now
    crop, small, face = found

    # kişiyi tanı: aynı sonuç CONFIRM_N kez üst üste gelirse kabul et
    name = memory.identify(small, face)
    if name == cam.name_cand:
        cam.name_n += 1
    else:
        cam.name_cand, cam.name_n = name, 1
    if cam.name_n >= CONFIRM_N and name != cam.person:
        cam.person = name
        cam.ema = None            # yeni kişi: eski duygu geçmişini karıştırma

    try:
        probs = emotion_probs(crop)
    except Exception as e:
        log(f"cam{cam.idx} analiz hatası: {e}")
        return

    # zamanla yumuşat: tek karedeki titreşimi azaltır
    if cam.ema is None:
        cam.ema = dict(probs)
    else:
        for k, v in probs.items():
            cam.ema[k] = EMA_ALPHA * v + (1 - EMA_ALPHA) * cam.ema[k]

    raw = max(probs, key=probs.get)
    top = max(cam.ema, key=cam.ema.get)
    conf = cam.ema[top]
    log(f"cam{cam.idx}: ham={raw} {probs[raw]:.0f}% | yumuşak={top} {conf:.0f}%")

    if conf < MIN_CONF:
        cam.cand, cam.cand_n = None, 0
        return

    if top == cam.cand:
        cam.cand_n += 1
    else:
        cam.cand, cam.cand_n = top, 1

    # ifade değiştiyse (son söylenenden farklı ve onaylandıysa) söyle
    said = (cam.person, top)
    if cam.cand_n >= CONFIRM_N and said != cam.last_spoken:
        keys = ["name_" + cam.person, top] if cam.person else [top]
        if speak(*keys):
            cam.last_spoken = said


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
