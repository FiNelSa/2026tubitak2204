#!/bin/bash
# GitHub'daki son sürümü çek, servis dosyalarını güncelle, servisleri yeniden başlat.
# Kullanım (Pi'de):      bash ~/app/update.sh
# Kullanım (bilgisayardan): ssh pi@emo.local "bash ~/app/update.sh"
set -e
cd "$(dirname "$0")"
git pull --ff-only

# venv bagimliliklarini guncelle (edge-tts vb.; eksik kalirsa ses uretimi calismaz)
if [ -x "$HOME/emo/bin/pip" ]; then
  "$HOME/emo/bin/pip" install -r requirements.txt
fi

# BlueZ 5.66, yerel /run/sdp soketini yalnızca bluetoothd --compat ile oluşturur.
# pybluez'in advertise_service'i SDP kaydı için bu soketi kullanır; yoksa
# "[Errno 2] No such file or directory" hatası verir.
# Debian unit'i ProtectSystem=strict kullanıyor: tum dosya sistemi ( /run dahil )
# read-only oldugu icin bluetoothd soketi olusturamaz. ReadWritePaths=/run ile
# /run'u yazilabilir yap. Drop-in ile --compat + ReadWritePaths ekle.
BLUETOOTHD="$(command -v bluetoothd || true)"
[ -x "$BLUETOOTHD" ] || BLUETOOTHD=/usr/libexec/bluetooth/bluetoothd
sudo mkdir -p /etc/systemd/system/bluetooth.service.d
sudo tee /etc/systemd/system/bluetooth.service.d/compat.conf >/dev/null <<EOF
[Service]
ExecStart=
ExecStart=$BLUETOOTHD --compat
ReadWritePaths=/run
EOF

sudo cp emo.service /etc/systemd/system/emo.service
sudo cp bt_server.service /etc/systemd/system/bt_server.service
# bt_server pi olarak calisir; emo'yu parolasiz baslatip durdurabilsin.
# Ayni sekilde Wi-Fi tarama/baglanma. Bozuk sudoers sudo'yu kilitler: once visudo ile dogrula.
TMP="$(mktemp)"
cat > "$TMP" <<'EOF'
pi ALL=(root) NOPASSWD: /usr/bin/systemctl start emo, /usr/bin/systemctl stop emo, /usr/bin/systemctl restart emo
pi ALL=(root) NOPASSWD: /usr/bin/nmcli -t -e no -f SSID device wifi list --rescan yes
pi ALL=(root) NOPASSWD: /usr/bin/nmcli --wait 30 --ask device wifi connect *
EOF
sudo visudo -cf "$TMP"
sudo install -m 0440 "$TMP" /etc/sudoers.d/emo
rm -f "$TMP"
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
sudo systemctl enable emo bt_server
sudo systemctl restart emo
sudo systemctl restart bt_server
echo "Güncellendi: $(git log -1 --format='%h %s')"
ls -l /run/sdp || echo "UYARI: /run/sdp yok -- journalctl -u bluetooth -n 20 --no-pager"
systemctl is-active bluetooth bt_server || true
