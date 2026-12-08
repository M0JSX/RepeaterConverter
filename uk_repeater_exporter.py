"""
UK Repeater CSV Exporter
Fetches live data from the RSGB ETCC Beta API (api-beta.rsgb.online)
and supplements with GPS coordinates from ukrepeater.net CSV files.

Exports to:
  - Icom CS-52 Memory Channels (ID-52)
  - Icom CS-52 Repeater List / DR mode (ID-52)
  - RT Systems YPS-FT5D (FT5DE)
"""

import csv
import io
import math
import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
tk.simpledialog = simpledialog
import threading
import datetime
import json

try:
    import requests
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests"])
    import requests

# ── API & Sources ─────────────────────────────────────────────────────

API_BASE = "https://api-beta.rsgb.online"

# ── RepeaterBook (Rest of World) ──────────────────────────────────────
# Each user needs their own rbuapp_ token from:
#   repeaterbook.com/user/api_apps.php
# Token is stored locally in %APPDATA%\\UKRepeaterExporter\\rb_token.txt.

RB_ROW_URL = "https://www.repeaterbook.com/api/exportROW.php"
RB_NA_URL  = "https://www.repeaterbook.com/api/export.php"
def _config_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "UKRepeaterExporter")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = os.path.dirname(os.path.abspath(
            sys.executable if getattr(sys, "frozen", False) else __file__))
    return d

RB_CONFIG  = os.path.join(_config_dir(), "rb_token.txt")

# Countries available in RepeaterBook ROW (common ones for UK hams travelling)
RB_COUNTRIES = [
    "Ireland", "France", "Germany", "Spain", "Italy", "Netherlands",
    "Belgium", "Switzerland", "Austria", "Portugal", "Denmark", "Norway",
    "Sweden", "Finland", "Poland", "Czech Republic", "Hungary", "Greece",
    "Croatia", "Malta", "Cyprus", "Australia", "New Zealand", "South Africa",
    "Japan", "Canada", "United States",
]

def rb_load_token():
    """Load RepeaterBook token from local config file."""
    try:
        with open(RB_CONFIG, "r") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""

def rb_save_token(token):
    """Save RepeaterBook token to local config file."""
    with open(RB_CONFIG, "w") as f:
        f.write(token.strip())

def fetch_repeaterbook(country, token, contact_email=""):
    """
    Fetch repeaters from RepeaterBook for a given country.
    Uses exportROW.php for international, export.php for US/Canada.
    """
    na_countries = {"United States", "Canada"}
    if country in na_countries:
        url = f"{RB_NA_URL}?country={requests.utils.quote(country)}"
    else:
        url = f"{RB_ROW_URL}?country={requests.utils.quote(country)}"

    headers = {
        "X-RB-App-Token": token,
        "User-Agent": f"UKRepeaterExporter/1.0 (+https://github.com/M0JSX; {contact_email})",
        "Accept": "application/json",
    }

    r = requests.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    data = r.json()

    # RepeaterBook ROW JSON structure: {"count": N, "results": [...]}
    results = data.get("results", data if isinstance(data, list) else [])

    repeaters = []
    for e in results:
        if not isinstance(e, dict):
            continue

        # RepeaterBook field names
        output = _float(e.get("Frequency") or e.get("frequency") or 0)
        input_ = _float(e.get("Input Freq") or e.get("input_freq") or output)
        if output == 0:
            continue

        # Mode flags
        modes = ""
        if e.get("FM Analog") == "1" or e.get("fm_analog") == 1:
            modes += "A"
        if e.get("D-Star") == "1" or e.get("dstar") == 1:
            modes += "D"
        if e.get("DMR") == "1" or e.get("dmr") == 1:
            modes += "M"
        if e.get("System Fusion") == "1" or e.get("system_fusion") == 1:
            modes += "F"
        if e.get("P25") == "1" or e.get("apco_p25") == 1:
            modes += "P"
        if e.get("NXDN") == "1" or e.get("nxdn") == 1:
            modes += "N"
        if e.get("M17") == "1" or e.get("m17") == 1:
            modes += "7"
        if not modes:
            modes = "A"  # default to analogue if no flags

        callsign = (e.get("Callsign") or e.get("callsign") or "").strip()
        ctcss    = str(e.get("CTCSS") or e.get("Uplink Tone") or e.get("uplink_tone") or "").strip()
        lat      = _float(e.get("Lat") or e.get("latitude") or 0)
        lon      = _float(e.get("Long") or e.get("longitude") or 0)
        location = (e.get("Nearest City") or e.get("nearest_city") or
                    e.get("Landmark") or e.get("landmark") or "").strip()
        region   = (e.get("State") or e.get("state") or
                    e.get("Region") or e.get("region") or country).strip()

        repeaters.append({
            "callsign": callsign,
            "band":     "",
            "channel":  "",
            "output":   output,
            "input":    input_,
            "modes":    modes,
            "locator":  "",
            "location": location,
            "region":   region,
            "ctcss":    ctcss,
            "keeper":   "",
            "lat":      lat,
            "lon":      lon,
            "type":     "AV" if "A" in modes else "DV",
            "fac":      True,
        })
    return repeaters

SOURCES = [
    ("All Repeaters + Gateways", [f"{API_BASE}/all/systems"]),
    ("2m Only",                  [f"{API_BASE}/band/2m"]),
    ("70cm Only",                [f"{API_BASE}/band/70cm"]),
    ("23cm Only",                [f"{API_BASE}/band/23cm"]),
    ("6m Only",                  [f"{API_BASE}/band/6m"]),
    ("4m Only",                  [f"{API_BASE}/band/4m"]),
]

API_HEADERS = {
    "User-Agent": "UKRepeaterExporter/1.0",
    "Accept": "application/json",
}

CSV_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
    "Referer": "https://ukrepeater.net/csvfiles.html",
}

CHANNELS_PER_GROUP = 99

# ── Helpers ───────────────────────────────────────────────────────────

def _float(s):
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0

def freq_str(f, dp=6):
    return f"{f:.{dp}f}"

def safe_name(s, n):
    return s.replace(",", "")[:n].strip()

def _clean(s, maxlen):
    for ch in [",", "'", '"', "/", "<", ">", "&", "\\"]:
        s = s.replace(ch, "")
    s = " ".join(s.split()).strip()
    return s[:maxlen]

# ── Maidenhead ────────────────────────────────────────────────────────

