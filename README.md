# Yüz ifadesi tanıma (Raspberry Pi 4)

Kameradan yüz bulur (YuNet), duygusunu tahmin eder (HSEmotion veya DeepFace) ve kulaklıktan Türkçe söyler.

## İlk kurulum (Pi'de)
```bash
git clone https://github.com/FiNelSa/2026tubitak2204.git ~/app
cd ~/app
source ~/emo/bin/activate
pip install -r requirements.txt   # edge-tts vb. (tüm bağımlılıklarıyla kur)
python gen_voices.py          # sounds/ klasörünü üretir (Wi-Fi gerekir)
sudo cp emo.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now emo
```

## Güncelleme ve sürüm seçimi
Pi'de iki sürümden biri çalışır: bu repodaki **Python** ya da [2026tubitak2204R](https://github.com/FiNelSa/2026tubitak2204R) reposundaki **Rust**. İkisi de aynı yüzleri, sesleri ve ayarları kullanır.
```bash
bash ~/app/update.sh           # sorar
bash ~/app/update.sh rust      # Rust sürümünü kur/güncelle ve başlat
bash ~/app/update.sh python    # Python sürümünü güncelle ve başlat
# bilgisayardan (sürüm yazılmazsa şu an kullanılan güncellenir):
ssh pi@emo.local "bash ~/app/update.sh rust"
```

## Dosyalar
- `main.py` ana program, `gen_voices.py` ses dosyası üretici (Wi-Fi ile, Edge TTS)
- `face_memory.py` yüz tanıma belleği (SFace embedding + faces.json)
- `face_mgmt.py` uzaktan yüz yönetimi (ekle/sil/değiştir/yeniden eğit/ses)
- `bt_server.py` Bluetooth RFCOMM sunucu (Android app ile iletişim)
- `emo.service` systemd servisi, `update.sh` seçilen sürümü (Rust/Python) günceller ve başlatır
- `sounds/`, `*.onnx` repoda yok, Pi'de üretilir/indirilir
- `android/` Kotlin Android uygulaması (Bluetooth üzerinden yüz yönetimi)

## Bluetooth üzerinden kayıtlı yüzleri yönetmek (Android app)

Pi 4'(de) yerleşik Bluetooth 5.0 vardır. Bağlantı **Bluetooth Classic (RFCOMM/SPP)** üzerindedir: kısa menzil, tek cihaz, güvenlik gereksinimi düşük, çevrimdışı.

