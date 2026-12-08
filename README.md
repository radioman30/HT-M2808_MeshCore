# HT-M2808 → MeshCore node

**English** · [Română](README.ro.md)

A Heltec Indoor Hotspot Rev 1.2 (HT-M2808, a former Helium miner) repurposed as a MeshCore node:
RP3328-C module (Rockchip RK3328) running Armbian, with the SX1303 LoRa concentrator on SPI0.

| Top: RP3328-C module and AP6256 | Back: status LEDs, Ethernet, UART header |
|---|---|
| <img src="docs/img/board_top.jpg" width="400" alt="HT-M2808 top side with the RP3328-C module"> | <img src="docs/img/board_back.jpg" width="400" alt="HT-M2808 back side with LEDs and Ethernet"> |

## Features
- **MeshCore chat** on group channels (Public + a private channel) through a web page on port 8081.
- **Direct messages**, end-to-end encrypted (own Ed25519 identity, ECDH as in MeshCore), with ACK and automatic retries.
- **Repeater**: forwards flood and direct packets while respecting the transmit time limit (ERC 70-03).
- **Signed advert**, sent automatically or on demand.
- **24 h statistics**: packets, transmissions, RSSI/SNR, temperature, humidity, pressure.
- **I2C sensors** (AHT21 + BMP180) on the PMIC bus; readings can be posted periodically to a channel.
- Radio and network settings from the web page (network changes roll back automatically if not confirmed).
- **Phone app**: the official MeshCore app connects to the board over Bluetooth LE or WiFi (TCP), as a companion radio.

### Web interface
Chat tab between the two boards: channel messages, a direct message with delivery confirmation (*livrat ✓* = delivered),
and the hourly sensor readings posted to the private channel:

<img src="docs/img/web_chat.jpg" width="420" alt="Chat tab of the web interface">

Statistics tab (packets, transmissions, signal, temperature, humidity, pressure):

<img src="docs/img/web_statistics.jpg" width="800" alt="Statistics tab of the web interface">

Settings tab: radio parameters (checked against the EU 868 MHz band limits), repeater, advert, sensor options
(altitude, pressure correction, periodic sensor messages). Below this there is also an Ethernet section
(static IP / DHCP with automatic rollback), not shown here:

<img src="docs/img/web_settings.jpg" width="420" alt="Settings tab of the web interface">

Limitation: the SX1303 concentrator cannot receive at 62.5 kHz bandwidth, only at 125 kHz or wider.
Networks that use 62.5 kHz (such as the Romanian MeshCore network) cannot be heard.

## Hardware notes
- **Built-in WiFi/Bluetooth (AP6256)** needs a fix at boot: see the section on WiFi and Bluetooth below.
- **I2C sensors** go on `/dev/i2c-1`, the same bus as the RK805 PMIC (0x18). The easiest place to connect them is the
  footprint of the ATECC608 crypto chip (8-pin SOIC on the back of the board, below the RX2/TX2/GND header):
  pin 8 VCC, pin 4 GND, pin 5 SDA, pin 6 SCL. Check with a multimeter first; see `cip_ECC_pini_AHT21.png`.
- **LEDs** (active high): Sys GPIO2_C6, Sta GPIO2_C5, WiFi GPIO2_C0.
- More details in `backup_m2808/HARDWARE.md` (in Romanian).

| Where to connect the I2C sensors (ATECC608 footprint) | SDIO clock (module pin 69) next to the AP6256 |
|---|---|
| <img src="docs/img/i2c_sensor_pins.jpg" width="400" alt="ATECC608 SOIC-8 with I2C pin numbers"> | <img src="docs/img/sdio_clk_pin69.jpg" width="400" alt="RP3328-C pin 69 and the six SDIO series resistors"> |

<img src="docs/img/module_ap6256.jpg" width="400" alt="RP3328-C module edge and the AP6256 WiFi module">

## Built-in WiFi and Bluetooth (AP6256)
WiFi and Bluetooth **work**, thanks to the notes of **Emre Şensoy**, who found the real cause. His original notes
(in Turkish) are in [`docs/HT-M2808-wifi-bt-notlar_EmreSensoy.md`](docs/HT-M2808-wifi-bt-notlar_EmreSensoy.md),
published with his permission.
Our earlier conclusion (SDIO clock tied to ground) was wrong.

Why it did not work:
1. **The bootloader leaves the GMAC M1 pin routing on.** In GRF_COM_IOMUX (0xFF100050), bit 2 (gmac-m1) and
   bit 10 (gmac-m1-optimized) are set. This takes over GPIO1_C5 and the SDIO lines, so they stay low even when driven
   high. That is what we had measured. Ethernet uses the internal PHY, so the routing is not needed.
2. **The enable pin is GPIO1_C5**, not GPIO1_C2. It drives both WL_REG_ON and BT_REG_ON.
3. The 32.768 kHz LPO clock comes from GPIO1_D4 (CLK32KOUT_M1).
4. Bluetooth is on UART0 (BCM4345C5) and was disabled in the device tree.

