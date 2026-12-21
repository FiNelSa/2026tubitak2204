"""Pi'nin Wi-Fi ayari (NetworkManager). Parola komut satirina/loga yazilmaz."""
import subprocess

NMCLI = "/usr/bin/nmcli"


def _run(cmd, secret=None, timeout=45):
    r = subprocess.run(cmd, input=None if secret is None else secret + "\n",
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().replace("\n", " ") or "nmcli hatasi")
    return r.stdout


def scan():
    out = _run(["sudo", "-n", NMCLI, "-t", "-e", "no", "-f", "SSID",
                "device", "wifi", "list", "--rescan", "yes"])
    active = _run([NMCLI, "-t", "-e", "no", "-f", "ACTIVE,SSID", "device", "wifi"])
    current = next((l[4:] for l in active.splitlines() if l.startswith("yes:")), "")
    return {"current": current, "networks": list(dict.fromkeys(s for s in out.splitlines() if s))}


def connect(ssid, password=""):
    if not ssid:
        raise ValueError("ag adi bos")
    _run(["sudo", "-n", NMCLI, "--wait", "30", "--ask", "device", "wifi", "connect", ssid],
         secret=password)
    return f"{ssid} agina baglandi"
