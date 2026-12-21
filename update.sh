#!/bin/bash
# GitHub'daki son sürümü çek, servis dosyalarını güncelle, servisleri yeniden başlat.
# Kullanım (Pi'de):      bash ~/app/update.sh
# Kullanım (bilgisayardan): ssh pi@emo.local "bash ~/app/update.sh"
set -e
cd "$(dirname "$0")"
git pull --ff-only
sudo cp emo.service /etc/systemd/system/emo.service
sudo cp bt_server.service /etc/systemd/system/bt_server.service
sudo systemctl daemon-reload
sudo systemctl enable emo bt_server
sudo systemctl restart emo
sudo systemctl restart bt_server
echo "Güncellendi: $(git log -1 --format='%h %s')"
