#!/data/data/com.termux/files/usr/bin/python
import os
import re
import sys
import time
import json
import glob
import shlex
import hashlib
import urllib.request
import subprocess
from datetime import datetime

# === KONFIGURASI LINK DEFAULT ===
DEFAULT_GOFILE_URL = "https://gofile.io/d/54Y9FfVM"
DEFAULT_LAUNCHER_URL = "https://gofile.io/d/c06000ca-1f3e-4e70-9a67-8a2b2b373b5f"

CONFIG_FILE = "/sdcard/Download/multirejoin_config.json"
USER_AGENT = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
CHECK_INTERVAL = 6
LAUNCH_DELAY = 5
SIDEBAR_MARGIN = 48

DISCONNECT_KEYWORDS = [
    "Disconnected",
    "Connection lost",
    "Sending disconnect",
    "Client:Disconnect",
    "Error code: 277",
    "Error code: 267",
]

EXCLUDED_PKGS = {
    "com.termux",
    "com.termux.api",
    "com.termux.boot",
    "com.topjohnwu.magisk",
    "me.weishu.kernelsu",
}

G, Y, R, C, W = "\033[92m", "\033[93m", "\033[91m", "\033[96m", "\033[0m"


# === HELPER SHELL ===
def run_rc(cmd, timeout=25):
    """Kembalikan (returncode, output). Aman dari hang."""
    try:
        res = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, timeout=timeout)
        return res.returncode, (res.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except Exception as e:
        return 1, str(e)


def run_cmd(cmd):
    return run_rc(cmd)[1]


def get_sdk():
    out = run_cmd("getprop ro.build.version.sdk")
    return int(out) if out.isdigit() else 30


def am_failed(out):
    low = out.lower()
    return any(k in low for k in (
        "error", "exception", "unable to resolve",
        "does not exist", "aborted", "permission denial"))


def normalize_url(url):
    url = url.strip()
    if url.lower().startswith("https://"):
        return "https://" + url[8:]
    if url.lower().startswith("http://"):
        return "http://" + url[7:]
    return url


def load_config():
    cfg = {
        "gofile_url": DEFAULT_GOFILE_URL,
        "launcher_url": DEFAULT_LAUNCHER_URL,
        "roblox_pkgs": [],
        "place_id": "",
        "deep_link": "",
        "restart_minutes": 0,
        "webhook_url": "",
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    # Link MediaFire lama sudah error -> otomatis diganti ke default Gofile
    if "mediafire.com" in cfg.get("launcher_url", ""):
        cfg["launcher_url"] = DEFAULT_LAUNCHER_URL
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


def log(level, msg):
    now = datetime.now().strftime("%H:%M:%S")
    color = {"INFO": C, "OK": G, "WARN": Y, "ERR": R}.get(level, W)
    print(f"[{now}] {color}[{level}]{W} {msg}")


# === EKSTRAKTOR MEDIAFIRE & GOFILE ===
def resolve_mediafire_url(mf_url):
    mf_url = normalize_url(mf_url)
    req = urllib.request.Request(mf_url, headers={"User-Agent": USER_AGENT})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")
    patterns = [
        r'id="downloadButton"[^>]+href=["\'](https://[^"\']+)["\']',
        r'aria-label="Download file"[^>]+href=["\'](https://[^"\']+)["\']',
        r'href=["\'](https://download\d*\.mediafire\.com/[^"\']+)["\']',
    ]
    for pat in patterns:
        m = re.search(pat, html)
        if m:
            return m.group(1)
    raise RuntimeError("Gagal mengambil direct link dari MediaFire.")


def get_gofile_salt():
    try:
        req = urllib.request.Request("https://gofile.io/dist/js/wt.obf.js", headers={"User-Agent": USER_AGENT})
        js_code = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")
        matches = re.findall(r'["\']([0-9a-f]{16,64})["\']', js_code)
        if matches:
            return matches[-1]
    except Exception:
        pass
    return "12af056dacea0b"


def build_wt(token, salt, offset=0):
    time_slot = (int(time.time()) // 14400) - offset
    raw = f"{USER_AGENT}::en-US::{token}::{time_slot}::{salt}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_gofile_guest_token():
    req = urllib.request.Request(
        "https://api.gofile.io/accounts",
        data=b"",
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    resp = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    if resp.get("status") == "ok":
        return resp["data"]["token"]
    raise RuntimeError("Gagal membuat token tamu Gofile.")


def fetch_gofile_apks(folder_url, max_files=3):
    # ID folder bisa berupa kode pendek atau UUID (pakai tanda minus)
    m = re.search(r"gofile\.io/d/([a-zA-Z0-9-]+)", folder_url)
    if not m:
        raise ValueError("Format link folder Gofile tidak valid.")
    content_id = m.group(1)
    token = get_gofile_guest_token()
    salt = get_gofile_salt()

    data = None
    for offset in (0, 1):
        wt = build_wt(token, salt, offset=offset)
        api_url = f"https://api.gofile.io/contents/{content_id}?cache=true&sortField=name&sortDirection=1"
        req = urllib.request.Request(
            api_url,
            headers={
                "User-Agent": USER_AGENT,
                "Authorization": f"Bearer {token}",
                "Cookie": f"accountToken={token}",
                "X-Website-Token": wt,
                "X-BL": "en-US",
            },
        )
        res = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
        if res.get("status") == "ok":
            data = res["data"]
            break

    if not data:
        raise RuntimeError("Gagal membaca isi folder Gofile.")

    apk_items = []
    for item in data.get("children", {}).values():
        if item.get("type") == "file" and item.get("name", "").lower().endswith(".apk"):
            apk_items.append((item["name"], item["link"]))
    apk_items.sort(key=lambda x: x[0])
    return apk_items[:max_files], token


def download_file(url, dest_path, label, gofile_token=None):
    log("INFO", f"Mengunduh {label}...")
    auth_header = ""
    if gofile_token:
        auth_header = f'-H "Authorization: Bearer {gofile_token}" -H "Cookie: accountToken={gofile_token}"'
    cmd = f'curl -L -A "{USER_AGENT}" {auth_header} --progress-bar "{url}" -o "{dest_path}"'
    code = os.system(cmd)
    if code != 0 or not os.path.exists(dest_path) or os.path.getsize(dest_path) < 500000:
        log("ERR", f"Gagal mengunduh {label}.")
        return False
    log("OK", f"{label} selesai ({os.path.getsize(dest_path) // (1024 * 1024)} MB).")
    return True


def download_launcher(launcher_url, dest):
    """Unduh APK launcher dari folder Gofile, MediaFire, atau link langsung."""
    if "gofile.io/d/" in launcher_url:
        apks, token = fetch_gofile_apks(launcher_url, max_files=None)
        if not apks:
            raise RuntimeError("Tidak ada file .apk di folder Gofile launcher.")
        pick = next((a for a in apks if "launcher" in a[0].lower()), apks[0])
        return download_file(pick[1], dest, f"Launcher ({pick[0]})", gofile_token=token)
    direct = resolve_mediafire_url(launcher_url) if "mediafire.com" in launcher_url else launcher_url
    return download_file(direct, dest, "Smart Launcher")


# === DETEKSI PAKET & AKTIVITAS LAUNCHER ===
def get_installed_packages(third_party_only=False):
    flag = "-3" if third_party_only else ""
    out = run_cmd(f"pm list packages {flag}")
    return set(line.replace("package:", "").strip() for line in out.splitlines() if line.startswith("package:"))


def detect_roblox_packages():
    all_3rd = get_installed_packages(third_party_only=True)
    rblx = sorted([p for p in all_3rd if ("roblox" in p.lower() or "clien" in p.lower()) and p not in EXCLUDED_PKGS])
    if len(rblx) >= 3:
        return rblx[:3]

    others = sorted([
        p for p in all_3rd
        if p not in EXCLUDED_PKGS and "ginlemon" not in p.lower() and "launcher" not in p.lower() and "ugphone" not in p.lower()
    ])
    combined = rblx + [p for p in others if p not in rblx]
    return combined[:3]


def install_apk_and_detect_pkg(apk_path, label):
    before = get_installed_packages()
    log("INFO", f"Menginstal {label}...")
    res = run_cmd(f'pm install -r -g "{apk_path}"')
    if "Success" not in res:
        log("ERR", f"Gagal instal {label}: {res}")
        return None
    diff = list(get_installed_packages() - before)
    if diff:
        log("OK", f"{label} terinstal -> {diff[0]}")
        return diff[0]
    return "ALREADY_INSTALLED"


def set_default_launcher(launcher_pkg):
    if not launcher_pkg or launcher_pkg == "ALREADY_INSTALLED":
        sl_pkgs = [p for p in get_installed_packages() if "ginlemon.flower" in p]
        launcher_pkg = sl_pkgs[0] if sl_pkgs else None
    if launcher_pkg:
        out = run_cmd(f"cmd package resolve-activity --brief -c android.intent.category.HOME {launcher_pkg}")
        lines = [l.strip() for l in out.splitlines() if "/" in l]
        if lines:
            run_cmd(f"cmd package set-home-activity {lines[-1]}")
            log("OK", f"Default Home diatur ke {lines[-1]}")


def get_launcher_activity(pkg):
    for c in (
        f"cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER {pkg}",
        f"pm resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER {pkg}",
    ):
        out = run_cmd(c)
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith(pkg + "/"):
                return line
    out = run_cmd(f"dumpsys package {pkg}")
    idx = out.find("android.intent.action.MAIN:")
    if idx != -1:
        m = re.search(rf"{re.escape(pkg)}/[\w.$]+", out[idx:])
        if m:
            return m.group(0)
    return ""


# === PENGATUR FREEFORM MULTI-WINDOW & TATA LETAK ===
def enable_freeform_mode():
    run_cmd("settings put global enable_freeform_support 1")
    run_cmd("settings put global force_resizable_activities 1")
    run_cmd("settings put secure force_resizable_activities 1")
    run_cmd("settings put global enable_non_resizable_multi_window 1")


def get_active_display_size():
    disp = run_cmd("dumpsys window displays")
    m = re.search(r"cur=(\d+)x(\d+)", disp)
    if m:
        return int(m.group(1)), int(m.group(2))
    size_out = run_cmd("wm size")
    match = re.findall(r"(\d+)x(\d+)", size_out)
    return (int(match[-1][0]), int(match[-1][1])) if match else (1280, 720)


def get_screen_slots():
    width, height = get_active_display_size()
    if width > height:
        # Landscape: bagi 3 kolom kiri-tengah-kanan
        usable_w = width - SIDEBAR_MARGIN
        w_third = usable_w // 3
        return [
            (SIDEBAR_MARGIN, 0, SIDEBAR_MARGIN + w_third, height),
            (SIDEBAR_MARGIN + w_third, 0, SIDEBAR_MARGIN + (w_third * 2), height),
            (SIDEBAR_MARGIN + (w_third * 2), 0, width, height),
        ]
    else:
        # Portrait: bagi 3 baris atas-tengah-bawah
        h_third = height // 3
        return [
            (0, 0, width, h_third),
            (0, h_third, width, h_third * 2),
            (0, h_third * 2, width, height),
        ]


# (regex, indeks_grup_task_id, indeks_grup_package)
TASK_PATTERNS = [
    (re.compile(r"taskId=(\d+):\s*([\w.]+)/"), 1, 2),
    (re.compile(r"ActivityRecord\{[0-9a-f]+ u\d+ ([\w.]+)/\S+ t(\d+)\}"), 2, 1),
    (re.compile(r"Task(?:Record)?\{[0-9a-f]+ #(\d+)[^}]*?\bA=(?:\d+:)?([\w.]+)"), 1, 2),
]


def get_task_id(pkg):
    for cmd in ("am stack list", "dumpsys activity activities"):
        out = run_cmd(cmd)
        found = []
        for rx, g_id, g_pkg in TASK_PATTERNS:
            for m in rx.finditer(out):
                if m.group(g_pkg) == pkg:
                    found.append(int(m.group(g_id)))
        if found:
            return str(max(found))
    return None


def get_task_bounds(tid):
    out = run_cmd("am stack list")
    m = re.search(rf"taskId={tid}:.*?bounds=\[(\d+),(\d+)\]\[(\d+),(\d+)\]", out)
    return tuple(int(v) for v in m.groups()) if m else None


def is_process_alive(pkg):
    rc, out = run_rc(f"pidof {pkg}")
    if out and all(t.isdigit() for t in out.split()):
        return True
    if rc == 1 and not out:
        return False
    # pidof tidak tersedia -> fallback ps
    rc, out = run_rc("ps -A 2>/dev/null || ps")
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[-1] == pkg:
            return True
    return False


def is_app_active(pkg):
    return is_process_alive(pkg)


def wait_process(pkg, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if is_process_alive(pkg):
            return True
        time.sleep(1)
    return False


def wait_for_task(pkg, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if is_process_alive(pkg):
            tid = get_task_id(pkg)
            if tid:
                return tid
        time.sleep(1)
    return None


def resize_task_window(pkg, bounds):
    x1, y1, x2, y2 = bounds
    tid = wait_for_task(pkg)
    if not tid:
        log("WARN", f"Task {pkg} tidak ditemukan, resize dilewati.")
        return False
    b = None
    for _ in range(3):
        out = run_cmd(f"am task resize {tid} {x1} {y1} {x2} {y2}")
        if am_failed(out):
            out = run_cmd(f"am task resize {tid} {x1},{y1},{x2},{y2}")
        time.sleep(0.8)
        b = get_task_bounds(tid)
        if b is None:
            if not am_failed(out):
                return True  # tidak bisa diverifikasi, anggap OK
            continue
        if all(abs(b[i] - bounds[i]) <= 6 for i in range(4)):
            return True
    log("WARN", f"{pkg}: bounds sekarang {b}, target {bounds}. "
                "Kemungkinan freeform belum aktif (coba restart cloud phone sekali).")
    return False


def launch_app(pkg, deep_link, freeform):
    wm = "--windowingMode 5 " if freeform else ""
    act = get_launcher_activity(pkg)
    attempts = []  # (perintah, hanya_buka_app)
    if deep_link:
        base = f"am start --user 0 {wm}-a android.intent.action.VIEW -d {shlex.quote(deep_link)}"
        attempts.append((f"{base} -n {pkg}/com.roblox.client.ActivityProtocolLaunch", False))
        attempts.append((f"{base} {pkg}", False))
        if act:
            attempts.append((f"{base} -n {act}", False))
    if act:
        attempts.append((f"am start --user 0 {wm}-n {act}", True))
    attempts.append((f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1", True))

    for cmd, plain in attempts:
        rc, out = run_rc(cmd)
        if rc != 0 or am_failed(out):
            last = out.splitlines()[-1][:100] if out else f"rc={rc}"
            log("WARN", f"{pkg}: gagal ({last})")
            continue
        if wait_process(pkg, 15):
            if plain and deep_link:
                # app terbuka tanpa map -> kirim deep link menyusul
                time.sleep(6)
                run_cmd(f"am start --user 0 -a android.intent.action.VIEW -d {shlex.quote(deep_link)} {pkg}")
            return True
    return False


def open_and_tile_roblox(pkg, bounds, deep_link=None, force_restart=False):
    if force_restart:
        run_cmd(f"am force-stop {pkg}")
        time.sleep(1.5)

    freeform = get_sdk() >= 26
    ok = launch_app(pkg, deep_link, freeform)
    if not ok and freeform:
        ok = launch_app(pkg, deep_link, False)
    if not ok:
        log("ERR", f"{pkg} gagal dibuka. Kirim output WARN di atas untuk dianalisis.")
        return False
    resize_task_window(pkg, bounds)
    return True


def get_latest_log(pkg):
    files = []
    for p in (
        f"/data/data/{pkg}/files/appData/logs/*.log",
        f"/sdcard/Android/data/{pkg}/files/appData/logs/*.log",
        f"/data/data/{pkg}/files/logs/*.log",
        f"/sdcard/Android/data/{pkg}/files/logs/*.log",
    ):
        files += glob.glob(p)
    return max(files, key=os.path.getmtime) if files else None


def send_webhook(url, text):
    if not url:
        return
    try:
        payload = json.dumps({"content": text}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=8)
    except Exception:
        pass


def parse_target_link(raw):
    raw = raw.strip()
    if raw.isdigit():
        return raw, f"roblox://placeId={raw}"
    m_share = re.search(r"roblox\.com/share\?code=([a-zA-Z0-9_-]+)", raw)
    if m_share:
        return "PrivateServer", f"roblox://navigation/share_links?code={m_share.group(1)}&type=Server"
    m_game = re.search(r"/games/(\d+)", raw) or re.search(r"placeId=(\d+)", raw)
    if m_game:
        pid = m_game.group(1)
        m_code = re.search(r"privateServerLinkCode=([0-9A-Za-z_-]+)", raw)
        if m_code:
            return pid, f"roblox://placeId={pid}&linkCode={m_code.group(1)}"
        return pid, f"roblox://placeId={pid}"
    return None, None


# === FITUR TIAP MENU ===
def menu_auto_setup_apk(cfg):
    print(f"\n{C}--- [2] AUTO DOWNLOAD & INSTALL 4 APK ---{W}")
    gf_in = input("Link Folder Gofile Roblox [Enter = default]: ").strip()
    gofile_url = normalize_url(gf_in) if gf_in else cfg.get("gofile_url", DEFAULT_GOFILE_URL)

    lnc_in = input("Link Folder Gofile Launcher [Enter = default]: ").strip()
    launcher_url = normalize_url(lnc_in) if lnc_in else cfg.get("launcher_url", DEFAULT_LAUNCHER_URL)

    dl_dir = "/sdcard/Download/AutoRejoinAPK"
    os.makedirs(dl_dir, exist_ok=True)

    try:
        selected_apks, gf_token = fetch_gofile_apks(gofile_url, max_files=3)
    except Exception as e:
        log("ERR", str(e))
        input("\nTekan Enter untuk kembali ke menu...")
        return

    detected = []
    for idx, (fname, flink) in enumerate(selected_apks, 1):
        dest = os.path.join(dl_dir, f"roblox_{idx}.apk")
        if download_file(flink, dest, f"Roblox {idx} ({fname})", gofile_token=gf_token):
            pkg = install_apk_and_detect_pkg(dest, f"Roblox {idx}")
            if pkg and pkg != "ALREADY_INSTALLED":
                detected.append(pkg)

    if launcher_url:
        lnc_dest = os.path.join(dl_dir, "launcher.apk")
        try:
            if download_launcher(launcher_url, lnc_dest):
                l_pkg = install_apk_and_detect_pkg(lnc_dest, "Smart Launcher")
                set_default_launcher(l_pkg)
        except Exception as e:
            log("WARN", f"Launcher dilewati: {e}")

    if len(detected) < 3:
        detected = detect_roblox_packages()

    cfg["gofile_url"] = gofile_url
    cfg["launcher_url"] = launcher_url
    cfg["roblox_pkgs"] = detected
    save_config(cfg)
    log("OK", f"Setup selesai! Paket terdeteksi: {', '.join(detected)}")
    input("\nTekan Enter untuk kembali ke menu...")


def menu_open_tile_only(cfg):
    print(f"\n{C}--- [3] BUKA & RAPIKAN 3 LAYAR ROBLOX (LOGIN MANUAL) ---{W}")
    pkgs = detect_roblox_packages() if len(cfg.get("roblox_pkgs", [])) < 3 else cfg["roblox_pkgs"]
    if len(pkgs) < 3:
        log("ERR", f"Baru terdeteksi {len(pkgs)} aplikasi. Jalankan Menu [2] terlebih dahulu.")
        input("\nTekan Enter untuk kembali...")
        return

    cfg["roblox_pkgs"] = pkgs
    save_config(cfg)

    enable_freeform_mode()
    slots = get_screen_slots()
    for idx, pkg in enumerate(pkgs):
        log("INFO", f"Membuka & merapikan Window {idx + 1} ({pkg})...")
        open_and_tile_roblox(pkg, slots[idx], deep_link=None, force_restart=True)
        time.sleep(LAUNCH_DELAY)

    for idx, pkg in enumerate(pkgs):
        resize_task_window(pkg, slots[idx])

    log("OK", "Proses buka & rapikan selesai. Silakan buat/login akun manual.")
    input("\nTekan Enter untuk kembali ke menu...")


def menu_set_map(cfg):
    print(f"\n{C}--- [4] ATUR ID MAP / PRIVATE SERVER ---{W}")
    raw = input("Masukkan ID Map atau Link Map / Private Server: ").strip()
    pid, dlink = parse_target_link(raw)
    if not pid:
        log("ERR", "Format ID Map atau Link tidak dikenali.")
    else:
        cfg["place_id"] = pid
        cfg["deep_link"] = dlink
        save_config(cfg)
        log("OK", f"Target Map tersimpan -> ID: {pid}")
    input("\nTekan Enter untuk kembali ke menu...")


def menu_set_restart_timer(cfg):
    print(f"\n{C}--- [5] KONFIGURASI AUTO-RESTART BERKALA ---{W}")
    val = input("Restart paksa semua Roblox tiap berapa menit? (0 = mati / hanya saat force close): ").strip()
    if val.isdigit():
        cfg["restart_minutes"] = int(val)
        save_config(cfg)
        log("OK", f"Auto-restart diatur ke {val} menit.")
    else:
        log("ERR", "Masukkan angka saja.")
    input("\nTekan Enter untuk kembali ke menu...")


def menu_set_webhook(cfg):
    print(f"\n{C}--- [6] KONFIGURASI DISCORD WEBHOOK ---{W}")
    wh = input("Tempel URL Webhook Discord (kosongkan lalu Enter untuk mematikan): ").strip()
    cfg["webhook_url"] = wh
    save_config(cfg)
    log("OK", "Webhook diperbarui.")
    input("\nTekan Enter untuk kembali ke menu...")


def render_status_table(pkgs, counts, statuses, place_id, start_ts):
    os.system("clear")
    uptime = int(time.time() - start_ts)
    mins, secs = divmod(uptime, 60)
    print(f"{C}============================================================{W}")
    print(f"{G}        AUTO REJOIN ACTIVE  |  MAP: {place_id}  |  {mins:02d}m {secs:02d}s{W}")
    print(f"{C}============================================================{W}")
    print("+--------+--------------------------+--------+-------------+")
    print("| Window | Package                  | Rejoin | Status      |")
    print("+--------+--------------------------+--------+-------------+")
    for i, pkg in enumerate(pkgs):
        short_pkg = (pkg[:22] + "..") if len(pkg) > 24 else pkg.ljust(24)
        st = statuses[i]
        st_color = G if st == "Running" else (Y if st in ("Rejoining", "Starting") else R)
        print(f"|   W{i+1}   | {short_pkg} |  {str(counts[i]).rjust(3)}x  | {st_color}{st.ljust(11)}{W} |")
    print("+--------+--------------------------+--------+-------------+")
    print(f"{Y}Tekan CTRL + C untuk berhenti dan kembali ke menu utama.{W}\n")


def menu_start_rejoin(cfg):
    pkgs = detect_roblox_packages() if len(cfg.get("roblox_pkgs", [])) < 3 else cfg["roblox_pkgs"]
    if len(pkgs) < 3:
        log("ERR", "Aplikasi Roblox kurang dari 3. Jalankan Menu [2] terlebih dahulu.")
        input("\nTekan Enter untuk kembali...")
        return

    cfg["roblox_pkgs"] = pkgs
    place_id = cfg.get("place_id", "")
    deep_link = cfg.get("deep_link", "")
    if not place_id or not deep_link:
        raw = input("Belum ada Map ID. Masukkan ID Map / Link Map sekarang: ").strip()
        place_id, deep_link = parse_target_link(raw)
        if not place_id:
            log("ERR", "ID Map tidak valid!")
            input("\nTekan Enter untuk kembali...")
            return
        cfg["place_id"] = place_id
        cfg["deep_link"] = deep_link
        save_config(cfg)

    enable_freeform_mode()
    slots = get_screen_slots()
    counts = [0, 0, 0]
    statuses = ["Starting", "Starting", "Starting"]
    log_positions = [{}, {}, {}]
    last_periodic_restart = time.time()
    restart_sec = cfg.get("restart_minutes", 0) * 60
    webhook = cfg.get("webhook_url", "")
    start_ts = time.time()

    for idx, pkg in enumerate(pkgs):
        render_status_table(pkgs, counts, statuses, place_id, start_ts)
        ok = open_and_tile_roblox(pkg, slots[idx], deep_link=deep_link, force_restart=True)
        statuses[idx] = "Running" if ok else "Gagal"
        lf = get_latest_log(pkg)
        if lf and os.path.exists(lf):
            log_positions[idx] = {"file": lf, "pos": os.path.getsize(lf)}
        time.sleep(LAUNCH_DELAY)

    for idx, pkg in enumerate(pkgs):
        resize_task_window(pkg, slots[idx])

    try:
        while True:
            if restart_sec > 0 and (time.time() - last_periodic_restart) >= restart_sec:
                for idx, pkg in enumerate(pkgs):
                    statuses[idx] = "Rejoining"
                    counts[idx] += 1
                    render_status_table(pkgs, counts, statuses, place_id, start_ts)
                    ok = open_and_tile_roblox(pkg, slots[idx], deep_link=deep_link, force_restart=True)
                    statuses[idx] = "Running" if ok else "Gagal"
                    time.sleep(LAUNCH_DELAY)
                last_periodic_restart = time.time()

            for idx, pkg in enumerate(pkgs):
                need_rejoin = False
                reason = ""

                if not is_app_active(pkg):
                    need_rejoin = True
                    reason = "Force Close / Tertutup"
                else:
                    curr_log = get_latest_log(pkg)
                    if curr_log:
                        prev_file = log_positions[idx].get("file")
                        prev_pos = log_positions[idx].get("pos", 0) if prev_file == curr_log else 0
                        try:
                            with open(curr_log, "r", errors="ignore") as f:
                                f.seek(prev_pos)
                                chunk = f.read()
                                log_positions[idx] = {"file": curr_log, "pos": f.tell()}
                            if any(k in chunk for k in DISCONNECT_KEYWORDS):
                                need_rejoin = True
                                reason = "Disconnect"
                        except Exception:
                            pass

                if need_rejoin:
                    statuses[idx] = "Rejoining"
                    counts[idx] += 1
                    render_status_table(pkgs, counts, statuses, place_id, start_ts)
                    send_webhook(webhook, f"⚠️ **Window {idx+1}** (`{pkg}`) terkena **{reason}**. Rejoin ke-{counts[idx]}...")
                    ok = open_and_tile_roblox(pkg, slots[idx], deep_link=deep_link, force_restart=True)
                    statuses[idx] = "Running" if ok else "Gagal"
                    lf = get_latest_log(pkg)
                    if lf and os.path.exists(lf):
                        log_positions[idx] = {"file": lf, "pos": os.path.getsize(lf)}
                    time.sleep(LAUNCH_DELAY)
                else:
                    statuses[idx] = "Running"

            render_status_table(pkgs, counts, statuses, place_id, start_ts)
            time.sleep(CHECK_INTERVAL)

    except KeyboardInterrupt:
        print(f"\n{Y}Monitoring dijeda. Kembali ke menu utama...{W}")
        time.sleep(1)


# === TAMPILAN MENU UTAMA ===
def show_banner_and_menu(cfg):
    os.system("clear")
    pkgs = detect_roblox_packages() if len(cfg.get("roblox_pkgs", [])) < 3 else cfg["roblox_pkgs"]
    if len(pkgs) >= 3 and cfg.get("roblox_pkgs") != pkgs:
        cfg["roblox_pkgs"] = pkgs
        save_config(cfg)

    map_display = cfg.get("place_id") or "Belum diatur"
    timer_display = f"{cfg.get('restart_minutes', 0)} Menit" if cfg.get("restart_minutes", 0) > 0 else "Mati"
    wh_display = "Aktif" if cfg.get("webhook_url") else "Mati"

    print(f"{C}=================================================={W}")
    print(f"{G}       3-WINDOW CLOUD PHONE AUTO REJOIN CLI       {W}")
    print(f"{C}=================================================={W}")
    print(f" Roblox Terdeteksi : {G}{len(pkgs)}/3 APK{W}")
    if pkgs:
        for i, p in enumerate(pkgs, 1):
            print(f"   - W{i}: {p}")
    print(f" Target Map ID     : {G}{map_display}{W}")
    print(f" Auto-Restart      : {Y}{timer_display}{W}  |  Webhook: {Y}{wh_display}{W}")
    print(f"{C}--------------------------------------------------{W}")
    print(f"  {G}[1]{W} Start Auto Rejoin (3 Layar + Tabel Status)")
    print(f"  {G}[2]{W} Auto Download & Install (3 Roblox + Launcher)")
    print(f"  {G}[3]{W} Buka & Rapikan 3 Roblox Saja (Buat/Login Akun)")
    print(f"  {G}[4]{W} Atur ID Map / Link Private Server")
    print(f"  {G}[5]{W} Konfigurasi Auto-Restart Timer")
    print(f"  {G}[6]{W} Konfigurasi Discord Webhook")
    print(f"  {R}[7]{W} Keluar")
    print(f"{C}=================================================={W}")


def main():
    if os.geteuid() != 0:
        print(f"{R}[ERROR] Jalankan script ini dengan akses Root (su -c)!{W}")
        sys.exit(1)

    cfg = load_config()
    while True:
        show_banner_and_menu(cfg)
        choice = input("\nPilih menu (1-7): ").strip()

        if choice == "1":
            menu_start_rejoin(cfg)
        elif choice == "2":
            menu_auto_setup_apk(cfg)
        elif choice == "3":
            menu_open_tile_only(cfg)
        elif choice == "4":
            menu_set_map(cfg)
        elif choice == "5":
            menu_set_restart_timer(cfg)
        elif choice == "6":
            menu_set_webhook(cfg)
        elif choice == "7":
            print(f"{Y}Keluar dari tools.{W}")
            break
        else:
            print(f"{R}Pilihan tidak valid.{W}")
            time.sleep(1)


if __name__ == "__main__":
    main()
