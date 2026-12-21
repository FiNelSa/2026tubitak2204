# Yüz ifadesi tanıma (Raspberry Pi 4)

Kameradan yüz bulur (YuNet), duygusunu tahmin eder (HSEmotion veya DeepFace) ve kulaklıktan Türkçe söyler.

## İlk kurulum (Pi'de)
```bash
git clone https://github.com/KULLANICI/REPO.git ~/app
cd ~/app
source ~/emo/bin/activate
python gen_voices.py          # sounds/ klasörünü üretir
sudo cp emo.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now emo
```

## Güncelleme
```bash
bash ~/app/update.sh
# veya bilgisayardan:
ssh pi@emo.local "bash ~/app/update.sh"
```

## Dosyalar
- `main.py` ana program, `gen_voices.py` ses dosyası üretici
- `face_memory.py` yüz tanıma belleği (SFace embedding + faces.json)
- `face_mgmt.py` uzaktan yüz yönetimi (ekle/sil/değiştir/yeniden eğit/ses)
- `bt_server.py` Bluetooth RFCOMM sunucu (Android app ile iletişim)
- `emo.service` systemd servisi, `update.sh` GitHub'dan çekip yeniden başlatır
- `sounds/`, `voices/`, `*.onnx` repoda yok, Pi'de üretilir/indirilir
- `android/` Kotlin Android uygulaması (Bluetooth üzerinden yüz yönetimi)

## Bluetooth üzerinden kayıtlı yüzleri yönetmek (Android app)

Pi 4'(de) yerleşik Bluetooth 5.0 vardır. Bağlantı **Bluetooth Classic (RFCOMM/SPP)** üzerindedir: kısa menzil, tek cihaz, güvenlik gereksinimi düşük, çevrimdışı.

### Pi tarafı kurulumu
```bash
sudo apt install bluetooth bluez libbluetooth-dev python3-dev piper
sudo systemctl enable --now bluetooth

# pybluez2 = bakımlı PyBluez çatalı; API aynı (import bluetooth).
# Eski "pybluez" Python 3.11+ ile KURULMAZ (use_2to3 kaldırıldı) — onu kullanma.
/home/pi/emo/bin/pip install pybluez2 edge-tts

# Pi'yi keşfedilebilir ve eşleştilebilir yap:
bluetoothctl
  power on
  discoverable on
  pairable on
  agent on
  default-agent
```
Telefonla Pi'yi eşleştir (pair). Ardından sunucuyu çalıştır:
```bash
python3 bt_server.py
```
Sunucu "EmoFace" olarak reklam yapar ve RFCOMM kanalını yazdırır. Android app bu servise bağlanır.

`pybluez2` kaynaktan derlenir (hazır wheel yok). Derleme hata verirse:
```bash
# 1) Başlıklar eksik olabilir
sudo apt install python3-dev libbluetooth-dev
# 2) İzolasyonu kapatıp tekrar dene
/home/pi/emo/bin/pip install --no-build-isolation pybluez2
# 3) Python 3.12+ ise pybluez2 derlenmez: venv'i 3.11 ile kur
python3.11 -m venv /home/pi/emo
```
Kurulumu doğrula:
```bash
/home/pi/emo/bin/python -c "import bluetooth; print(bluetooth.__file__)"
```

### Komut protokolü (satır bazlı, RFCOMM)
`LIST` · `ENROLL <isim>` · `RENAME <eski> <yeni>` · `DELETE <isim>` · `RETRAIN` · `VOICE <isim>` · `STATUS` · `ROLLBACK [yedek]` · `QUIT`
Yanıt: `OK <veri>` veya `ERR <mesaj>`.

### Android app (`android/`)
Kotlin, tek `MainActivity`. Bağlı olduğunda:
- yüz listesi (LIST), yenileme
- yeni yüz ekle (ENROLL — Pi kamerasıyla fotoğraf çekilir, SFace embedding'e dönüştürülür, `faces.json` güncellenir)
- yeniden adlandır (RENAME), sil (DELETE)
- yeniden eğit (RETRAIN — emo servisi yeniden başlatılır, yeni yüz algılanmaya başlar)
- offline Türkçe ses oluştur (VOICE — Piper, internet gerektirmez)
- son yedeğe geri al (ROLLBACK)

Her işlemden önce `faces.json` (ve `faces/`) `backups/` klasörüne yedeklenir; hata olursa `ROLLBACK` ile geri dönebilirsiniz.

### Kamera çakışması
`main.py` (emo) kamera açtığı sürece `ENROLL` kamera erişimi gerekir; işlem sırasında emo servisi durdurulur ve işlem bitince yeniden başlatılır (sizin "kendi kendini yeniden başlattığı" davranışla uyumlu).

### Çevrimdışı Türkçe ses
Yeni bir isim eklendiğinde `sounds/<isim>.wav` **Piper** (`tr_TR-dfki-medium`) ile çevrimdışı üretilir. `edge-tts` (internet gerektiren) kullanılmaz. `sounds/` zaten `.gitignore`'da.

### APK derleme
Android SDK gerekli. `android/` klasörü bir Gradle projesidir:
```bash
cd android
./gradlew assembleDebug
```
İlk kurulumda `local.properties` (sdk.dir) gerekebilir. Cihazda Bluetooth izni (`BLUETOOTH_CONNECT`) istenir.
