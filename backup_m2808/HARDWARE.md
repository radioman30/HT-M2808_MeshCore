# Heltec Indoor Hotspot Rev 1.2 — hardware din DTB-ul original

Sursă: `dtb/rk3328_heltec_0.dtb` (rk-kernel.dtb din resursa partiției boot, sector 0x1343C, CRC32 4f6179f3 verificat în U-Boot).
Placa se declară „Rockchip RK3328 EVB” (DTB generic Rockchip, modificat de Heltec).

| Periferic | Nod / pini | Observații |
|---|---|---|
| Concentrator LoRa (SX1302) | **SPI0, mux m2**: CLK GPIO3_A0, MOSI GPIO3_A1, MISO GPIO3_A2, CS0 GPIO3_B0 | expus ca `spidev` 24 MHz, `spi-cpha`; driver în userspace (packet forwarder) |
| Probabil reset concentrator / LED | `rp_gpio/system`: **GPIO2_C6** (Linux gpio 86) | nod Heltec custom, de confirmat |
| Alimentare USB / hub | `5v_en`: usb_5v_en GPIO3_A5, usb_en GPIO3_A7, hub_rst GPIO2_A3 | trebuie să fie HIGH, altfel USB-A nu are 5 V |
| Ethernet | **gmac2phy @ff550000, RMII, PHY intern** | NU gmac2io/RGMII ca pe Rock64/Renegade → e nevoie de overlay în Armbian |
| WiFi | SDIO dwmmc@ff510000, `ap6212` în DT (modulul fizic e AP6256), enable GPIO1_C2, host-wake GPIO1_C3 | firmware brcm/cyw pentru AP6256 |
| Bluetooth | UART0, 32k pe GPIO1_D4 | |
| Consolă | fiq-debugger UART2, 115200 în kernel (1500000 în loader) | header RX2/TX2/GND |
| PMIC / RTC | RK805 @ I2C1 0x18, HYM8563 @ 0x51 | ca pe Rock64 |
| 1-Wire | w1-gpio pe GPIO2_D0 | |
| eMMC | dwmmc@ff520000, 29662 MB | slot SD (ff500000) activat în DT |

## Ce înseamnă pentru MeshCore
- Un SX1262 pe **SPI0** ar trebui să împartă magistrala cu SX1302 (care are CS0). Mux-ul m2 are doar un CS hardware, deci al doilea CS ar fi pe GPIO. E posibil, dar necesită lipituri pe trasee de sub ecran.
- **Varianta recomandată:** un nod MeshCore SX1262 pe **USB**, plus Linux pe placă pentru bridge/observator.

## Fișiere de backup
- `m2808_emmc_first32MiB.img`: sectoarele 0–0xFFFF (GPT, idbloader, uboot, trust, misc, început boot). Restul eMMC n-a putut fi citit: rockusb-ul din U-Boot-ul Heltec întoarce 0xCC peste 0x10000.
- `m2808_boot_second_resource.bin`: resursa RSCE (DTB + logo).
- `dtb/rk3328_heltec_0.dtb` + `.dts`.
