import base64,hashlib,hmac,struct
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
PUBLIC_PSK=base64.b64decode('izOH6cXN6mrJ5e26oRXNcg==')
def chan(psk=PUBLIC_PSK):
    secret=psk+bytes(32-len(psk)); h=hashlib.sha256(psk).digest()[0]
    return secret,h
def _aes(key,data,enc):
    c=Cipher(algorithms.AES(key[:16]),modes.ECB()); o=c.encryptor() if enc else c.decryptor()
    return o.update(data)+o.finalize()
def encrypt_then_mac(secret,plain):
    if len(plain)%16: plain+=bytes(16-len(plain)%16)
    ct=_aes(secret,plain,True); mac=hmac.new(secret,ct,hashlib.sha256).digest()[:2]
    return mac+ct
def mac_then_decrypt(secret,data):
    mac,ct=data[:2],data[2:]
    if len(ct)==0 or len(ct)%16 or hmac.new(secret,ct,hashlib.sha256).digest()[:2]!=mac: return None
    return _aes(secret,ct,False)
def grp_txt_packet(sender,text,ts,psk=PUBLIC_PSK):
    secret,h=chan(psk)
    plain=struct.pack('<I',ts)+b'\x00'+f'{sender}: {text}'.encode()
    return bytes([0x15,0x00,h])+encrypt_then_mac(secret,plain)   # FLOOD|GRP_TXT, path_len 0
def try_grp(payload,psk=PUBLIC_PSK):
    secret,h=chan(psk)
    if not payload or payload[0]!=h: return None
    p=mac_then_decrypt(secret,payload[1:])
    if p is None: return None
    ts=struct.unpack('<I',p[:4])[0]; return ts,p[5:].rstrip(b'\x00').decode('utf-8','replace')
