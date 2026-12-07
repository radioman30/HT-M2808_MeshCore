import mmap,os,struct,sys
def rd(a):
    f=os.open("/dev/mem",os.O_RDWR|os.O_SYNC); b=a&~0xfff
    m=mmap.mmap(f,0x1000,offset=b); v=struct.unpack("<I",m[a-b:a-b+4])[0]; m.close(); os.close(f); return v
def wr(a,v):
    f=os.open("/dev/mem",os.O_RDWR|os.O_SYNC); b=a&~0xfff
    m=mmap.mmap(f,0x1000,offset=b); m[a-b:a-b+4]=struct.pack("<I",v); m.close(); os.close(f)
if len(sys.argv)>2: wr(int(sys.argv[1],16),int(sys.argv[2],16))
print(hex(int(sys.argv[1],16)), hex(rd(int(sys.argv[1],16))))
