#!/usr/bin/env python3
"""Türkçe ses dosyalarını çevrimiçi (Microsoft Edge nöral sesi) üretir.

Kullanım (Pi'de, venv aktifken):  python gen_voices.py
Çıktı: sounds/*.wav  (main.py bunları aplay ile çalar)

Ses üretimi Wi-Fi/internet GEREKTİRİR (edge-tts çevrimiçi çalışır);
bağlantı yoksa hiç dosya üretilmeden hata verilir. Kurulum:
pip install edge-tts  (ayrıca ffmpeg gerekir)
Kendi sesini kullanmak istersen sounds/ klasörüne aynı adlarla WAV koyman yeter.
"""
import array
import asyncio
import os
import socket
import subprocess
import sys
import wave

EDGE_VOICE = "tr-TR-EmelNeural"      # alternatif erkek ses: tr-TR-AhmetNeural
EDGE_RATE = "-20%"                   # konuşma hızı: 0% normal, -30% daha yavaş, +10% daha hızlı
ONLINE_HOST = "speech.platform.bing.com"  # edge-tts uc noktasi; Wi-Fi kontrolu bununla yapilir
LEAD_SILENCE = 0.4        # sn, USB ses kartı uyanırken ilk sesi yutmasın
VOLUME = 0.6              # 0-1 arası, kulak içi için kısık tut

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "sounds")

# Telaffuz kötü çıkarsa metni değiştir
PHRASES = {
    "happy": "mutlu", "sad": "üzgün", "angry": "kızgın",
    "surprise": "şaşkın", "fear": "korkmuş",
    "disgust": "tiksinmiş", "neutral": "normal",
    "hazir": "Hazır", "kapaniyor": "Kapanıyor", "bilinmiyor": "Bilinmiyor",
}


def _require_online():
    """Wi-Fi/internet yoksa ses uretilmez: uc noktaya TCP ile erisimi zorlar."""
    try:
        with socket.create_connection((ONLINE_HOST, 443), timeout=5):
            pass
    except OSError as e:
        raise RuntimeError(
            "Wi-Fi baglantisi gerekli: ses uretimi icin internete "
            f"ulasılamıyor ({e})") from e


def synth_edge(text, wav_path):
    _require_online()
    try:
        import edge_tts
    except ImportError as e:
        raise RuntimeError(
            "edge-tts kurulu değil: `pip install edge-tts` calistirin "
            f"(ve bagimliliklariyla: pip install -r requirements.txt): {e}") from e
    mp3 = wav_path + ".mp3"
    asyncio.run(edge_tts.Communicate(text, EDGE_VOICE, rate=EDGE_RATE).save(mp3))
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3,
                        "-ar", "24000", "-ac", "1", wav_path],
                       capture_output=True)
    os.remove(mp3)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-400:])


def post_process(path):
    with wave.open(path, "rb") as w:
        params = w.getparams()
        frames = w.readframes(w.getnframes())
    if params.sampwidth != 2:
        raise RuntimeError(f"desteklenmeyen wav ornek genisligi: {params.sampwidth}")
    samples = array.array("h")
    samples.frombytes(frames)
    frames = array.array(
        "h", (max(-32768, min(32767, int(s * VOLUME))) for s in samples)).tobytes()
    silence = b"\x00" * (int(params.framerate * LEAD_SILENCE)
                         * params.sampwidth * params.nchannels)
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(silence + frames)


def synth_single(name):
    """Synthesize one `sounds/name_<name>.wav` online (Wi-Fi gerekir)."""
    path = os.path.join(OUT_DIR, f"name_{name}.wav")
    os.makedirs(OUT_DIR, exist_ok=True)
    synth_edge(name, path)
    post_process(path)
    return path


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        _require_online()
    except RuntimeError as e:
        print(f"HATA: {e}")
        sys.exit(1)
    faces = os.path.join(HERE, "faces")
    names = os.listdir(faces) if os.path.isdir(faces) else []
    phrases = {**PHRASES, **{"name_" + n: n for n in names}}
    for key, text in phrases.items():
        path = os.path.join(OUT_DIR, key + ".wav")
        try:
            synth_edge(text, path)
            post_process(path)
        except Exception as e:
            print(f"HATA ({key}): {e}")
            sys.exit(1)
        print(f"ok: {key} -> {text}", flush=True)
    print("Bitti. Dene: aplay -q sounds/neutral.wav")


if __name__ == "__main__":
    main()
