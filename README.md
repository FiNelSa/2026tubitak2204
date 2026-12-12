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
- `emo.service` systemd servisi, `update.sh` GitHub'dan çekip yeniden başlatır
- `sounds/`, `voices/`, `*.onnx` repoda yok, Pi'de üretilir/indirilir
