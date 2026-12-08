# UK Repeater Exporter

Windows app that pulls UK repeater data from the RSGB ETCC API (with GPS positions from ukrepeater.net) and exports files for radio programming software:

- Icom ID-52 (CS-52): memory channels and DR repeater list
- Icom IC-705 (CS-705): memory channels and DR repeater list
- Yaesu FT5DE (RT Systems YPS-FT5D): `.tab` import

An International tab fetches non-UK repeaters from RepeaterBook (needs your own API token from repeaterbook.com/user/api_apps.php, stored in `%APPDATA%\UKRepeaterExporter`). Data courtesy of RepeaterBook.com.

## Install
Download `UKRepeaterExporter-Setup-x.y.z.exe` from the Releases page (or the latest Actions run artifact).

## Build locally
Needs Python 3.10+: run `build.bat`, or:

    python -m pip install -r requirements.txt pyinstaller
    python -m PyInstaller --onefile --windowed --name UKRepeaterExporter uk_repeater_exporter.py

To make the installer, install Inno Setup 6 and compile `installer/UKRepeaterExporter.iss`.

## Releasing
Push a tag like `v1.0.0`; GitHub Actions builds the exe and installer and attaches them to a release.
