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
- **Built-in WiFi (AP6256) cannot work on this board**: the SDIO clock line is tied to ground on the RP3328-C module
  (measured 0 Ω, and the pin cannot be driven high). Use Ethernet, or a USB WiFi stick through a powered hub
  (the USB-C port does not supply 5 V).
- **I2C sensors** go on `/dev/i2c-1`, the same bus as the RK805 PMIC (0x18). The easiest place to connect them is the
  footprint of the ATECC608 crypto chip (8-pin SOIC on the back of the board, below the RX2/TX2/GND header):
  pin 8 VCC, pin 4 GND, pin 5 SDA, pin 6 SCL. Check with a multimeter first; see `cip_ECC_pini_AHT21.png`.
- **LEDs** (active high): Sys GPIO2_C6, Sta GPIO2_C5, WiFi GPIO2_C0.
- More details in `backup_m2808/HARDWARE.md` (in Romanian).

| Where to connect the I2C sensors (ATECC608 footprint) | SDIO clock (module pin 69) next to the AP6256 |
|---|---|
| <img src="docs/img/i2c_sensor_pins.jpg" width="400" alt="ATECC608 SOIC-8 with I2C pin numbers"> | <img src="docs/img/sdio_clk_pin69.jpg" width="400" alt="RP3328-C pin 69 and the six SDIO series resistors"> |

<img src="docs/img/module_ap6256.jpg" width="400" alt="RP3328-C module edge and the AP6256 WiFi module">

## Known issue: WiFi does not work
We did **not** manage to get the built-in WiFi (AP6256) working, on either of the two boards.

What was checked:
- The AP6256 gets power from the board: VBAT 3.3 V, VDDIO 1.8 V, and its internal buck gives 1.3 V once WL_REG_ON is high.
- The 32.768 kHz LPO clock is provided (GPIO1_D4 → AP6256 pin 24).
- The device tree matches the original Heltec firmware exactly (`sdio` controller at ff510000, `sdmmc1` pins
  GPIO1_B4…C1, reset on GPIO1_C2, 1.8 V I/O).
- The Linux driver probes the card at 400/300/200/100 kHz and gives up with
  `mmc1: Failed to initialize a non-removable card`: the AP6256 never answers.

Why: with the pins switched to GPIO and driven high, the **SDIO clock** (GPIO1_B4, module pin 69) still reads 0,
and it measures **0 Ω to ground** with the board unpowered, on the RP3328-C module side. D2 and D3 are also held low
when driven high; CMD, D0 and D1 are fine. Without a clock, SDIO cannot work even in 1-bit mode. It is the same on
both boards, so it looks like a design mismatch between this RP3328-C revision and the Heltec carrier board,
not a defect. The original Heltec firmware had no working WiFi/Bluetooth either.

Workarounds: use Ethernet (what we do), a USB WiFi stick (a Ralink RT5370 works with `rt2800usb`) through a
powered hub (the USB-C port does not supply 5 V), or a small travel router in client/bridge mode on the Ethernet port.

## Repository layout
| Path | Contents |
|---|---|
| `meshcore_concentrator/` | Python service (`meshcore_chat.py`, `sensors.py`, web page), systemd units, scripts |
| `meshcore_concentrator/meshcore_chat.example.json` | configuration template: copy to `meshcore_chat.json` and fill in the private channel key |
| `armbian/*.dts` | device tree overlays for Armbian (USB 5 V, LEDs, SPI, WiFi LPO clock) |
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