### Pi tarafı kurulumu
```bash
sudo apt install bluetooth bluez python3-bluez
sudo systemctl enable --now bluetooth
# (ses Wi-Fi ile Edge TTS ile üretilir: pip install edge-tts + ffmpeg)

# "import bluetooth" modülünü emo venv'ine görünür yap (venv sistem paketlerini görmez):
cp -r /usr/lib/python3/dist-packages/bluetooth /home/pi/emo/lib/python3.11/site-packages/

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
Sunucu "Sosyal Gözlük" olarak reklam yapar ve RFCOMM kanalını yazdırır. Android app bu servise bağlanır.

`bt_server` için adapter **açık + keşfedilebilir** olmalıdır (pybluez `advertise_service` `HCI_PSCAN`+`HCI_ISCAN` ister; aksi halde `no advertisable device` hatası verir). `bt_server.service` bunu başlamadan önce kendisi ayarlar (`bluetoothctl power on / discoverable-timeout 0 / discoverable on / pairable on`); manuel bir şey yapmana gerek yok.

Ayrıca BlueZ 5.66, yerel `/run/sdp` soketini yalnızca `bluetoothd --compat` ile oluşturur; pybluez'in `advertise_service`'i buna ihtiyaç duyar (yoksa `[Errno 2] No such file or directory`). Debian'ın `bluetooth.service` unit'i `ProtectSystem=strict` kullandığı için `/run` bile read-only'dir; bu yüzden drop-in `--compat` ile birlikte `ReadWritePaths=/run` da ekler. `update.sh` bu drop-in'i `/etc/systemd/system/bluetooth.service.d/compat.conf` olarak kurar ve `bluetooth` servisini yeniden başlatır. Soket `0660 root:root` oluşur; `bt_server` `pi` kullanıcısıyla çalıştığı için `bt_server.service` başlamadan önce `chmod 0666 /run/sdp` yapar.

Not: PyPI'daki `pybluez` ve `pybluez2` Python 3.11'de **derlenmez** (`pybluez` `use_2to3` kullanıyor; `pybluez2` sdist'inde `btmodule.h` eksik ve `Py_TYPE() = ...` 3.11'de derlenmiyor). Bu yüzden Debian'ın yamalı `python3-bluez` paketi (kaynak: pybluez 0.23-5.1, `python3.11.patch` içerir, arm64 için `_bluetooth.cpython-311-aarch64-linux-gnu.so` sağlar) kullanılır. Paket adı `python3-pybluez` değil, **`python3-bluez`**.
Kurulumu doğrula:
```bash
/home/pi/emo/bin/python -c "import bluetooth; print(bluetooth.__file__)"
```
Alternatif (kopyalamak yerine tüm sistem paketlerini venv'e açmak): `echo /usr/lib/python3/dist-packages > /home/pi/emo/lib/python3.11/site-packages/system.pth`

### Komut protokolü (satır bazlı, RFCOMM)
`LIST` · `ENROLL <isim>` · `RENAME <eski> <yeni>` · `DELETE <isim>` · `RETRAIN` · `VOICE <isim>` · `STATUS` · `ROLLBACK [yedek]` · `QUIT`
Yanıt: `OK <veri>` veya `ERR <mesaj>`.

### Android app (`android/`)
Kotlin, tek `MainActivity`. Bağlı olduğunda:
- yüz listesi (LIST), yenileme
- yeni yüz ekle (ENROLL — Pi kamerasıyla fotoğraf çekilir, SFace embedding'e dönüştürülür, `faces.json` güncellenir)
- yeniden adlandır (RENAME), sil (DELETE)
- yeniden eğit (RETRAIN — emo servisi yeniden başlatılır, yeni yüz algılanmaya başlar)
- Türkçe sesi yeniden oluştur (VOICE — Edge TTS; Pi'nin Wi-Fi ile internete bağlı olması gerekir)
- son yedeğe geri al (ROLLBACK)

Her işlemden önce `faces.json` (ve `faces/`) `backups/` klasörüne yedeklenir; hata olursa `ROLLBACK` ile geri dönebilirsiniz.

### Kamera çakışması
`main.py` (emo) kamera açtığı sürece `ENROLL` kamera erişimi gerekir; işlem sırasında emo servisi durdurulur ve işlem bitince yeniden başlatılır (sizin "kendi kendini yeniden başlattığı" davranışla uyumlu).

### Türkçe ses (Wi-Fi ile çevrimiçi üretilir)
Yeni bir isim eklendiğinde `sounds/<isim>.wav`, Microsoft Edge nöral Türkçe sesiyle (`tr-TR-EmelNeural`, edge-tts) **çevrimiçi** üretilir; bu yüzden Pi'nin Wi-Fi ile internete bağlı olması gerekir (uygulamadaki Wi-Fi menüsünden bağlanın). İnternet yoksa ses üretimi hata verir, yüz kaydı yine de tamamlanır. Çevrimdışı ses motoru (Piper/espeak) yoktur: `sounds/`'ta hazır WAV yoksa hiçbir şey söylenmez. Üretilen WAV'lar sonrasında çevrimdışı çalınır. `sounds/` zaten `.gitignore`'da.

### APK derleme
Android SDK gerekli. `android/` klasörü bir Gradle projesidir:
```bash
cd android
./gradlew assembleDebug
```
İlk kurulumda `local.properties` (sdk.dir) gerekebilir. Cihazda Bluetooth izni (`BLUETOOTH_CONNECT`) istenir.