def maidenhead_to_latlon(loc):
    loc = loc.upper().strip()
    if len(loc) < 4:
        return None, None
    try:
        lon = (ord(loc[0]) - ord('A')) * 20 - 180
        lat = (ord(loc[1]) - ord('A')) * 10 - 90
        lon += int(loc[2]) * 2
        lat += int(loc[3]) * 1
        if len(loc) >= 6:
            lon += (ord(loc[4]) - ord('A')) * (2 / 24)
            lat += (ord(loc[5]) - ord('A')) * (1 / 24)
        else:
            lon += 1
            lat += 0.5
        return lat, lon
    except Exception:
        return None, None

def distance_km(lat1, lon1, lat2, lon2):
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

# ── Mode helpers ──────────────────────────────────────────────────────
# ukrepeater.net / ETCC API mode flag chars (modeCodes array):
#   A=Analogue FM, D=D-Star, M=DMR, F=C4FM/Fusion, P=P25,
#   N=NXDN, T=TV, E=Tetra, X=AX.25, 7=M17, S=DSB

def has_flag(r, *flags):
    m = r["modes"].upper()
    return any(f in m for f in flags)

def is_analogue(r): return has_flag(r, "A")
def is_dstar(r):    return has_flag(r, "D")
def is_dmr(r):      return has_flag(r, "M")
def is_fusion(r):   return has_flag(r, "F")
def is_p25(r):      return has_flag(r, "P")
def is_nxdn(r):     return has_flag(r, "N")
def is_digital(r):  return has_flag(r, "D", "M", "F", "P", "N", "7", "E")

def has_ctcss(r):
    c = str(r["ctcss"]).strip()
    return c not in ("", "0", "0.0", "N/A", "NONE", "-", "None")

def ctcss_hz(r):
    import re
    raw = re.sub(r"[^0-9.]", "", str(r["ctcss"]))
    try:
        return f"{float(raw):.1f}"
    except ValueError:
        return raw

# ── Band plan ─────────────────────────────────────────────────────────

UK_VALID_OFFSETS = {
    (144.0,  148.0):  0.600,
    (430.0,  435.0):  1.600,
    (435.0,  440.0):  9.000,
    (50.0,   51.0):   0.500,
    (70.0,   70.5):   0.500,
    (1240.0, 1300.0): 6.000,
}

def _band_for(freq):
    if 144.0  <= freq < 148.0:  return "2m"
    if 430.0  <= freq < 440.0:  return "70cm"
    if 50.0   <= freq < 54.0:   return "6m"
    if 70.0   <= freq < 71.0:   return "4m"
    if 1240.0 <= freq < 1300.0: return "23cm"
    return None

def _band_standard_offset(out):
    for (lo, hi), off in UK_VALID_OFFSETS.items():
        if lo <= out < hi:
            return off
    return None

def is_cross_band(out, inp):
    bo, bi = _band_for(out), _band_for(inp)
    return bo is not None and bi is not None and bo != bi

def standard_offset_mhz(out, inp):
    """
    Return offset in MHz.
    - If the API provided a meaningful rx frequency (raw offset > 0): trust it entirely.
    - If rx == tx (API only provided output frequency): derive from UK band plan.
    """
    raw = abs(inp - out)
    if raw > 0.0001:
        # API gave us real rx data — use it as-is, no correction
        return raw
    # rx == tx: API didn't provide input freq, derive from band plan
    return _band_standard_offset(out) or 0.0

def cs52_dup(out, inp):
    raw = abs(inp - out)
    # Cross-band can't be represented in CS-52
    if raw > 0.0001 and is_cross_band(out, inp):
        return "OFF"
    # If API gave real rx data, use direction from raw data
    if raw > 0.0001:
        return "DUP+" if inp > out else "DUP-"
    # API only gave output freq — derive direction from band plan
    if 144.0  <= out < 148.0:  return "DUP-"
    if 430.0  <= out < 435.0:  return "DUP+"
    if 435.0  <= out < 440.0:  return "DUP-"
    if 1240.0 <= out < 1300.0: return "DUP-"
    if 50.0   <= out < 51.0:   return "DUP+"
    if 70.0   <= out < 70.5:   return "DUP+"
    return "OFF"

def rt_dir(out, inp):
    if is_cross_band(out, inp):
        return "Split"
    if abs(inp - out) < 0.0001:
        return "Simplex"
    return "Plus" if inp > out else "Minus"

# ── Fetch: RSGB ETCC API ──────────────────────────────────────────────

def fetch_repeaters(url):
    r = requests.get(url, headers=API_HEADERS, timeout=30)
    r.raise_for_status()
    data = r.json()
    entries = data if isinstance(data, list) else data.get("data", data.get("results", [data]))

    repeaters = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        tx_hz = e.get("tx", 0)
        rx_hz = e.get("rx", 0)
        if not tx_hz:
            continue
        tx = tx_hz / 1_000_000
        rx = rx_hz / 1_000_000 if rx_hz else tx
        mode_codes = e.get("modeCodes", [])
        modes = "".join(mode_codes) if isinstance(mode_codes, list) else str(mode_codes)
        locator = e.get("locator", "")
        lat, lon = maidenhead_to_latlon(locator) if locator else (0.0, 0.0)
        if lat is None:
            lat, lon = 0.0, 0.0
        ctcss = e.get("ctcss", "")
        repeaters.append({
            "callsign": e.get("repeater", ""),
            "band":     e.get("band", ""),
            "channel":  str(e.get("channel", "")),
            "output":   tx,
            "input":    rx,
            "modes":    modes,
            "locator":  locator,
            "location": e.get("town", ""),
            "region":   e.get("region", e.get("area", "")),
            "ctcss":    str(ctcss) if ctcss else "",
            "keeper":   e.get("keeperCallsign", ""),
            "lat":      lat,
            "lon":      lon,
            "type":     e.get("type", ""),
            "fac":      e.get("fac", True),
        })
    return repeaters

# ── Fetch: CSV lat/lon supplement ────────────────────────────────────

