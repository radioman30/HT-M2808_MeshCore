import socket,json,base64,sys,time
sys.path.insert(0,'/opt/lorawan-gw'); from mc_crypto import grp_txt_packet,try_grp
sender,text=sys.argv[1],sys.argv[2]
pkt=grp_txt_packet(sender,text,int(time.time()))
assert try_grp(pkt[2:]) is not None
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('127.0.0.1',1701)); s.settimeout(40)
d,a=s.recvfrom(4096)            # PULL_DATA de la lora_pkt_fwd
s.sendto(d[:3]+b'\x04',a)       # PULL_ACK
txpk={'imme':True,'freq':869.525,'rfch':0,'powe':14,'modu':'LORA','datr':'SF8BW125','codr':'4/8','ipol':False,'prea':8,'size':len(pkt),'data':base64.b64encode(pkt).decode()}
s.sendto(b'\x02\x00\x00\x03'+json.dumps({'txpk':txpk}).encode(),a)   # PULL_RESP
s.settimeout(5)
try:
    d,_=s.recvfrom(4096); print('TX_ACK',d[12:].decode(errors='replace') or 'ok')
except socket.timeout: print('fara TX_ACK')
print('trimis',len(pkt),'B:',pkt.hex())
