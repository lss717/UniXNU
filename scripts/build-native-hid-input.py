#!/usr/bin/env python3
"""Qualify an owned offline HID source against the unchanged target IOHIDDevice.

H764 port: every original-image constant is DERIVED from the actual carrier -
the current out/cheeseburger/kernel/kernel.macho prelinked with the unchanged
21H461 IOHIDFamily - and its kernel.json extents. Any mismatch against the
compiled object (vtable shape, imports, slot identity) still fails the build.
"""
import hashlib,json,os,shutil,struct,subprocess,sys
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
def inrange(address):
    return ext['va'] <= address < ext['va'] + ext['size']
# original vtables: scan qword runs until a null terminator
def ztv(sym):
    a=names.get(sym);return (a+16) if a is not None else None
# structurally find the IOHIDDevice vtable when its symbol was stripped:
# kernel.json records every pointer relocation (site -> new_target) that
# emit_prelink applied; slots inside the run can legitimately point to other
# modules (inherited IOService implementations), so acceptance is "any kernel
# VA" and continuity is measured over the relocated view of __DATA_CONST.
pmap={}
for x in meta.get('bindings',[]):
    try:
        ns=int(x['new_site'],16) if isinstance(x['new_site'],str) else x['new_site']
        nt=int(x['new_target'],16) if isinstance(x['new_target'],str) else x['new_target']
        pmap[ns]=nt
    except Exception: pass
KLO=0xfffffff000000000;KHI=0xfffffff040000000
def read_plain_qword(segext,off):
    a=segext['va']+off
    if a in pmap:return pmap[a]
    v,=struct.unpack_from('<Q',read(segext['va'],segext['size']),off)
    return v
def find_hid_vtable():
    de=e.get((KEY,'__DATA_CONST'));require(de is not None,'no IOHIDFamily __DATA_CONST extent')
    runs=[];i=16;cur=None
    for j in range(16,de['size']-7,8):
        v=read_plain_qword(de,j)
        ok=KLO<=v<KHI
        if ok:
            if cur is None:cur=[j,1]
            else:cur[1]+=1
        else:
            if cur and cur[1]>=150:runs.append(tuple(cur))
            cur=None
    if cur and cur[1]>=150:runs.append(tuple(cur))
    return runs,de
def scan(addr,cap=512):
    vals=[]
    for i in range(cap):
        v=pmap.get(addr+i*8)
        if v is None:
            try:v,=struct.unpack_from('<Q',b,backed_offset(m['segments'],addr+i*8,8,len(b)))
            except Exception: v=0
        if v==0:break
        vals.append(v)
    return vals
base=scan(ztv('__ZTV9IOService'))
require(base,'IOService vtable')
# The final prelinked kernel retains native IOService symbols but strips the
# original IOHIDFamily class-local symbols. Identify the unchanged 21H461
# IOHIDDevice vtable structurally, then derive its class-local entry points.
expected_changed=[0,1,7,12,14,21,23,76,81,82,86,87,91,92,93,101,132,140]
expected_hid_text_sha='7e4c5104814f2e773d5be13d092dec53ee44ba5a61a81264b229780406e86b72'
require(hid_text_sha==expected_hid_text_sha,'carrier IOHIDFamily __TEXT_EXEC is not 21H461')
pure_addr=names.get('___cxa_pure_virtual') or names.get('__cxa_pure_virtual')
require(pure_addr,'carrier has no C++ pure-virtual target export')
runs,data_const=find_hid_vtable()
require(runs,'no IOHIDDevice-shaped vtable run found')
scored=[]
for off,n in runs:
    vals=[read_plain_qword(data_const,off+k*8) for k in range(n)]
    delta=sum(1 for j in range(min(len(base),n)) if vals[j]!=base[j])
    pure=[i for i,a in enumerate(vals) if a==pure_addr]
    scored.append((delta,-n,off,vals,pure))
