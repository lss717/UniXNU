#!/usr/bin/env python3
"""Qualify an owned offline HID source against the unchanged target IOHIDDevice.

H764 port: every original-image constant is DERIVED from the actual carrier -
the current out/cheeseburger/kernel/kernel.macho prelinked with the unchanged
21H461 IOHIDFamily - and its kernel.json extents. Any mismatch against the
compiled object (vtable shape, imports, slot identity) still fails the build.
"""
import hashlib,json,os,struct,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/native-hid-input';OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(ROOT/'kits/NativePrelink'))
from native_prelink import macho,backed_offset,exports

def run(cmd,**kw):return subprocess.check_output([str(x) for x in cmd],timeout=120,**kw)
def require(value,why):
    if not value:raise SystemExit(why)

_KD=Path(os.environ.get('HID_KERNEL_DIR',str(ROOT.parent/'kernel'))) if (ROOT.parent/'kernel/kernel.macho').is_file() else ROOT/'out/cheeseburger/kernel'
carrier=Path(os.environ.get('HID_CARRIER',_KD/'kernel.macho'))
meta=json.loads(Path(os.environ.get('HID_CARRIER_JSON',_KD/'kernel.json')).read_text())
require(carrier.is_file(),'carrier kernel.macho missing (build prelink first)')
b=carrier.read_bytes();m=macho(b)
names={n:a for a,ns in exports(b,m).items() for n in ns}
# kext vtables are LOCAL symbols: extend the map from the carrier LC_SYMTAB
for _c,_cmd,_x in m['commands']:
    if _c==0x02:
        _so,_ns,_st,_ss=struct.unpack_from('<4I',b,_cmd+8)
        for _i in range(_ns):
            _sx,_nt,_df,_sec,_d=struct.unpack_from('<IBBHQ',b,_so+_i*16)
            if _sec==0 or _sx>=_ss: continue
            _e=_st+_sx
            while b[_e]!=0: _e+=1
            while b[_e]!=0: _e+=1
            _nm=b[_st+_sx:_e].decode('utf-8','replace')
            _va,=struct.unpack_from('<Q',b,_so+_i*16+8)
            names.setdefault(_nm,_va)
        break
e={ (x['module'],x['segment']):x for x in meta['extents'] }
KEY='com.apple.iokit.IOHIDFamily'
ext=e.get((KEY,'__TEXT_EXEC'))
require(ext is not None,'carrier kernel.json has no IOHIDFamily __TEXT_EXEC extent')
def read(a,n):
    at=backed_offset(m['segments'],a,n,len(b));return b[at:at+n]
text=read(ext['va'],ext['size'])
hid_text_sha=hashlib.sha256(text).hexdigest()
# original vtables: scan qword runs until a null terminator
def ztv(sym):
    a=names.get(sym);return (a+16) if a is not None else None
# structurally find the IOHIDDevice vtable when its symbol was stripped:
# longest run of qword pointers into IOHIDFamily __TEXT_EXEC inside its
# __DATA_CONST, whose first len(base) entries differ from the IOService
# vtable only sparsely (an override table of the IOService lineage).
def find_hid_vtable():
    de=e.get((KEY,'__DATA_CONST'));require(de is not None,'no IOHIDFamily __DATA_CONST extent')
    dat=read(de['va'],de['size']);lo=ext['va'];hi=ext['va']+ext['size']
    runs=[];i=16;cur=None
    while i+8<=len(dat):
        v,=struct.unpack_from('<Q',dat,i)
        if lo<=v<hi:
            if cur is None:cur=[i,1]
            else:cur[1]+=1
        else:
            if cur and cur[1]>=150:runs.append(tuple(cur))
            cur=None
        i+=8
    if cur and cur[1]>=150:runs.append(tuple(cur))
    return runs
def scan(addr,cap=512):
    vals=[]
    for i in range(cap):
        v,=struct.unpack_from('<Q',b,backed_offset(m['segments'],addr+i*8,8,len(b)))
        if v==0:break
        vals.append(v)
    return vals
base=scan(ztv('__ZTV9IOService'))
require(base,'IOService vtable')
hid_addr=ztv('__ZTV11IOHIDDevice')
if hid_addr is not None:
    methods=scan(hid_addr)