def fetch_latlon_from_csv():
    coords = {}
    session = requests.Session()
    try:
        session.get("https://ukrepeater.net/csvfiles.html",
                    headers=CSV_HEADERS, timeout=10)
    except Exception:
        pass
    for band in ["2M", "70CM", "23CM", "6M", "4M"]:
        try:
            url = f"https://ukrepeater.net/csvcreate1.php?band={band}"
            r = session.get(url, headers=CSV_HEADERS, timeout=20)
            r.raise_for_status()
            text = r.text.replace("\r\n", "\n").replace("\r", "\n")
            lines = [l for l in text.split("\n") if l.strip()]
            if not lines:
                continue
            first = next(csv.reader([lines[0]]))
            header_words = {"CALLSIGN", "REPEATER", "TX", "RX", "OUTPUT", "INPUT", "BAND"}
            has_header = first[0].strip().upper() in header_words
            if has_header:
                reader = csv.DictReader(io.StringIO(text))
                fm = {f.strip().upper(): f for f in (reader.fieldnames or [])}
                def gcol(row, *keys):
                    for k in keys:
                        if k in fm:
                            return row.get(fm[k], "").strip()
                    return ""
                for row in reader:
                    cs = gcol(row, "CALLSIGN", "REPEATER")
                    lat = _float(gcol(row, "LAT", "LATITUDE"))
                    lon = _float(gcol(row, "LON", "LONG", "LNG", "LONGITUDE"))
                    if cs and (lat or lon):
                        coords[cs.upper().replace(" ", "")] = (lat, lon)
            else:
                for row in csv.reader(io.StringIO(text)):
                    if len(row) > 14:
                        cs = row[0].strip()
                        lat = _float(row[13])
                        lon = _float(row[14])
                        if cs and (lat or lon):
                            coords[cs.upper().replace(" ", "")] = (lat, lon)
        except Exception:
            continue
    return coords

# ── CS-52 helpers ─────────────────────────────────────────────────────

def _module_letter(r):
    f = r["output"]
    if 144  <= f < 148:  return "B"
    if 430  <= f < 440:  return "C"
    if 1240 <= f < 1300: return "A"
    return "C"

def _rpt_callsign(r, suffix):
    raw = (r["callsign"] or r["keeper"]).replace(" ", "")
    # Strip any hyphen-suffix that some D-Star entries carry in the ETCC data
    # e.g. "GB7IC-C" → "GB7IC", "GB7SF-D" → "GB7SF"
    # The module letter is determined by band, not the callsign suffix
    import re as _re
    cs = _re.sub(r"-[A-Z]$", "", raw)[:7]
    if not cs:
        return ""
    if is_dstar(r):
        return cs.ljust(7) + suffix
    return cs

def _cs52_common(r, tone_mode="TONE"):
    mode = "DV" if is_dstar(r) else "FM"
    if _is_simplex(r):
        # Simplex (gateway/node): DUP- with 0 offset
        dup = "DUP-"
        off = "0.000000"
    elif is_dstar(r):
        # D-Star duplex: DUP- with actual offset
        dup = "DUP-"
        off = freq_str(standard_offset_mhz(r["output"], r["input"]))
    else:
        dup = cs52_dup(r["output"], r["input"])
        off = "0.000000" if dup == "OFF" else freq_str(standard_offset_mhz(r["output"], r["input"]))
    if is_dstar(r):
        tone, tfq = "", ""
    elif has_ctcss(r):
        tone = tone_mode
        tfq  = f"{ctcss_hz(r)}Hz"
    else:
        tone, tfq = "OFF", "88.5Hz"
    rpt1use = "YES"
    has_pos = r["lat"] != 0.0 or r["lon"] != 0.0
    position   = "Approximate" if has_pos else "None"
    utc_offset = "0:00"        if has_pos else "--:--"
    lat = f"{r['lat']:.6f}"
    lon = f"{r['lon']:.6f}"
    return dup, off, mode, tone, tfq, rpt1use, position, utc_offset, lat, lon

# ── Export: CS-52 Memory Channels ─────────────────────────────────────

def _mem_group(r, radio="id52"):
    """Group name by band. radio='ic705' includes 10m, excludes 4m."""
    f = r["output"]
    if 28.0   <= f < 30.0:   return "10m FM"
    if 50.0   <= f < 54.0:   return "6m FM"
    if 70.0   <= f < 71.0:   return "4m FM"
    if 144.0  <= f < 148.0:  return "VHF FM"
    if 430.0  <= f < 440.0:  return "UHF FM"
    if 1240.0 <= f < 1300.0: return "23cm FM"
    return "Other FM"

def _mem_name(r):
    cs  = (r["callsign"] or r["keeper"]).replace(" ", "").replace(",", "")
    loc = _clean(r["location"], 16)   # strips apostrophes, quotes, slashes etc.
    name = f"{cs}-{loc}" if cs and loc else (cs or loc)
    return name[:16]

def _is_simplex(r):
    """True if the API reports rx == tx (simplex/gateway), False if duplex repeater."""
    return abs(r["output"] - r["input"]) < 0.0001

def _mem_dup(r):
    if _is_simplex(r):
        # Simplex entries (gateways, nodes): DUP- with 0 offset
        # so CS-52 accepts the callsign field
        return "DUP-"
    return cs52_dup(r["output"], r["input"])

def _mem_offset(r):
    if _is_simplex(r):
        return "0.000000"
    dup = _mem_dup(r)
    if dup == "OFF":
        return "0.000000"
    return freq_str(standard_offset_mhz(r["output"], r["input"]))

def export_cs52_memories(rpts, tone_mode="TONE"):
    """tone_mode: 'TONE' = encode only, 'TSQL' = encode + decode."""
    # FM only, no cross-band, no digital — sorted by callsign within each band group
    groups = {}
    for r in rpts:
        if is_cross_band(r["output"], r["input"]):
            continue
        if is_digital(r):
            continue
        g = _mem_group(r)
        groups.setdefault(g, []).append(r)
    for g in groups:
        groups[g].sort(key=lambda r: r["callsign"].upper())

    # ID-52: VHF/UHF only — no 10m
    GROUP_ORDER = ["VHF FM", "UHF FM", "6m FM", "4m FM", "23cm FM"]

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([
        "Group No", "Group Name", "CH No", "Name", "Frequency", "Dup", "Offset", "TS",
        "Mode", "SKIP", "TONE", "Repeater Tone", "TSQL Frequency", "DTCS Code",
        "DTCS Polarity", "DV SQL", "DV CSQL Code", "Your Call Sign",
        "RPT1 Call Sign", "RPT2 Call Sign"
    ])

    group_no = 0
    for group_name in GROUP_ORDER:
        rpts_in_group = groups.get(group_name, [])
        if not rpts_in_group:
            continue
        chunks = [rpts_in_group[i:i + CHANNELS_PER_GROUP]
                  for i in range(0, len(rpts_in_group), CHANNELS_PER_GROUP)]
        for chunk_idx, chunk in enumerate(chunks):
            label = group_name if len(chunks) == 1 else f"{group_name} ({chunk_idx + 1})"
            for ch_no, r in enumerate(chunk):
                dup  = _mem_dup(r)
                off  = _mem_offset(r)
                if has_ctcss(r):
                    tone = tone_mode          # TONE or TSQL
                    tfq  = f"{ctcss_hz(r)}Hz"
                    tsql = tfq if tone_mode == "TSQL" else ""
                else:
                    tone, tfq, tsql = "OFF", "88.5Hz", ""
                w.writerow([
                    f"{group_no:02d}", label,
                    f"{ch_no:02d}", _mem_name(r),
                    freq_str(r["output"]),
                    dup, off, "12.5kHz", "FM", "OFF",
                    tone, tfq, tsql,
                    "023", "BOTH N", "", "", "", "", "",
                ])
            group_no += 1
    return out.getvalue()

