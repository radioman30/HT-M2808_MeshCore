> **Author: Emre Şensoy.** Original notes (in Turkish), published here with his permission (08.12.2026).
> These notes found the real cause of the AP6256 WiFi/Bluetooth problem on the HT-M2808. See the README for how it was applied here.

# HT-M2808 (RK3328 / DSOM-010R) – AP6256 WiFi + Bluetooth çalıştırma notları

Armbian 24.11.1 noble, kernel 6.6.61-current-rockchip64, DTB: rockchip/rk3328-heltec.dtb

## Donanım bağlantıları (doğrulandı)

| AP6256 pin | Sinyal         | RK3328                         | Not |
|-----------|----------------|--------------------------------|-----|
| 12        | WL_REG_ON      | GPIO1_C5 (SoM pin 77)          | WiFi açma |
| 34        | BT_REG_ON      | GPIO1_C5 (aynı pin, ortak)     | BT açma – WiFi ile ortak |
| 24        | LPO 32.768 kHz | GPIO1_D4 / CLK32KOUT_M1 (SoM 65) | RK805 değil, RK3328 kendi çıkışı |
| 14-19     | SDIO           | GPIO1_B4..C1 (sdmmc1, ff510000) | |
| 41-44     | BT UART        | UART0 (ttyS0) RTS/CTS'li       | |
| 9         | VBAT           | 3.3 V                          | ölçüldü |
| 22        | VDDIO          | 1.8 V (VCCIO_WL)               | ölçüldü |
| 29        | SDIO_VSEL      | 1.8 V (HIGH)                   | ölçüldü |

## Neden çalışmıyordu (4 sorun)

1. **32 kHz LPO saati yoktu.** Saat RK3328'in GPIO1_D4 (CLK32KOUT_M1) pininden geliyor
   ama pin düz GPIO modundaydı ve CRU `clk_rtc32k` kapalıydı.
2. **WiFi/BT enable pini yanlıştı.** Stok DTS GPIO1_C2'yi sürüyordu; doğru pin GPIO1_C5.
   BT_REG_ON da aynı GPIO1_C5'e bağlı.
3. **Bootloader GMAC M1 yönlendirmesini açık bırakıyor.** GRF_COM_IOMUX (0xFF100050)
   bit2 (gmac-m1) ve bit10 (gmac-m1-optimized) set. Bu, GPIO1_C5'i ve SDIO pinlerini
   GMAC'e bağlıyor: GPIO1_C5 HIGH yazılsa bile pin 0 V kalıyordu.
   (Ethernet dahili PHY – gmac2phy – kullandığı için bu yönlendirmeye ihtiyaç yok.)
4. **SDIO bankası (vccio4) 3.3 V modundaydı**, modül I/O'su 1.8 V. Düşük hızda kart
   cevap veriyor ama 50 MHz'de `error -110` alıyordu. GRF_SOC_CON4 (0xFF100410) bit3 = 1.8 V.
   (io-domains düğümü DTS'de kapalı olduğu için kernel bunu ayarlamıyor.)

Ek: UART0 DTS'de kapalıydı ve Bluetooth düğümü yoktu.

## Uygulanan çözüm

### 1) Device tree overlay
`/boot/overlay-user/heltec-wifi.dts` → `heltec-wifi.dtbo`
Derleme: `dtc -@ -I dts -O dtb -o /boot/overlay-user/heltec-wifi.dtbo /boot/overlay-user/heltec-wifi.dts`

- GPIO1_D4 → func1 (CLK32KOUT_M1) pinctrl
- sdio-pwrseq: `reset-gpios = <&gpio1 21 GPIO_ACTIVE_LOW>` (GPIO1_C5),
  `clocks = <&cru 30>` (SCLK_RTC32K), `assigned-clock-rates = <32768>`, post-power-on-delay 200 ms
- UART0 `status = "okay"`, `uart-has-rtscts`
- `bluetooth { compatible = "brcm,bcm4345c5"; clocks = <&cru 30>; clock-names = "lpo"; max-speed = <1500000>; }`
  → **shutdown-gpios YOK**, çünkü GPIO1_C5'i pwrseq tutuyor (iki sürücü aynı GPIO'yu isteyemez).
  WiFi açılınca BT de açılmış oluyor.

`/boot/armbianEnv.txt` (boşluk karakteri kullanma!):
```
overlays=rk3328-spi-spidev
param_spidev_spi_bus=0
user_overlays=heltec-wifi
```