else:
    best=None
    for off,n in find_hid_vtable():
        vals=struct.unpack_from('<%dQ'%n,read_data,off) if False else None
    # read candidate runs from the raw bytes and score them
    de=e.get((KEY,'__DATA_CONST'))
    dd=read(de['va'],de['size'])
    scored=[]
    for off,n in find_hid_vtable():
        vals=list(struct.unpack_from('<%dQ'%n,dd,off))
        d=sum(1 for j in range(min(len(base),n)) if vals[j]!=base[j])
        scored.append((d,-n,off,vals))
    scored.sort()
    require(scored,'no IOHIDDevice-shaped vtable run found')
    d0,_,_,vals0=scored[0]
    require(d0<=40,'best candidate differs from IOService base in %d slots'%d0)
    methods=vals0
    vt=de['va']+struct.pack('<Q',0)[0:0].join([b'']) if False else None
    # locate the absolute VA of this run
    found_off=None
    # recompute absolute offset: scan() returns values; we need address -&gt; re-scan with addresses
    pos=16;cur2=None
    while pos+8<=len(dd):
        v,=struct.unpack_from('<Q',dd,pos)
        if ext['va']<=v<ext['va']+ext['size']:
            if cur2 is None:cur2=[pos,1]
            else:cur2[1]+=1
        else:
            if cur2 and cur2[1]==len(methods):found_off=cur2[0]
            cur2=None
        pos+=8
    require(found_off is not None,'vtable address recovery failed')
    vt=de['va']+found_off-16   # ztv(sym) convention: header start (offset+typeinfo) then +16
    print('INFO: IOHIDDevice vtable located structurally at %016x (%d slots, %d delta)'%(de['va']+found_off,len(methods),d0))
require(len(base)>=160 and len(methods)>len(base),'plausible vtable lengths base=%d hid=%d'%(len(base),len(methods)))
changed=[i for i in range(len(base)) if methods[i]!=base[i]]
pure_addr=names.get('___cxa_pure_virtual') or names.get('__cxa_pure_virtual')
pure=[i for i,a in enumerate(methods) if a==pure_addr]
require(pure and all(a for a in methods),'pure-virtual slots '+str(pure))
rev={a:n for n,a in names.items() if a}
def symof(a):return rev.get(a,'')
nr=[i for i in range(len(base),len(methods)) if 'newReportDescriptor' in symof(methods[i])]
ntr=[i for i in range(len(base),len(methods)) if 'newTransportString' in symof(methods[i])]
npr=[i for i in range(len(base),len(methods)) if 'newProductString' in symof(methods[i])]
hr=[i for i in range(len(base),len(methods)) if 'handleReport' in symof(methods[i])]
require(bool(nr),'newReportDescriptor slot found')
c2=names.get('__ZN11IOHIDDeviceC2EPK11OSMetaClass');d2=names.get('__ZN11IOHIDDeviceD2Ev')
gmc=names.get('__ZN11IOHIDDevice10gMetaClassE')
if names.get('__ZTV11IOHIDDevice') is not None: vt=names['__ZTV11IOHIDDevice']+16-16-0; vt=names['__ZTV11IOHIDDevice']
require(c2 and d2 and gmc,'IOHIDDevice C2/D2/gMetaClass exports')
inrange=lambda a: ext['va']<=a<ext['va']+ext['size']
require(inrange(c2) and inrange(d2),'C2/D2 inside IOHIDFamily text')

# build the object first (arm-driver compiles against OUR generated header)
header='''// Generated from the qualified 21H461 carrier; opaque private storage only.
#pragma once
#include <IOKit/IOService.h>
#include <IOKit/IOMemoryDescriptor.h>
class IOHIDDevice : public IOService {
 OSDeclareAbstractStructors(IOHIDDevice)
 unsigned char originalPrivate[0xd0-sizeof(IOService)];
public:
 using IOService::setProperty;
 IOReturn Dispatch(IORPC) override;
 void free() override;
 bool init(OSDictionary *properties=nullptr) override;
 bool setProperty(const OSSymbol *,OSObject *) override;
 bool willTerminate(IOService *,IOOptionBits) override;
 IOReturn configureReport(IOReportChannelList *,IOReportConfigureAction,void *,void *) override;
 IOReturn updateReport(IOReportChannelList *,IOReportUpdateAction,void *,void *) override;
 bool start(IOService *) override;
 void stop(IOService *) override;
 bool handleOpen(IOService *,IOOptionBits,void *) override;
 void handleClose(IOService *,IOOptionBits) override;
 bool handleIsOpen(const IOService *) const override;
 bool matchPropertyTable(OSDictionary *,SInt32 *) override;
 IOReturn message(UInt32,IOService *,void *) override;
 IOReturn newUserClient(task_t,void *,UInt32,OSDictionary *,IOUserClient **) override;
'''
named={}
for i in nr: named[i]=('report','virtual IOReturn newReportDescriptor(IOMemoryDescriptor **) const=0;')
for i in ntr: named.setdefault(i,('s','virtual OSString *newTransportString() const;'))
for i in npr: named.setdefault(i,('p','virtual OSString *newProductString() const;'))
for i in hr: named.setdefault(i,('r','virtual IOReturn handleReport(IOMemoryDescriptor *,unsigned,IOOptionBits);'))
for i in range(len(base),len(methods)):
    if i in named: header+=named[i][1]+'\n'
    else: header+=f' virtual __attribute__((deprecated("Unqualified prototype: never call from source"))) void opaque{i}();\n'