# ── Export: CS-705 Memory Channels ───────────────────────────────────
# Same column format as CS-52 (confirmed by OE4DNS Austrian codeplug project).
# Differences from CS-52:
#   - 100 channels per group (vs 99 for CS-52)
#   - IC-705 covers HF/6m/2m/70cm — same bands as ETCC data so no extra groups needed
#   - Group numbering same 2-digit zero-padded format

def export_cs705_memories(rpts, tone_mode="TONE"):
    """CS-705 Memory Channels — identical format to CS-52 but 100 channels per group."""
    groups = {}
    for r in rpts:
        if is_cross_band(r["output"], r["input"]):
            continue
        if is_digital(r):
            continue
        g = _mem_group(r)
        groups.setdefault(g, []).append(r)
    for g in groups:
        groups[g].sort(key=lambda r: r["callsign"].upper())

    # IC-705: 10m, 6m, 2m, 70cm, 23cm — no 4m
    GROUP_ORDER = ["10m FM", "6m FM", "VHF FM", "UHF FM", "23cm FM"]

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([
        "Group No", "Group Name", "CH No", "Name", "Frequency", "Dup", "Offset", "TS",
        "Mode", "SKIP", "TONE", "Repeater Tone", "TSQL Frequency", "DTCS Code",
        "DTCS Polarity", "DV SQL", "DV CSQL Code", "Your Call Sign",
        "RPT1 Call Sign", "RPT2 Call Sign"
    ])

    group_no = 0
    for group_name in GROUP_ORDER:
        rpts_in_group = groups.get(group_name, [])
        if not rpts_in_group:
            continue
        # CS-705: 100 channels per group
        chunks = [rpts_in_group[i:i + 100]
                  for i in range(0, len(rpts_in_group), 100)]
        for chunk_idx, chunk in enumerate(chunks):
            label = group_name if len(chunks) == 1 else f"{group_name} ({chunk_idx + 1})"
            for ch_no, r in enumerate(chunk):
                dup  = _mem_dup(r)
                off  = _mem_offset(r)
                if has_ctcss(r):
                    tone = tone_mode
                    tfq  = f"{ctcss_hz(r)}Hz"
                    tsql = tfq if tone_mode == "TSQL" else ""
                else:
                    tone, tfq, tsql = "OFF", "88.5Hz", ""
                w.writerow([
                    f"{group_no:02d}", label,
                    f"{ch_no:02d}", _mem_name(r),
                    freq_str(r["output"]),
                    dup, off, "12.5kHz", "FM", "OFF",
                    tone, tfq, tsql,
                    "023", "BOTH N", "", "", "", "", "",
                ])
            group_no += 1
    return out.getvalue()


# CS-705 Repeater List (DR) — same format as CS-52 repeater list
def export_cs705_rgl(rpts, tone_mode="TONE", group_name="UK Repeaters"):
    """CS-705 Digital Repeater List — identical format to CS-52 RGL."""
    return export_cs52_rgl(rpts, tone_mode, group_name)


# ── Export: CS-52 Repeater List (DR) ─────────────────────────────────

