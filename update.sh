#!/bin/bash
# GitHub'daki son sürümü çek, servis dosyasını güncelle, servisi yeniden başlat.
# Kullanım (Pi'de):      bash ~/app/update.sh
# Kullanım (bilgisayardan): ssh pi@emo.local "bash ~/app/update.sh"
set -e
cd "$(dirname "$0")"
git pull --ff-only
sudo cp emo.service /etc/systemd/system/emo.service
sudo systemctl daemon-reload
sudo systemctl restart emo
echo "Güncellendi: $(git log -1 --format='%h %s')"
