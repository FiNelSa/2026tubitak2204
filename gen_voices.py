#!/usr/bin/env python3
"""Türkçe ses dosyalarını bir kez üretir (internet gerekir, sadece üretirken).

Kullanım (Pi'de, venv aktifken):  python gen_voices.py
Çıktı: sounds/*.wav  (main.py bunları aplay ile çalar)

ENGINE:
  "edge"  -> Microsoft Edge nöral Türkçe sesi (edge-tts + ffmpeg), en doğalı
  "piper" -> Piper offline ses (daha robotik)
Kendi sesini kullanmak istersen sounds/ klasörüne aynı adlarla WAV koyman yeter.
"""
import asyncio
import audioop
import os
import subprocess
import sys
import wave

ENGINE = "piper"  # offline varsayılan; "edge" için: pip install edge-tts
EDGE_VOICE = "tr-TR-EmelNeural"      # alternatif erkek ses: tr-TR-AhmetNeural
EDGE_RATE = "-20%"                   # konuşma hızı: 0% normal, -30% daha yavaş, +10% daha hızlı
PIPER_VOICE = "tr_TR-dfki-medium"
LEAD_SILENCE = 0.4        # sn, USB ses kartı uyanırken ilk sesi yutmasın
VOLUME = 0.6              # 0-1 arası, kulak içi için kısık tut

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "sounds")
VOICE_DIR = os.path.join(HERE, "voices")

# Telaffuz kötü çıkarsa metni değiştir
PHRASES = {
    "happy": "mutlu", "sad": "üzgün", "angry": "kızgın",
    "surprise": "şaşkın", "fear": "korkmuş",
    "disgust": "tiksinmiş", "neutral": "normal",
    "hazir": "Hazır", "kapaniyor": "Kapanıyor",
}


def synth_edge(text, wav_path):
    import edge_tts
    mp3 = wav_path + ".mp3"
    asyncio.run(edge_tts.Communicate(text, EDGE_VOICE, rate=EDGE_RATE).save(mp3))
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3,
                        "-ar", "24000", "-ac", "1", wav_path],
                       capture_output=True)
    os.remove(mp3)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-400:])


def synth_piper(text, wav_path):
    cmd = [sys.executable, "-m", "piper", "-m", PIPER_VOICE,
           "--data-dir", VOICE_DIR, "-f", wav_path]
    r = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True)
    if r.returncode != 0:
        subprocess.run([sys.executable, "-m", "piper.download_voices",
                        PIPER_VOICE, "--data-dir", VOICE_DIR])
        r = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace")[-400:])


def post_process(path):
    with wave.open(path, "rb") as w:
        params = w.getparams()
        frames = w.readframes(w.getnframes())
    frames = audioop.mul(frames, params.sampwidth, VOLUME)
    silence = b"\x00" * (int(params.framerate * LEAD_SILENCE)
                         * params.sampwidth * params.nchannels)
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(silence + frames)


def synth_single(name, engine="piper"):
    """Synthesize one `name_<name>.wav` offline. Default piper = no internet."""
    path = os.path.join(OUT_DIR, f"{name}.wav")
    if engine == "piper":
        synth_piper(name, path)
    else:
        synth_edge(name, path)
    post_process(path)
    return path


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(VOICE_DIR, exist_ok=True)
    synth = synth_edge if ENGINE == "edge" else synth_piper
    faces = os.path.join(HERE, "faces")
    names = os.listdir(faces) if os.path.isdir(faces) else []
    phrases = {**PHRASES, **{"name_" + n: n for n in names}}
    for key, text in phrases.items():
        path = os.path.join(OUT_DIR, key + ".wav")
        try:
            synth(text, path)   # synth_single() already post-processes
        except Exception as e:
            print(f"HATA ({key}): {e}")
            sys.exit(1)
        print(f"ok: {key} -> {text}", flush=True)
    print("Bitti. Dene: aplay -q sounds/neutral.wav")


if __name__ == "__main__":
    main()