def export_cs52_rgl(rpts, tone_mode="TONE", group_name="UK Repeaters"):
    """tone_mode: 'TONE' = encode only, 'TSQL' = encode + decode."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Group No", "Group Name", "Name", "Sub Name",
                "Repeater Call Sign", "Gateway Call Sign",
                "Frequency", "Dup", "Offset", "Mode", "TONE", "Repeater Tone",
                "RPT1USE", "Position", "Latitude", "Longitude", "UTC Offset"])
    for r in rpts:
        if is_cross_band(r["output"], r["input"]):
            continue
        dup, off, mode, tone, tfq, rpt1use, position, utc_offset, lat, lon = _cs52_common(r, tone_mode)
        name    = _clean(r["location"], 16)
        subname = _clean(r["region"],   4)
        rpt1    = _rpt_callsign(r, _module_letter(r))
        rpt2    = _rpt_callsign(r, "G") if is_dstar(r) else ""
        w.writerow([
            1, group_name,
            name, subname,
            rpt1, rpt2,
            freq_str(r["output"]),
            dup, off, mode, tone, tfq,
            rpt1use, position, lat, lon, utc_offset,
        ])
    return out.getvalue()

# ── Export: RT Systems YPS-FT5D ───────────────────────────────────────

FT5DE_MAX_CHANNELS = 900  # channels 1-900 in RT Systems (0-899 on radio)

# RT Systems YPS-FT5D uses tab-separated values with 49 columns.
# Confirmed from real FT5DE export file analysis.

def _ft5_offset_str(out, inp):
    """Format offset: '600 kHz', '9.00 MHz', or ' ' for simplex."""
    raw = round(abs(inp - out), 2)
    if raw < 0.0001:
        return " "
    if raw < 1.0:
        return f"{round(raw * 1000):.0f} kHz"
    return f"{raw:.2f} MHz"

def _ft5_mode(r):
    """Operating Mode: DN for digital (C4FM/D-Star), FM for analogue."""
    if is_fusion(r) or is_dstar(r):
        return "DN"
    return "FM"

def _ft5_ams(r):
    """AMS On when repeater supports both analogue and C4FM."""
    return "On" if (is_fusion(r) and is_analogue(r)) else "Off"

def export_rtsystems_ft5d(rpts, tone_mode="TONE"):
    """
    RT Systems YPS-FT5D — tab-separated, 49 columns, save as .tab.
    Matched exactly to real FT5DE export file.
    """
    rpts = sorted(rpts, key=lambda r: r["callsign"].upper())
    if len(rpts) > FT5DE_MAX_CHANNELS:
        rpts = rpts[:FT5DE_MAX_CHANNELS]

    TAB = "\t"
    CRLF = "\r\n"

    header = TAB.join([
        "Channel Number", "Receive Frequency", "Transmit Frequency",
        "Offset Frequency", "Offset Direction", "Operating Mode", "AMS", "Name",
        "Tone Mode", "CTCSS", "DCS", "DCS Polarity", "RX DGID", "TX DGID",
        "User CTCSS", "Tx Power", "Skip", "Step", "Attenuator", "S-Meter Squelch",
        "Bell", "Half Dev", "Clock Shift", "Local",
        "UK Simple", "Lancaster",
        "BANK 4", "BANK 5", "BANK 6", "BANK 7", "BANK 8", "BANK 9",
        "BANK10", "BANK11", "BANK12", "BANK13", "BANK14", "BANK15", "BANK16",
        "BANK17", "BANK18", "BANK19", "BANK20", "BANK21", "BANK22", "BANK23",
        "BANK24", "Comment", "",
    ])

    rows = [header]

    for i, r in enumerate(rpts):
        mode      = _ft5_mode(r)
        ams       = _ft5_ams(r)
        rx_freq   = f"{r['output']:.5f}"
        tx_freq   = f"{r['input']:.5f}"
        offset    = _ft5_offset_str(r["output"], r["input"])
        direction = rt_dir(r["output"], r["input"])

        if has_ctcss(r):
            tmode = "Tone" if tone_mode == "TONE" else "T Sql"
            ctcss = f"{ctcss_hz(r)} Hz"
        else:
            tmode = "None"
            ctcss = "100.0 Hz"

        name    = safe_name(r["callsign"], 16)
        comment = safe_name(r["location"], 40)
        if is_cross_band(r["output"], r["input"]):
            comment = f"X-BAND {comment}"

        fields = [
            str(i + 1), rx_freq, tx_freq,
            offset, direction, mode, ams, name,
            tmode, ctcss,
            "023", "RN-TN", "00", "00", "1600 Hz",
            "High (5 W)", "Off", "Auto",
            "Off", "Off", "Off", "Off", "Off", "Off",
            "Off", "Off",
            "Off", "Off", "Off", "Off", "Off", "Off",
            "Off", "Off", "Off", "Off", "Off", "Off", "Off",
            "Off", "Off", "Off", "Off", "Off", "Off", "Off",
            "Off",
            comment, "",
        ]
        rows.append(TAB.join(fields))

    return CRLF.join(rows) + CRLF

# ── Filter ────────────────────────────────────────────────────────────

def filter_rpts(rpts, bands, modes, entry_types, search, locator, radius_km):
    home_lat, home_lon = None, None
    if locator and radius_km:
        home_lat, home_lon = maidenhead_to_latlon(locator)

    def band_match(r):
        if not bands:
            return True
        f = r["output"]
        checks = {
            "2m":   144  <= f < 148,
            "70cm": 430  <= f < 440,
            "6m":   50   <= f < 54,
            "4m":   70   <= f < 71,
            "23cm": 1240 <= f < 1300,
        }
        return any(checks.get(b, False) for b in bands)

    def mode_match(r):
        if not modes:
            return True
        checks = {
            "Analogue FM":   is_analogue(r) and not is_digital(r),
            "D-Star":        is_dstar(r),
            "DMR":           is_dmr(r),
            "C4FM / Fusion": is_fusion(r),
            "P25":           is_p25(r),
            "NXDN":          is_nxdn(r),
            "M17":           has_flag(r, "7"),
            "Multimode":     is_digital(r) and is_analogue(r),
        }
        return any(checks.get(m, False) for m in modes)

    def type_match(r):
        if not entry_types:
            return True
        t = r.get("type", "").upper()
        cat = t[1] if len(t) >= 2 else ""
        checks = {
            "Repeaters": cat in ("V", "M", "X", "L") or t in ("RN", "DD", "TV"),
            "Gateways":  cat == "G",
            "Beacons":   t in ("BN",),
            "Packet":    cat in ("P",) or t in ("PN", "AP"),
        }
        return any(checks.get(et, False) for et in entry_types)

    result = []
    for r in rpts:
        if not band_match(r):
            continue
        if not mode_match(r):
            continue
        if not type_match(r):
            continue
        if search:
            q = search.lower()
            if not any(q in str(r[k]).lower()
                       for k in ("callsign", "location", "locator", "region", "keeper")):
                continue
        if home_lat is not None and r["lat"] and r["lon"]:
            if distance_km(home_lat, home_lon, r["lat"], r["lon"]) > radius_km:
                continue
        result.append(r)
    return result

def download_csv(content, filename):
    a_path = filedialog.asksaveasfilename(
        defaultextension=".csv",
        initialfile=filename,
        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
    )
    if not a_path:
        return None
    with open(a_path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    return a_path

# ── UI ────────────────────────────────────────────────────────────────

BG    = "#1e1e2e"
CARD  = "#2a2a3e"
ACC   = "#7c3aed"
FG    = "#e2e8f0"
DIM   = "#94a3b8"
ENTRY = "#0f172a"

BAND_OPTIONS = ["2m", "70cm", "6m", "4m", "23cm"]
MODE_OPTIONS = ["Analogue FM", "D-Star", "DMR", "C4FM / Fusion", "P25", "NXDN", "M17", "Multimode"]
TYPE_OPTIONS = ["Repeaters", "Gateways", "Beacons", "Packet"]


class CheckGroup(ttk.Frame):
    def __init__(self, parent, label, options, callback, **kw):
        super().__init__(parent, style="Card.TFrame", **kw)
        ttk.Label(self, text=label, style="Card.TLabel",
                  font=("Segoe UI", 9, "bold"), width=8).pack(side="left", padx=(0, 6))
        self.vars = {}
        for opt in options:
            v = tk.BooleanVar(value=False)
            cb = tk.Checkbutton(self, text=opt, variable=v,
                                bg=CARD, fg=FG, selectcolor=ACC,
                                activebackground=CARD, activeforeground=FG,
                                font=("Segoe UI", 9), command=callback)
            cb.pack(side="left", padx=(0, 8))
            self.vars[opt] = v

    def selected(self):
        return {k for k, v in self.vars.items() if v.get()}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("UK Repeater CSV Exporter")
        self.geometry("1050x720")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.all_rpts = []
        self.filtered_rpts = []
        self._setup_styles()
        self._build_ui()

    def _setup_styles(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TFrame",       background=BG)
        s.configure("Card.TFrame",  background=CARD)
        s.configure("TLabel",       background=BG,   foreground=FG,  font=("Segoe UI", 10))
        s.configure("Dim.TLabel",   background=BG,   foreground=DIM, font=("Segoe UI", 9))
        s.configure("Card.TLabel",  background=CARD, foreground=FG,  font=("Segoe UI", 10))
        s.configure("Head.TLabel",  background=BG,   foreground=FG,  font=("Segoe UI", 13, "bold"))
        s.configure("TCombobox",    fieldbackground=ENTRY, background=ENTRY,
                    foreground=FG, selectbackground=ACC, selectforeground=FG)
        s.configure("TEntry",       fieldbackground=ENTRY, foreground=FG, insertcolor=FG)
        s.configure("Accent.TButton", background=ACC, foreground=FG,
                    font=("Segoe UI", 10, "bold"), padding=6)
        s.map("Accent.TButton",
              background=[("active", "#6d28d9"), ("disabled", "#374151")],
              foreground=[("disabled", "#6b7280")])
        s.configure("Treeview", background=ENTRY, foreground=FG,
                    fieldbackground=ENTRY, rowheight=22, font=("Segoe UI", 9))
        s.configure("Treeview.Heading", background=CARD, foreground=DIM,
                    font=("Segoe UI", 9, "bold"))
        s.map("Treeview", background=[("selected", ACC)])
        s.configure("TProgressbar", troughcolor=ENTRY, background=ACC)

    def _build_ui(self):
        # Header
        hdr = ttk.Frame(self)
        hdr.pack(fill="x", padx=12, pady=(12, 4))
        ttk.Label(hdr, text="📡  UK Repeater CSV Exporter", style="Head.TLabel").pack(side="left")
        self.status_lbl = ttk.Label(hdr, text="", style="Dim.TLabel")
        self.status_lbl.pack(side="right")

        # Source notebook — UK vs International
        nb = ttk.Notebook(self)
        nb.pack(fill="x", padx=12, pady=4)

        # ── Tab 1: UK (RSGB ETCC) ─────────────────────────────────────
        uk_tab = ttk.Frame(nb, style="Card.TFrame", padding=10)
        nb.add(uk_tab, text="  🇬🇧  UK (RSGB ETCC)  ")

        ttk.Label(uk_tab, text="Source:", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.src_var = tk.StringVar(value=SOURCES[0][0])
        ttk.Combobox(uk_tab, textvariable=self.src_var,
                     values=[s[0] for s in SOURCES],
                     state="readonly", width=26).grid(row=0, column=1, sticky="w")
        self.fetch_btn = ttk.Button(uk_tab, text="⬇  Fetch Live Data",
                                    style="Accent.TButton", command=self._fetch)
        self.fetch_btn.grid(row=0, column=2, padx=(12, 0))
        self.fetch_lbl = ttk.Label(uk_tab,
                                   text="Click 'Fetch Live Data' to pull from RSGB ETCC API",
                                   style="Dim.TLabel")
        self.fetch_lbl.grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.prog = ttk.Progressbar(uk_tab, mode="indeterminate", length=180)
        self.prog.grid(row=1, column=3, padx=(12, 0), pady=(4, 0))
        self.prog.grid_remove()

        # ── Tab 2: International (RepeaterBook) ───────────────────────
        rb_tab = ttk.Frame(nb, style="Card.TFrame", padding=10)
        nb.add(rb_tab, text="  🌍  International (RepeaterBook)  ")

        ttk.Label(rb_tab, text="Country:", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.rb_country_var = tk.StringVar(value=RB_COUNTRIES[0])
        ttk.Combobox(rb_tab, textvariable=self.rb_country_var,
                     values=RB_COUNTRIES, state="readonly", width=26).grid(row=0, column=1, sticky="w")
        self.rb_fetch_btn = ttk.Button(rb_tab, text="⬇  Fetch Country",
                                       style="Accent.TButton", command=self._fetch_rb)
        self.rb_fetch_btn.grid(row=0, column=2, padx=(12, 0))

        ttk.Label(rb_tab, text="API Token:", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(8, 0))
        self.rb_token_var = tk.StringVar(value=rb_load_token())
        rb_token_e = ttk.Entry(rb_tab, textvariable=self.rb_token_var, width=36, show="*")
        rb_token_e.grid(row=1, column=1, sticky="w", pady=(8, 0))
        ttk.Button(rb_tab, text="Save", style="Accent.TButton",
                   command=lambda: (rb_save_token(self.rb_token_var.get()),
                                    self.rb_status_lbl.configure(text="✓ Token saved"))).grid(
            row=1, column=2, padx=(12, 0), pady=(8, 0))

        self.rb_status_lbl = ttk.Label(rb_tab,
            text="Enter your rbuapp_ token from repeaterbook.com/user/api_apps.php",
            style="Dim.TLabel")
        self.rb_status_lbl.grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))

        ttk.Label(rb_tab,
            text="Data courtesy of RepeaterBook.com",
            style="Dim.TLabel").grid(row=3, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # Filter panel
        flt_f = ttk.Frame(self, style="Card.TFrame", padding=10)
        flt_f.pack(fill="x", padx=12, pady=4)
        ttk.Label(flt_f, text="Filters", style="Card.TLabel",
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))

        self.band_grp = CheckGroup(flt_f, "Band:", BAND_OPTIONS, self._apply_filters)
        self.band_grp.pack(fill="x", pady=(0, 4))
        self.mode_grp = CheckGroup(flt_f, "Mode:", MODE_OPTIONS, self._apply_filters)
        self.mode_grp.pack(fill="x", pady=(0, 4))
        self.type_grp = CheckGroup(flt_f, "Type:", TYPE_OPTIONS, self._apply_filters)
        self.type_grp.pack(fill="x", pady=(0, 4))

        # Tone mode toggle
        tone_row = ttk.Frame(flt_f, style="Card.TFrame")
        tone_row.pack(fill="x", pady=(0, 4))
        ttk.Label(tone_row, text="CTCSS:", style="Card.TLabel",
                  font=("Segoe UI", 9, "bold"), width=8).pack(side="left", padx=(0, 6))
        self.tone_var = tk.StringVar(value="TONE")
        for val, label in [("TONE", "Tone (encode only)"), ("TSQL", "T-SQL (encode + decode)")]:
            tk.Radiobutton(tone_row, text=label, variable=self.tone_var, value=val,
                           bg=CARD, fg=FG, selectcolor=ACC,
                           activebackground=CARD, activeforeground=FG,
                           font=("Segoe UI", 9)).pack(side="left", padx=(0, 16))

        row3 = ttk.Frame(flt_f, style="Card.TFrame")
        row3.pack(fill="x", pady=(0, 4))
        ttk.Label(row3, text="Search:", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.srch_var = tk.StringVar()
        ttk.Entry(row3, textvariable=self.srch_var, width=18).pack(side="left", padx=(0, 16))
        self.srch_var.trace_add("write", lambda *_: self._apply_filters())
        ttk.Label(row3, text="Near locator:", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.loc_var = tk.StringVar()
        ttk.Entry(row3, textvariable=self.loc_var, width=8).pack(side="left", padx=(0, 4))
        ttk.Label(row3, text="within", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.rad_var = tk.StringVar(value="100")
        ttk.Entry(row3, textvariable=self.rad_var, width=5).pack(side="left", padx=(0, 4))
        ttk.Label(row3, text="km", style="Card.TLabel").pack(side="left")
        self.loc_var.trace_add("write", lambda *_: self._apply_filters())
        self.rad_var.trace_add("write", lambda *_: self._apply_filters())

        ttk.Label(flt_f, text="Tip: leave unchecked to include all. Tick to narrow down.",
                  style="Dim.TLabel").pack(anchor="w")
        self.count_lbl = ttk.Label(flt_f, text="", style="Dim.TLabel")
        self.count_lbl.pack(anchor="w", pady=(4, 0))

        # Preview table
        tree_f = ttk.Frame(self)
        tree_f.pack(fill="both", expand=True, padx=12, pady=4)
        cols = ("Callsign", "Output MHz", "Input MHz", "CTCSS", "Dir", "Modes", "Band", "Type", "Locator", "Location")
        self.tree = ttk.Treeview(tree_f, columns=cols, show="headings", selectmode="none")
        widths = (80, 90, 90, 65, 55, 70, 55, 55, 70, 160)
        for col, w in zip(cols, widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, minwidth=w, stretch=(col == "Location"))
        vsb = ttk.Scrollbar(tree_f, orient="vertical",   command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_f, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)

        # Export panel
        exp_f = ttk.Frame(self, style="Card.TFrame", padding=10)
        exp_f.pack(fill="x", padx=12, pady=(4, 12))
        ttk.Label(exp_f, text="Export:", style="Card.TLabel",
                  font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 12))
        self.exp_btns = []
        for label, cmd in [
            ("Icom ID-52\nMemory Channels",    self._exp_cs52_memories),
            ("Icom ID-52\nRepeater List (DR)", self._exp_cs52_rgl),
            ("Yaesu FT5DE\nRT Systems YPS-FT5D", self._exp_rt_ft5d),
            ("Debug Sample",                   self._exp_debug),
        ]:
            b = ttk.Button(exp_f, text=label, style="Accent.TButton",
                           command=cmd, state="disabled")
            b.pack(side="left", padx=4)
            self.exp_btns.append(b)
        self.exp_lbl = ttk.Label(exp_f, text="", style="Dim.TLabel")
        self.exp_lbl.pack(side="left", padx=(12, 0))

    # ── Fetch ─────────────────────────────────────────────────────────

    def _fetch_rb(self):
        """Fetch from RepeaterBook for the selected country."""
        token = self.rb_token_var.get().strip()
        if not token:
            messagebox.showerror("No Token",
                "Please enter your RepeaterBook API token.\n\nGet one at: repeaterbook.com/user/api_apps.php")
            return
        country = self.rb_country_var.get()
        self.rb_fetch_btn.configure(state="disabled")
        self.rb_status_lbl.configure(text=f"Fetching {country} from RepeaterBook…")
        self.prog.grid()
        self.prog.start(10)

        def worker():
            try:
                rpts = fetch_repeaterbook(country, token)
                if not rpts:
                    self.after(0, self._fetch_rb_err,
                               f"No repeaters found for {country}.")
                    return
                self.after(0, self._fetch_rb_ok, rpts, country)
            except requests.HTTPError as e:
                if e.response is not None and e.response.status_code == 401:
                    self.after(0, self._fetch_rb_err,
                               "Authentication failed — check your API token.")
                elif e.response is not None and e.response.status_code == 403:
                    self.after(0, self._fetch_rb_err,
                               "Access denied — your token may not have api.export_row scope.")
                else:
                    self.after(0, self._fetch_rb_err, str(e))
            except Exception as e:
                self.after(0, self._fetch_rb_err, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_rb_ok(self, rpts, country):
        self.prog.stop()
        self.prog.grid_remove()
        self.all_rpts = rpts
        now = datetime.datetime.now().strftime("%H:%M:%S")
        with_coords = sum(1 for r in rpts if r["lat"] != 0.0 or r["lon"] != 0.0)
        self.rb_status_lbl.configure(
            text=f"✓ {len(rpts)} entries from {country} at {now} | {with_coords} with GPS  —  Data courtesy of RepeaterBook.com")
        self.status_lbl.configure(text=f"{len(rpts)} loaded")
        self.rb_fetch_btn.configure(state="normal")
        self._apply_filters()

    def _fetch_rb_err(self, msg):
        self.prog.stop()
        self.prog.grid_remove()
        self.rb_fetch_btn.configure(state="normal")
        self.rb_status_lbl.configure(text=f"⚠  {msg}")
        messagebox.showerror("RepeaterBook fetch failed", msg)

    def _fetch(self):
        src_name = self.src_var.get()
        urls  = next(u for n, u in SOURCES if n == src_name)
        label = src_name
        self.fetch_btn.configure(state="disabled")
        self.fetch_lbl.configure(text=f"Fetching {label}…")
        self.prog.grid()
        self.prog.start(10)

        def worker():
            try:
                self.after(0, lambda: self.fetch_lbl.configure(
                    text="Fetching coordinates from CSV…"))
                try:
                    latlon_map = fetch_latlon_from_csv()
                except Exception:
                    latlon_map = {}

                all_rpts = []
                seen = set()
                total = len(urls)
                for idx, u in enumerate(urls, 1):
                    self.after(0, lambda i=idx, t=total: self.fetch_lbl.configure(
                        text=f"Fetching repeater data… ({i}/{t})"))
                    for r in fetch_repeaters(u):
                        cs_norm   = r["callsign"].upper().replace(" ", "").replace("/", "")
                        freq_norm = round(r["output"], 4)
                        key = (cs_norm, freq_norm)
                        if key not in seen:
                            seen.add(key)
                            if cs_norm in latlon_map:
                                csv_lat, csv_lon = latlon_map[cs_norm]
                                if csv_lat != 0.0 or csv_lon != 0.0:
                                    r = dict(r)
                                    r["lat"] = csv_lat
                                    r["lon"] = csv_lon
                            all_rpts.append(r)

                if not all_rpts:
                    self.after(0, self._fetch_err,
                               "No data returned from API.")
                    return
                csv_coords = sum(1 for r in all_rpts if r["lat"] != 0.0 or r["lon"] != 0.0)
                self.after(0, self._fetch_ok, all_rpts, csv_coords)
            except Exception as e:
                self.after(0, self._fetch_err, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_ok(self, rpts, csv_coords=None):
        self.prog.stop()
        self.prog.grid_remove()
        self.all_rpts = rpts
        now = datetime.datetime.now().strftime("%H:%M:%S")
        modes_seen = {}
        for r in rpts:
            m = r["modes"] or "?"
            modes_seen[m] = modes_seen.get(m, 0) + 1
        top_modes = sorted(modes_seen.items(), key=lambda x: -x[1])[:5]
        mode_summary = " | ".join(f"{m}:{c}" for m, c in top_modes)
        with_coords = csv_coords if csv_coords is not None else 0
        self.fetch_lbl.configure(
            text=f"✓ {len(rpts)} entries at {now} | {with_coords} with GPS | Modes: {mode_summary}")
        self.status_lbl.configure(text=f"{len(rpts)} loaded")
        self.fetch_btn.configure(state="normal")
        self._apply_filters()

    def _fetch_err(self, msg):
        self.prog.stop()
        self.prog.grid_remove()
        self.fetch_btn.configure(state="normal")
        self.fetch_lbl.configure(text=f"⚠  {msg}")
        messagebox.showerror("Fetch failed", msg)

    # ── Filter & preview ──────────────────────────────────────────────

    def _apply_filters(self):
        if not self.all_rpts:
            return
        try:
            rad = float(self.rad_var.get())
        except ValueError:
            rad = None
        loc = self.loc_var.get().strip()
        self.filtered_rpts = filter_rpts(
            self.all_rpts,
            bands=self.band_grp.selected(),
            modes=self.mode_grp.selected(),
            entry_types=self.type_grp.selected(),
            search=self.srch_var.get().strip(),
            locator=loc if (loc and rad) else "",
            radius_km=rad if (loc and rad) else None,
        )
        n, t = len(self.filtered_rpts), len(self.all_rpts)
        self.count_lbl.configure(
            text=f"{n} of {t} entries selected for export"
                 + (f"  ({t - n} filtered out)" if n != t else ""))
        self._refresh_tree()
        state = "normal" if self.filtered_rpts else "disabled"
        for b in self.exp_btns:
            b.configure(state=state)

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for r in self.filtered_rpts[:300]:
            self.tree.insert("", "end", values=(
                r["callsign"],
                f"{r['output']:.4f}",
                f"{r['input']:.4f}",
                f"{ctcss_hz(r)} Hz" if has_ctcss(r) else "—",
                cs52_dup(r["output"], r["input"]),
                r["modes"] or "—",
                r["band"],
                r.get("type", "—"),
                r["locator"],
                r["location"],
            ))
        if len(self.filtered_rpts) > 300:
            self.tree.insert("", "end", values=(
                f"… {len(self.filtered_rpts) - 300} more (all exported)",
                "", "", "", "", "", "", "", "", ""))

    # ── Export ────────────────────────────────────────────────────────

    def _save(self, content, default_name, desc):
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            title=f"Save {desc}",
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        self.exp_lbl.configure(
            text=f"✓  Saved {os.path.basename(path)}  ({len(self.filtered_rpts)} entries)")

    def _exp_cs52_memories(self):
        self._save(export_cs52_memories(self.filtered_rpts, self.tone_var.get()),
                   "icom_id52_cs52_memories.csv", "CS-52 Memory Channels")

    def _exp_cs52_rgl(self):
        group_name = tk.simpledialog.askstring(
            "Group Name",
            "Enter the group name for this repeater list import:",
            initialvalue="UK Repeaters",
            parent=self,
        )
        if group_name is None:  # user cancelled
            return
        group_name = group_name.strip() or "UK Repeaters"
        self._save(export_cs52_rgl(self.filtered_rpts, self.tone_var.get(), group_name),
                   "icom_id52_cs52_repeater_list.csv", "CS-52 Repeater List (DR)")

    def _exp_cs705_memories(self):
        self._save(export_cs705_memories(self.filtered_rpts, self.tone_var.get()),
                   "icom_ic705_cs705_memories.csv", "CS-705 Memory Channels")

    def _exp_cs705_rgl(self):
        group_name = tk.simpledialog.askstring(
            "Group Name",
            "Enter the group name for this repeater list import:",
            initialvalue="UK Repeaters",
            parent=self,
        )
        if group_name is None:
            return
        group_name = group_name.strip() or "UK Repeaters"
        self._save(export_cs705_rgl(self.filtered_rpts, self.tone_var.get(), group_name),
                   "icom_ic705_cs705_repeater_list.csv", "CS-705 Repeater List (DR)")

    def _exp_rt_ft5d(self):
        rpts = self.filtered_rpts
        if len(rpts) > FT5DE_MAX_CHANNELS:
            messagebox.showwarning(
                "Channel limit",
                f"FT5DE supports {FT5DE_MAX_CHANNELS} memory channels. "
                f"Your selection has {len(rpts)} entries — "
                f"only the first {FT5DE_MAX_CHANNELS} will be exported. "
                f"Use the filters to reduce the selection."
            )
        content = export_rtsystems_ft5d(rpts, self.tone_var.get())
        path = filedialog.asksaveasfilename(
            defaultextension=".tab",
            initialfile="yaesu_ft5de_rtsystems.tab",
            filetypes=[("RT Systems TAB files", "*.tab"),
                       ("All files", "*.*")],
            title="Save RT Systems YPS-FT5D",
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        self.exp_lbl.configure(
            text=f"✓  Saved {os.path.basename(path)}  ({len(rpts)} entries)")

    def _exp_debug(self):
        if not self.filtered_rpts:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            initialfile="debug_sample.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            title="Save debug sample",
        )
        if not path:
            return
        sample = self.filtered_rpts[:3]
        with open(path, "w", encoding="utf-8") as f:
            f.write("=== RAW API JSON (first 3 entries) ===\n\n")
            try:
                url = next(u for n, u in SOURCES if n == self.src_var.get())[0]
                r = requests.get(url, headers=API_HEADERS, timeout=30)
                data = r.json()
                entries = data if isinstance(data, list) else data.get("data", data.get("results", [data]))
                for e in entries[:3]:
                    f.write(json.dumps(e, indent=2))
                    f.write("\n\n")
            except Exception as ex:
                f.write(f"Could not fetch raw JSON: {ex}\n\n")
            f.write("=== PARSED DATA (first 3 entries) ===\n\n")
            for r in sample:
                for k in ("callsign","location","region","modes","type","fac","output","input","ctcss","lat","lon"):
                    f.write(f"  {k:10}: {r.get(k, '')!r}\n")
                f.write("\n")
            f.write("=== ALL TYPE VALUES IN LOADED DATA ===\n\n")
            type_counts = {}
            for r in self.filtered_rpts:
                t = r.get("type", "?")
                type_counts[t] = type_counts.get(t, 0) + 1
            for t, c in sorted(type_counts.items(), key=lambda x: -x[1]):
                f.write(f"  {t!r:20} : {c}\n")
            f.write("\n=== CS-52 MEMORY CSV (first 3 rows) ===\n\n")
            f.write(export_cs52_memories(sample))
        os.startfile(path)


if __name__ == "__main__":
    App().mainloop()