### 2) Açılış servisi (register düzeltmeleri)
`/usr/local/sbin/heltec-wifi-fix.sh` + `heltec-wifi-fix.service` (sysinit.target):
```
devmem2 0xff100050 w 0x04040000   # COM_IOMUX bit2+bit10 temizle (GMAC M1 kapalı)
devmem2 0xff100410 w 0x00080008   # SOC_CON4 vccio4 -> 1.8V
# ff510000.mmc unbind/bind -> pwrseq GPIO1_C5'i HIGH yapar, kart algılanır
```
(Rockchip GRF register'larında üst 16 bit yazma maskesidir.)

### 3) Firmware (Armbian'da hazır)
- WiFi: `/lib/firmware/brcm/brcmfmac43456-sdio.bin/.txt/.clm_blob` → BCM4345/9
- BT: `/lib/firmware/brcm/BCM4345C5.hcd` → BCM4345C5, BT 5.0

## Bluetooth seri konsol (SPP)
- `/etc/systemd/system/bluetooth.service.d/compat.conf` → bluetoothd `--compat`
- `bt-console.service` → `/usr/local/sbin/bt-console.sh`: `sdptool add --channel=1 SP` +
  `rfcomm watch hci0 1 agetty rfcomm0 115200` (login şifre ister)
- `bt-agent.service` → `bt-agent -c NoInputNoOutput` (PIN'siz eşleştirme)
- Görünür yapmak (yeni cihaz eşleştirmek için, 10 dk):
  `bluetoothctl -- discoverable-timeout 600; bluetoothctl -- pairable on; bluetoothctl -- discoverable on`
- BT adı: rk3328-heltec, adres 08:E9:F6:53:DF:9D
- Windows: eşleştir → Diğer Bluetooth ayarları → COM Bağlantı Noktaları → Giden port → PuTTY Serial 115200

## Kontrol komutları
```
ip -br link                      # wlan0 var mı
dmesg | grep -iE 'mmc1|brcmf|hci0'
ls /sys/bus/sdio/devices/        # mmc1:0001:1..3 olmalı
hciconfig hci0                   # UP RUNNING
devmem2 0xff100050               # 0x21 olmalı (bit2/bit10 temiz)
devmem2 0xff100410               # 0x4008 olmalı (vccio4 1.8V)
grep rtc32k /sys/kernel/debug/clk/clk_summary
nmcli dev wifi list
```

## Geri alma
- `/boot/armbianEnv.txt` içinden `user_overlays=heltec-wifi` satırını sil
- `systemctl disable heltec-wifi-fix bt-console bt-agent`
- Yedekler: `/boot/overlay-user/heltec-wifi.dts.v1` (RK805 saat denemesi), `.v2` (GPIO1_C2 sürümü)

## Dikkat / öğrenilenler
- WiFi kapanırsa (pwrseq power-off) BT de kapanır – ortak enable pini.
- GPIO taramasında GPIO2_B4 (gpio2 line 12) HIGH yapılınca sistem resetlendi – dokunma.
- UART login'de "checkname failed": terminal fare izleme kodları gönderiyor
  (ESC[<..M). Terminali kapat-aç veya mouse reporting'i kapat.
- Referans şema: DSOM-010R RK3328 Carrier Board Schematic (Dusun) – Rockchip rk3328-evb tasarımı.

## Butonlar
| Buton | Bağlantı | İşlev |
|-------|----------|-------|
| Ön    | GPIO2_C3, aktif-düşük (pull-up) → gpio-keys, KEY_PROG1, /dev/input/event1 | Kısa: BT görünür/eşleştirilebilir 10 dk · 5 sn+: reboot |
| Arka  | SARADC ch0 (boşta ~1014, basılı ~0) | Rockchip Recovery tuşu – açılışta basılı tut → Loader/rockusb (flash). Linux'ta işlev atanmadı. |

- Overlay: fragment@3/@4 (gpio-keys), fragment@5 (saradc, vref = vcc_18)
- Servis: `front-button.service` → `/usr/local/sbin/front-button.py`, log: `journalctl -u front-button`
- ADC okuma: `cat /sys/bus/iio/devices/iio:device0/in_voltage0_raw`
- Yedek: `/boot/overlay-user/heltec-wifi.dts.v3` (butonlardan önceki sürüm)