header+='};\nstatic_assert(sizeof(IOHIDDevice)==0xd0,"Original device instance size");\n'
(OUT/'OriginalHidDeviceABI.h').write_text(header)
print(run(['python3',ROOT/'scripts/build-arm-driver.py','NativeHidInput'],text=True),end='')
obj=OUT/'NativeHidInput.o';raw=obj.read_bytes();om=macho(raw)
st=next(p for c,p,_ in om['commands'] if c==2);sy,count,strings,_=struct.unpack_from('<4I',raw,st+8);symbols=[]
for i in range(count):
    ix,kind,section,_,va=struct.unpack_from('<IBBHQ',raw,sy+i*16)
    symbols.append((raw[strings+ix:raw.index(b'\0',strings+ix)].decode(),va,kind))
vt_o=next(va for name,va,_ in symbols if name=='__ZTV14NativeHidInput');relocations={}
for segment in om['segments']:
    for sec in segment['sections']:
        if sec['va']<=vt_o<sec['va']+sec['size']:
            ro,rc=struct.unpack_from('<2I',raw,sec['command_offset']+56)
            for i in range(rc):
                offset,bits=struct.unpack_from('<2I',raw,ro+i*8)
                if bits>>27&1 and bits>>28==0 and bits>>25&3==3:relocations[sec['va']+offset]=symbols[bits&0xffffff][0]
compiled=[relocations.get(vt_o+16+i*8) for i in range(len(methods))]
require(all(compiled) and vt_o+16+len(methods)*8 not in relocations,'Compiled exact '+str(len(methods))+'-slot vtable')
bindings={'__ZN11IOHIDDeviceC2EPK11OSMetaClass':c2,'__ZN11IOHIDDeviceD2Ev':d2,'__ZN11IOHIDDevice10gMetaClassE':gmc,'__ZTV11IOHIDDevice':vt}
owned=[]
for i,name in enumerate(compiled):
    if name.startswith(('__ZN14NativeHidInput','__ZNK14NativeHidInput')):owned.append(i)
    elif '11IOHIDDevice' in name:
        require(name in names and names[name]==methods[i],'compiled slot '+str(i)+' matches carrier target')
        bindings[name]=methods[i]
    else: require(i<len(base) and names.get(name)==methods[i],'inherited native method '+str(i))
undefined={n for n,_,k in symbols if k==1 and '11IOHIDDevice' in n}
require(undefined==set(bindings),'All and only actual original HID imports bound')
asm=OUT/'original-bindings.S';asm.write_text(''.join(f'.globl {n}\n.set {n}, {a:#x}\n' for n,a in sorted(bindings.items())))
sdk=run(['xcrun','--sdk','iphoneos','--show-sdk-path'],text=True).strip()
run(['xcrun','clang','-target','arm64-apple-ios17.0','-isysroot',sdk,'-c',asm,'-o',OUT/'hid-original-bindings.o'])
llvm=Path(run(['brew','--prefix','llvm'],text=True).strip())/'bin';late=OUT/'NativeHidInput.late.o'
run([llvm/'llvm-objcopy','--remove-section=__DATA,__mod_init_func','--globalize-symbol=__GLOBAL__sub_I_NativeHidInput.cpp',obj,late])
def code(data,image):
    s=next(s for g in image['segments'] for s in g['sections'] if s['name']=='__text');return data[s['fileoff']:s['fileoff']+s['size']]
require(code(raw,om)==code(late.read_bytes(),macho(late.read_bytes())),'Owned code unchanged by deferred metaclass registration')
params={'carrier_sha256':hashlib.sha256(b).hexdigest(),'hid_text_sha256':hid_text_sha,
        'base_slots':len(base),'abstract_slots':len(methods),'changed':changed,'pure':pure,
        'owned':owned,'bindings':bindings}
(OUT/'abi-audit.json').write_text(json.dumps(params,indent=2)+'\n')
print('PASS: 21H461-derived HID qualification (base=%d abstract=%d changed=%d pure=%s owned=%s)'%(
    len(base),len(methods),len(changed),pure,owned))