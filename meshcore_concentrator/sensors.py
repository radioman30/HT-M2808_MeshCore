"""Senzori I2C pe magistrala /dev/i2c-1 a HT-M2808 (aceeasi cu PMIC-ul RK805 si ATECC608):
AHT21 (0x38): temperatura + umiditate, BMP180 (0x77): presiune + temperatura.
Fara biblioteci externe: ioctl I2C_SLAVE + read/write simplu."""
import fcntl, os, struct, time

I2C_SLAVE = 0x0703
BUS = '/dev/i2c-1'


class Dev:
    def __init__(self, addr, bus=BUS):
        self.fd = os.open(bus, os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)

    def write(self, data):
        os.write(self.fd, bytes(data))

    def read(self, n):
        return os.read(self.fd, n)

    def reg(self, r, n):
        self.write([r])
        return self.read(n)

    def close(self):
        os.close(self.fd)


def _crc8(data):
    c = 0xFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x31) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


class AHT21:
    ADDR = 0x38

    def __init__(self):
        self.d = Dev(self.ADDR)
        st = self.d.read(1)[0]
        if st & 0x08 == 0:                    # necalibrat: comanda de initializare
            self.d.write([0xBE, 0x08, 0x00])
            time.sleep(0.02)

    def read(self):
        self.d.write([0xAC, 0x33, 0x00])
        time.sleep(0.09)
        for _ in range(5):
            b = self.d.read(7)
            if not b[0] & 0x80:
                break
            time.sleep(0.02)
        else:
            raise OSError('AHT21 ocupat')
        if _crc8(b[:6]) != b[6]:
            raise OSError('AHT21 CRC gresit')
        h = ((b[1] << 12) | (b[2] << 4) | (b[3] >> 4)) / 1048576 * 100
        t = (((b[3] & 0x0F) << 16) | (b[4] << 8) | b[5]) / 1048576 * 200 - 50
        return {'temp': round(t, 2), 'hum': round(h, 1)}


class BMP180:
    ADDR = 0x77
    OSS = 3

    def __init__(self):
        self.d = Dev(self.ADDR)
        if self.d.reg(0xD0, 1)[0] != 0x55:
            raise OSError('la 0x77 nu e BMP180 (chip id gresit)')
        (self.ac1, self.ac2, self.ac3, self.ac4, self.ac5, self.ac6,
         self.b1, self.b2, self.mb, self.mc, self.md) = struct.unpack('>hhhHHHhhhhh', self.d.reg(0xAA, 22))

    def read(self):
        self.d.write([0xF4, 0x2E]); time.sleep(0.006)
        ut = struct.unpack('>H', self.d.reg(0xF6, 2))[0]
        self.d.write([0xF4, 0x34 + (self.OSS << 6)]); time.sleep(0.03)
        m = self.d.reg(0xF6, 3)
        up = ((m[0] << 16) | (m[1] << 8) | m[2]) >> (8 - self.OSS)
        x1 = (ut - self.ac6) * self.ac5 >> 15
        x2 = int((self.mc << 11) / (x1 + self.md))   # impartire cu trunchiere, ca in C
        b5 = x1 + x2
        t = ((b5 + 8) >> 4) / 10
        b6 = b5 - 4000
        x1 = (self.b2 * (b6 * b6 >> 12)) >> 11
        x2 = self.ac2 * b6 >> 11
        b3 = (((self.ac1 * 4 + x1 + x2) << self.OSS) + 2) // 4
        x1 = self.ac3 * b6 >> 13
        x2 = (self.b1 * (b6 * b6 >> 12)) >> 16
        b4 = self.ac4 * (((x1 + x2 + 2) >> 2) + 32768) >> 15
        b7 = (up - b3) * (50000 >> self.OSS)
        p = (b7 * 2) // b4 if b7 < 0x80000000 else (b7 // b4) * 2
        x1 = (p >> 8) * (p >> 8)
        x1 = (x1 * 3038) >> 16
        x2 = (-7357 * p) >> 16
        p = p + ((x1 + x2 + 3791) >> 4)
        return {'temp': round(t, 1), 'pres': round(p / 100, 2)}


def sea_level(p_hpa, alt_m):
    return round(p_hpa / (1 - alt_m / 44330) ** 5.255, 1)


def _err(e):
    if getattr(e, 'errno', None) in (6, 121):   # ENXIO / EREMOTEIO: nimeni nu confirma adresa
        return 'nu raspunde (nemontat sau fir desprins)'
    return str(e) or 'eroare'


class Sensors:
    """Detecteaza senzorii si ii reincearca periodic daca lipsesc sau dau eroare."""
    KINDS = (('aht21', AHT21), ('bmp180', BMP180))

    def __init__(self):
        self.devs = {}
        self.retry = {}
        self.errors = {}

    def read_all(self):
        now = time.time()
        out = {}
        if not os.path.exists(BUS):
            return out
        for name, cls in self.KINDS:
            if name not in self.devs:
                if now < self.retry.get(name, 0):
                    continue
                try:
                    self.devs[name] = cls()
                except OSError as e:
                    self.errors[name] = _err(e)
                    self.retry[name] = now + 300
                    continue
            try:
                out[name] = self.devs[name].read()
                self.errors.pop(name, None)
            except OSError as e:
                self.errors[name] = _err(e)
                try:
                    self.devs.pop(name).d.close()
                except Exception:
                    pass
                self.retry[name] = now + 60
        return out


if __name__ == '__main__':
    s = Sensors()
    print(s.read_all(), s.errors)
