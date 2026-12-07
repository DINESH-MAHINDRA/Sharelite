# ShareLite

Fast file sharing between your laptop and phone over Wi-Fi or hotspot. No cloud, no cable, no account.
Send from a phone with **nothing to install** - just scan a QR code.

## Use it
1. Open ShareLite on the laptop -> **Receive** -> **Start receiving**.
2. Phone: **Connect phone (QR)**, scan it, pick files, tap **Send**.
3. Laptop to laptop: run ShareLite on both, use **Send** -> **Scan**.

## Run from source
    pip install -r requirements.txt
    python app.py

## Build the .exe (Windows)
    build_exe.bat

## If devices can't connect
Allow it through the firewall (PowerShell as Administrator):

    netsh advfirewall firewall add rule name="ShareLite" dir=in action=allow protocol=TCP localport=8765,50505
    netsh advfirewall firewall add rule name="ShareLite UDP" dir=in action=allow protocol=UDP localport=50506

Some campus/office Wi-Fi blocks device-to-device traffic. Use a phone or laptop hotspot instead.