The fix:
- `armbian/heltec-m2808.dts` (v13): GPIO1_C5 enable, LPO clock, and UART0 with the Bluetooth node.
- `armbian/heltec-wifi-fix.service` runs `heltec-wifi-fix.sh` at boot, which:
  - writes `0x04040000` to 0xFF100050 with `m2808-reg.py` (clears both bits);
  - rebinds the SDIO controller `ff510000.mmc`;
  - rebinds Bluetooth `serial0-0` to `hci_uart_bcm`. BT probes before the fix while the chip is still unpowered,
    and fails with `Reset failed (-110)`.
- On our image (Armbian 26.11, kernel 6.18), the SDIO I/O domain was already at 1.8 V.

Steps on the board (Armbian with `fdtfile=rockchip/rk3328-heltec.dtb`):
```sh
apt install bluez python3-dbus python3-gi            # bluez is needed for Bluetooth only
cp armbian/heltec-m2808.dts /boot/overlay-user/
dtc -@ -I dts -O dtb -o /boot/overlay-user/heltec-m2808.dtbo /boot/overlay-user/heltec-m2808.dts
grep -q '^user_overlays=.*heltec-m2808' /boot/armbianEnv.txt || echo 'user_overlays=heltec-m2808' >> /boot/armbianEnv.txt
cp armbian/heltec-wifi-fix.sh armbian/m2808-reg.py /usr/local/sbin/ && chmod +x /usr/local/sbin/heltec-wifi-fix.sh
cp armbian/heltec-wifi-fix.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable heltec-wifi-fix bluetooth && reboot
```
After the reboot, `ip link` should show `wlan0` and `bluetoothctl list` should show the controller. To join a network
(Armbian minimal uses netplan + systemd-networkd), use `armbian-config`, or add a `wifis:` section for `wlan0` in a
file under `/etc/netplan/` and run `netplan apply`.
If `armbianEnv.txt` already has a `user_overlays=` line, add `heltec-m2808` to that line instead of adding a second one.

Result on board 2: `wlan0` (BCM4345/9, SDIO 50 MHz) and `hci0` (BCM4345C5, BT 5.0) come up by themselves after every boot.
On board 1 the AP6256 still does not answer, even though the enable pin and the LPO clock are fine. That board has
components missing under the module, so it looks like a hardware problem on that unit.

## Phone app (MeshCore companion over BLE / WiFi)
`meshcore_concentrator/meshcore_ble.py` lets the official **MeshCore phone app** use the board as a companion radio.
- **Protocol:** the same as the `companion_radio` firmware.
- **Bluetooth LE:** Nordic UART service; the device is called `MeshCore-<node name>`.
- **TCP port 5000:** this is the WiFi connection in the app; framing `<`/`>` + 16-bit length.
- **How it works:** it bridges to the local web API, so the existing chat service is unchanged.
- **Tested from the app:** contacts, channels, channel messages in both directions, direct messages with delivery
  confirmation, advert, name/position/radio settings.
- **Not supported:** adding contacts or channels from the app, repeater login, telemetry.
- **Without Bluetooth:** it runs on TCP only when there is no Bluetooth adapter.

Install: `apt install bluez python3-dbus python3-gi`, then copy `meshcore_ble.py` to `/opt/meshcore-chat/` and enable
`meshcore-ble.service`.

## Repository layout
| Path | Contents |
|---|---|
| `meshcore_concentrator/` | Python service (`meshcore_chat.py`, `sensors.py`, web page), systemd units, scripts |
| `meshcore_concentrator/meshcore_chat.example.json` | configuration template: copy to `meshcore_chat.json` and fill in the private channel key |
| `armbian/*.dts` | device tree overlays for Armbian (USB 5 V, LEDs, SPI, WiFi/BT AP6256) |
| `armbian/heltec-wifi-fix.*`, `m2808-reg.py` | boot fix for the AP6256 (GMAC M1 routing, SDIO and BT rebind) |
| `backup_m2808/HARDWARE.md` | board hardware, extracted from the original Heltec device tree |
| `PASI_BACKUP_ARMBIAN.md` | backup and Armbian installation steps (in Romanian) |
| `docs/img/` | resized photos used in this README |
| `*.jpg`, `*_adnotat.png` | full-size board photos (SDIO pins, the I2C chip where the sensors connect) |

## Installation on the board (summary)
1. Copy the files from `meshcore_concentrator/` to `/opt/meshcore-chat/` and create `meshcore_chat.json`.
2. Put the `*.service` / `*.path` units in `/etc/systemd/system/`, the `meshcore-chat-i2c.conf` drop-in in
   `/etc/systemd/system/meshcore-chat.service.d/i2c.conf`, and `60-i2c-group.rules` in `/etc/udev/rules.d/`.
3. `systemctl enable --now meshcore-fwd meshcore-chat meshcore-radio.path meshcore-net.path`.

Dependencies: `python3-cryptography`, and the `sx1302_hal` packet forwarder (patched for the missing temperature sensor).

Not included: channel keys, Armbian/eMMC images, the original Heltec firmware, datasheets and third-party tools.

The web interface and code comments are in Romanian.

## License
MIT, see [LICENSE](LICENSE).
