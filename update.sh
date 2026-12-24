#!/bin/bash
# Seçilen sürümü (Rust veya Python) günceller ve servisleri onunla başlatır.
# Kullanım (Pi'de):
#   bash ~/app/update.sh           sorar (Enter: şu an kullanılan sürüm)
#   bash ~/app/update.sh rust      Rust sürümü (2026tubitak2204R, main dalının son derlemesi)
#   bash ~/app/update.sh python    Python sürümü (bu repo)
# Bilgisayardan: ssh pi@emo.local "bash ~/app/update.sh rust"
#   (sürüm yazılmazsa şu an kullanılan güncellenir)
# İki sürüm de ~/app içindeki yüzleri, sesleri ve ayarları kullanır.
set -euo pipefail
cd "$(dirname "$0")"
APP="$PWD"
RUST_DIR="$HOME/app-rust"
RUST_REPO="https://github.com/FiNelSa/2026tubitak2204R"
RUST_URL="$RUST_REPO/releases/download/latest-build"   # her push'ta otomatik derlenir
RUST_FILE="emo-pi4-arm64.tar.gz"

if grep -qs app-rust /etc/systemd/system/emo.service; then current=rust; else current=python; fi
choice="${1:-}"
if [ -z "$choice" ] && [ -t 0 ]; then
  echo "Hangi sürüm? (şu an: $current)"
  echo "  1) rust"
  echo "  2) python"
  read -r -p "Seçim [Enter = $current]: " choice
fi
case "${choice:-$current}" in
  1 | rust) choice=rust ;;
  2 | python) choice=python ;;
  *) echo "Kullanım: bash update.sh [rust|python]"; exit 1 ;;
esac

# Betiğin kendisi de güncellenir; yeni hali baştan çalıştırılır.
if [ -z "${EMO_PULLED:-}" ]; then
  git pull --ff-only
  EMO_PULLED=1 exec bash "$APP/update.sh" "$choice"
fi

if [ "$choice" = rust ]; then
  # Önce indir ve doğrula; bir hata olursa çalışan sürüme dokunulmaz.
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "Rust sürümü indiriliyor..."
  curl -fL --retry 3 --no-progress-meter -o "$tmp/$RUST_FILE" "$RUST_URL/$RUST_FILE"
  curl -fL --retry 3 --no-progress-meter -o "$tmp/$RUST_FILE.sha256" "$RUST_URL/$RUST_FILE.sha256"
  (cd "$tmp" && sha256sum -c "$RUST_FILE.sha256")
  mkdir -p "$RUST_DIR"
  rm -rf "$RUST_DIR/bin.new"
  mkdir "$RUST_DIR/bin.new"
  tar xzf "$tmp/$RUST_FILE" -C "$RUST_DIR/bin.new"
  EMO_HOME="$APP" "$RUST_DIR/bin.new/emo" cmd LIST | grep -q '^OK '
  rm -rf "$RUST_DIR/bin.old"
  if [ -d "$RUST_DIR/bin" ]; then mv "$RUST_DIR/bin" "$RUST_DIR/bin.old"; fi
  mv "$RUST_DIR/bin.new" "$RUST_DIR/bin"
  units="$RUST_DIR/bin/systemd"
  built="$(cat "$RUST_DIR/bin/VERSION")"
  pushed="$(git ls-remote "$RUST_REPO" refs/heads/main | cut -f1 || true)"
  echo "Rust sürümü: ${built:0:7}"
  if [ -n "$pushed" ] && [ "$built" != "$pushed" ]; then
    echo "NOT: son push (${pushed:0:7}) henüz derlenmedi ya da derleme başarısız: $RUST_REPO/actions"
  fi
else
  # venv bagimliliklarini guncelle (edge-tts vb.; eksik kalirsa ses uretimi calismaz)
  if [ -x "$HOME/emo/bin/pip" ]; then
    "$HOME/emo/bin/pip" install -r requirements.txt
  fi
  units="$APP"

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
fi

# bt_server pi olarak calisir; emo'yu parolasiz baslatip durdurabilsin.
# Ayni sekilde Wi-Fi tarama/baglanma. Bozuk sudoers sudo'yu kilitler: once visudo ile dogrula.
SUDOERS="$(mktemp)"
cat > "$SUDOERS" <<'EOF'
pi ALL=(root) NOPASSWD: /usr/bin/systemctl start emo, /usr/bin/systemctl stop emo, /usr/bin/systemctl restart emo
pi ALL=(root) NOPASSWD: /usr/bin/nmcli -t -e no -f SSID device wifi list --rescan yes
pi ALL=(root) NOPASSWD: /usr/bin/nmcli --wait 30 --ask device wifi connect *
EOF
sudo visudo -cf "$SUDOERS"
sudo install -m 0440 "$SUDOERS" /etc/sudoers.d/emo
rm -f "$SUDOERS"

sudo systemctl stop emo bt_server || true
sudo cp "$units/emo.service" "$units/bt_server.service" /etc/systemd/system/
sudo systemctl daemon-reload
if [ "$choice" = python ]; then sudo systemctl restart bluetooth; fi
sudo systemctl enable emo bt_server
sudo systemctl restart emo bt_server

sleep 8
if systemctl is-active emo bt_server; then
  echo "Güncellendi: $choice sürümü çalışıyor."
else
  echo "UYARI: servis çalışmıyor -- journalctl -u emo -u bt_server -n 30 --no-pager"
  if [ "$choice" = rust ]; then echo "Python'a dönmek için: bash $APP/update.sh python"; fi
  exit 1
fi