candidates=[x for x in scored if len(x[3])==207 and x[4]==[180]]
require(len(candidates)==1,'expected one 207-slot IOHIDDevice vtable with pure slot 180, got '+str([(x[2],len(x[3]),x[4]) for x in scored if x[4]]))
delta,_,off,methods,pure=candidates[0]
vptr=data_const['va']+off
zTV=vptr-16
require(len(base)==168 and all(methods) and delta<=20,'IOHIDDevice vtable shape base=%d hid=%d delta=%d'%(len(base),len(methods),delta))
changed=[i for i in range(len(base)) if methods[i]!=base[i]]
require(changed==expected_changed,'IOHIDDevice inherited-slot delta changed: '+str(changed))
# Itanium vtable header: vptr+16 is the virtual-method table. The class
# metadata pointer is stored 0x20 bytes before it and must resolve into the
# module's own __DATA extent after exact relocation.
data_ext=e.get((KEY,'__DATA'))
require(data_ext is not None,'carrier kernel.json has no IOHIDFamily __DATA extent')
gmc=pmap.get(vptr-0x20)
require(gmc is not None and data_ext['va']<=gmc<data_ext['va']+data_ext['size'],'IOHIDDevice gMetaClass binding missing or outside IOHIDFamily __DATA')
# C2 and D2 are adjacent to slot zero in this exact Apple binary. Verify the
# constructor, destructor and metaclass size instruction instead of relying on
# stripped class-local names.
c2=methods[0]-0x24;d2=methods[0]-4
require(inrange(c2) and inrange(d2),'C2/D2 outside IOHIDFamily text')
require(read(c2,32)==bytes.fromhex('fd7bbfa9fd0300912bd90094489100f008011791080000f9fd7bc1a8c0035fd6'),'IOHIDDevice C2 signature mismatch')
require(read(d2,4)==bytes.fromhex('28d90014'),'IOHIDDevice D2 signature mismatch')
require(read(c2-0x20,4)==bytes.fromhex('031a8052'),'IOHIDDevice instance size is not 0xd0')
require(read(methods[181]+0x4c,28)==bytes.fromhex('680240f9081543f9e00313aae20316aae30315aae40314aa00013fd6'),'IOHIDDevice handleReport ABI mismatch')
# Semantics fixed by the exact 21H461 IOHIDFamily text hash and class shape.
nr=[180];ntr=[171];npr=[173];hr=[181]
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
bindings={'__ZN11IOHIDDeviceC2EPK11OSMetaClass':c2,'__ZN11IOHIDDeviceD2Ev':d2,'__ZN11IOHIDDevice10gMetaClassE':gmc,'__ZTV11IOHIDDevice':zTV}
owned=[]
for i,name in enumerate(compiled):
    if name.startswith(('__ZN14NativeHidInput','__ZNK14NativeHidInput')):owned.append(i)
    elif '11IOHIDDevice' in name:
        require(inrange(methods[i]),'compiled IOHIDDevice slot '+str(i)+' outside carrier text')
        bindings[name]=methods[i]
    else: require(i<len(base) and names.get(name)==methods[i],'inherited native method '+str(i))
undefined={n for n,_,k in symbols if k==1 and '11IOHIDDevice' in n}
require(undefined==set(bindings),'All and only actual original HID imports bound')
asm=OUT/'original-bindings.S';asm.write_text(''.join(f'.globl {n}\n.set {n}, {a:#x}\n' for n,a in sorted(bindings.items())))
sdk=run(['xcrun','--sdk','iphoneos','--show-sdk-path'],text=True).strip()
run(['xcrun','clang','-target','arm64-apple-ios17.0','-isysroot',sdk,'-c',asm,'-o',OUT/'hid-original-bindings.o'])
objcopy=os.environ.get('LLVM_OBJCOPY') or next((shutil.which(x) for x in ('llvm-objcopy','llvm-objcopy-mp-20','llvm-objcopy-mp-19','llvm-objcopy-mp') if shutil.which(x)),None)
require(objcopy,'llvm-objcopy not found (set LLVM_OBJCOPY)')
late=OUT/'NativeHidInput.late.o'
run([objcopy,'--remove-section=__DATA,__mod_init_func','--globalize-symbol=__GLOBAL__sub_I_NativeHidInput.cpp',obj,late])
def code(data,image):
    s=next(s for g in image['segments'] for s in g['sections'] if s['name']=='__text');return data[s['fileoff']:s['fileoff']+s['size']]
require(code(raw,om)==code(late.read_bytes(),macho(late.read_bytes())),'Owned code unchanged by deferred metaclass registration')
params={'carrier_sha256':hashlib.sha256(b).hexdigest(),'hid_text_sha256':hid_text_sha,
        'base_slots':len(base),'abstract_slots':len(methods),'changed':changed,'pure':pure,
        'vtable':hex(vptr),'constructor':hex(c2),'destructor':hex(d2),'metaclass':hex(gmc),
        'instance_size':0xd0,'semantic_slots':{'newTransportString':ntr,'newProductString':npr,
        'newReportDescriptor':nr,'handleReport':hr},'owned':owned,'bindings':bindings,
        'source_sha256':hashlib.sha256((ROOT/'drivers/NativeHidInput/NativeHidInput.cpp').read_bytes()).hexdigest(),
        'runtime_qualified':False}
(OUT/'abi-audit.json').write_text(json.dumps(params,indent=2)+'\n')
print('PASS: 21H461-derived HID qualification (base=%d abstract=%d changed=%d pure=%s owned=%s)'%(
    len(base),len(methods),len(changed),pure,owned))