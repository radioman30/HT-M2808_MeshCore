import json,re
s=open('/opt/lorawan-gw/global_conf.json').read()
s=re.sub(r'/\*.*?\*/','',s,flags=re.S)
c=json.loads(s); sx=c['SX130x_conf']
sx['lorawan_public']=False            # sync word privat 0x12 (MeshCore / RadioLib)
sx['radio_1']['freq']=869200000
sx['radio_0']['freq']=868200000
for k in list(sx):
    if k.startswith('chan_multiSF_'): sx[k]={'enable':False,'radio':0,'if':0}
sx['chan_multiSF_0']={'enable':True,'radio':1,'if':325000}   # 869.525 MHz, 125 kHz, SF5-12
if 'chan_Lora_std' in sx: sx['chan_Lora_std']['enable']=False
if 'chan_FSK' in sx: sx['chan_FSK']['enable']=False
g=c['gateway_conf']; g['server_address']='127.0.0.1'; g['serv_port_up']=1700; g['serv_port_down']=1701
g['forward_crc_error']=False; g['forward_crc_disabled']=True
json.dump(c,open('/opt/lorawan-gw/meshcore_rx.json','w'),indent=1)
print('ok')
