import socket,json,base64,struct,time,sys
sys.path.insert(0,'/opt/lorawan-gw')
try:
    from mc_crypto import try_grp
except Exception: try_grp=None
PT={0:'REQ',1:'RESPONSE',2:'TXT_MSG',3:'ACK',4:'ADVERT',5:'GRP_TXT',6:'GRP_DATA',7:'ANON_REQ',8:'PATH',9:'TRACE',10:'MULTIPART',15:'RAW_CUSTOM'}
RT={0:'TRANSPORT_FLOOD',1:'FLOOD',2:'DIRECT',3:'TRANSPORT_DIRECT'}
NT={1:'chat',2:'repeater',3:'room',4:'sensor'}
def dec(b):
    h=b[0]; rt=h&3; pt=(h>>2)&15; ver=h>>6; i=1
    out=f"{RT.get(rt)} {PT.get(pt,pt)} v{ver}"
    if rt in (0,3): i+=4
    pl=b[i]; i+=1
    if pl&0xC0 and (pl&0x3F)*((pl>>6)+1)<=64: n=pl&0x3F; hs=(pl>>6)+1
    else: n=pl; hs=1
    path=b[i:i+n*hs]; i+=n*hs; p=b[i:]
    out+=f" hops={n} path={path.hex()}"
    if pt==4 and len(p)>=101:
        pk=p[:32]; ts=struct.unpack('<I',p[32:36])[0]; ad=p[100:]
        out+=f" pubkey={pk[:6].hex()}.. t={time.strftime('%Y-%m-%d %H:%M',time.gmtime(ts))}"
        if ad:
            f=ad[0]; j=1; out+=f" tip={NT.get(f&15,f&15)}"
            if f&0x10: lat,lon=struct.unpack('<ii',ad[j:j+8]); j+=8; out+=f" loc={lat/1e6:.4f},{lon/1e6:.4f}"
            if f&0x20: j+=2
            if f&0x40: j+=2
            if f&0x80: out+=f" nume='{ad[j:].decode('utf-8','replace')}'"
    elif pt==5 and try_grp:
        r=try_grp(p)
        out+=f" canal Public: '{r[1]}'" if r else f" canal necunoscut hash={p[:1].hex()} {len(p)}B"
    else: out+=f" payload={len(p)}B"
    return out
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('127.0.0.1',1700))
print('ascult MeshCore pe 869.525/125k ...',flush=True)
while True:
    d,a=s.recvfrom(65535)
    if len(d)<12 or d[3]!=0: continue
    try: j=json.loads(d[12:])
    except Exception: continue
    for r in j.get('rxpk',[]):
        b=base64.b64decode(r['data'])
        try: info=dec(b)
        except Exception as e: info=f'nedecodat ({e})'
        print(time.strftime('%H:%M:%S'),f"{r.get('datr')} CR{r.get('codr')} RSSI {r.get('rssi')} SNR {r.get('lsnr')} len {len(b)} | {info}",flush=True)
