// NativeTouchSyna: bring-up driver for the OnePlus 5 (cheeseburger) Synaptics
// S3320 touch controller, spoken over the QUPv2 BLSP2 SE5 I2C master at
// 0xc179000, fingers published through the offline HID source
// (drivers/NativeHidInput) exactly as its sink contract expects.
//
// Boot argument cheeseburger-touch=1 arms everything; the display path is not
// required and nothing here changes it. Hardware facts were read from the
// live device tree and the unchanged 4.4 vendor drivers:
//   S3320 slave 0x20; SDA GPIO_87, SCL GPIO_88 (function blsp_i2c5); ATTN
//   GPIO_125 (falling, wake); RESET GPIO_89; rails pm8998 L6/L28 assumed up.
//   Page-0 register map (synaptics_driver_s3320.c): 0xDD = F12 {query,cmd,
//   ctrl,data} bases, 0xE3 = F01 bases; object attention = 2 bytes at 0x0C;
//   records are 8 bytes each at the F12 data base: [status, xlo, xhi&0xf,
//   ylo, yhi&0xf, z, rawx, rawy].
// The I2C sequencer follows i2c-msm-v2.c's FIFO-mode TAG2 mini-core path;
// every failure dumps the QUP registers so a stall is identifiable offline.
#include <IOKit/IOService.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <libkern/c++/OSDictionary.h>
extern "C" {
#include <pexpert/pexpert.h>
extern struct kmod_info g_kernel_kmod_info;
}

/* H764-T: this module OWNS the frame globals NativeHidInput reads (kits/sheng
 * TouchProbe never existed in this tree; the declarations in NativeHidInput.cpp
 * were dangling because its builder never ran). */
extern "C" {
volatile uint32_t native_touch_seq=0, native_touch_count=0, native_touch_hid_reports=0;
volatile int native_touch_xs[12]={}, native_touch_ys[12]={}, native_touch_ids[12]={};
}
typedef void (*TouchSink)(void *);

// Call the sink callback registered by NativeHidInput (via native_touch_set_sink
// capture at publish time is internal to HID; the HID side stores it, so on the
// release edge we bump seq and publish through the same globals the event driver
// reads - the sink pointer lives in NativeHidInput, re-acquired here is not
// exposed; instead publish a zero-count frame the same way NativeHidInput
// expects: bump seq and let the HID device tick drain it).
static TouchSink gTouchSink=nullptr;static void *gTouchSinkTarget=nullptr;
extern "C" void native_touch_set_sink(TouchSink cb,void *target){gTouchSink=cb;gTouchSinkTarget=target;}
static void touchSinkNotify(){if(gTouchSink)gTouchSink(gTouchSinkTarget);}
extern "C" void native_touch_set_sink(TouchSink, void *);

// QUPv2 HS SE registers (i2c-msm-v2.h)
enum : unsigned { QUP_CONFIG=0x00,QUP_STATE=0x04,QUP_IO_MODES=0x08,QUP_SW_RESET=0x0C,
    QUP_OPERATIONAL=0x18,QUP_ERROR_FLAGS=0x1C,QUP_ERROR_FLAGS_EN=0x20,QUP_OPERATIONAL_MASK=0x28,QUP_HW_VERSION=0x30,
    QUP_MX_OUTPUT_COUNT=0x100,QUP_OUT_FIFO=0x110,QUP_MX_INPUT_COUNT=0x200,
    QUP_MX_READ_COUNT=0x208,QUP_IN_FIFO=0x210,I2C_M_CLK=0x400,I2C_M_CONFIG=0x408,I2C_M_STATUS=0x410 };
enum : uint32_t { TAG_START=0x81,TAG_WRITE=0x82,TAG_WRITE_STOP=0x83,TAG_READ_STOP=0x87 };
static const uint32_t kSlave=0x20;

static void busyUs(uint64_t us){uint64_t t0,t;
    __asm__ volatile("isb\n\tmrs %0, cntpct_el0":"=r"(t0));
    do{__asm__ volatile("isb\n\tmrs %0, cntpct_el0":"=r"(t));}while((t-t0)/24<us);}

class NativeTouchSyna;
static NativeTouchSyna *gTouch=nullptr;

class NativeTouchSyna : public IOService {
    OSDeclareDefaultStructors(NativeTouchSyna)
    OSSharedPtr<IOMemoryMap> seMap,tlmmMap,gccMap;
    volatile uint32_t *se=nullptr,*tlmm=nullptr,*gcc=nullptr;
    IOTimerEventSource *timer=nullptr;
    unsigned muxFound=0;
    uint32_t f12Data=0,f12Attn=0x0C;
    uint32_t touchFrames=0,attFrames=0,failStreak=0;
    uint32_t lastCount=0;
    bool armed=false;
    static void tick(OSObject *,IOTimerEventSource *);
    uint32_t seR(unsigned o){return se[o/4];}
    void seW(unsigned o,uint32_t v){se[o/4]=v;}
    bool stateTo(uint32_t want){seW(QUP_STATE,want);
        for(unsigned i=0;i<2000;++i){uint32_t s=seR(QUP_STATE);
            if((s&4u)&&((s&3u)==(want&3u)))return true;busyUs(2);}return false;}
    void dump(const char *why){IOLog("NATIVE_TOUCH_SYN: %s cfg=%08x state=%08x io=%08x op=%08x err=%08x wc=%x rc=%x ic=%x sts=%08x\n",
        why,seR(QUP_CONFIG),seR(QUP_STATE),seR(QUP_IO_MODES),seR(QUP_OPERATIONAL),seR(QUP_ERROR_FLAGS),
        seR(QUP_MX_OUTPUT_COUNT),seR(QUP_MX_READ_COUNT),seR(QUP_MX_INPUT_COUNT),seR(I2C_M_STATUS));}
    bool xfer(const uint8_t *tx,unsigned txLen,uint8_t *rx,unsigned rxLen);
    bool pageSelect(uint8_t page){uint8_t b[2]={0xFF,page};return xfer(b,2,nullptr,0);}
    bool readReg(uint8_t reg,uint8_t *out,unsigned len){return xfer(&reg,1,out,len);}
    volatile uint32_t *cfg(unsigned n){return tlmm+n*2;}
    int bringUp();
    void poll();
public:
    bool start(IOService *provider) override;
    bool arm();
    void stop(IOService *provider) override;
};
OSDefineMetaClassAndStructors(NativeTouchSyna,IOService)

bool NativeTouchSyna::xfer(const uint8_t *tx,unsigned txLen,uint8_t *rx,unsigned rxLen){
    if(!stateTo(3))return false;               // PAUSE while loading
    uint32_t fifo[16];unsigned words=0;
    if(txLen){
        uint32_t op=rxLen?TAG_WRITE:TAG_WRITE_STOP;
        fifo[words++]=((txLen&0xffff)<<24)|(op<<16)|(kSlave<<8)|TAG_START;
        for(unsigned i=0;i<txLen;i+=4){uint32_t w=0;
            for(unsigned j=0;j<4&&i+j<txLen;++j)w|=uint32_t(tx[i+j])<<(8*j);
            fifo[words++]=w;}
    }
    if(rxLen)
        fifo[words++]=((rxLen&0xffff)<<24)|(TAG_READ_STOP<<16)|(kSlave<<8)|TAG_START;
    if(!words||words>16)return false;
    for(unsigned i=0;i<words;++i)seW(QUP_OUT_FIFO,fifo[i]);
    seW(QUP_MX_OUTPUT_COUNT,0);seW(QUP_MX_INPUT_COUNT,0);
    seW(QUP_MX_READ_COUNT,rxLen);
    if(!stateTo(1)){dump("run");return false;}
    bool ok=false,nack=false;
    for(unsigned i=0;i<200;++i){
        if(seR(QUP_ERROR_FLAGS)&8u){nack=true;break;}
        if(seR(I2C_M_STATUS)&8u){nack=true;break;}
        unsigned left=rxLen?(seR(QUP_MX_READ_COUNT)&0xffff):0;
        bool wrDone=txLen?((seR(QUP_OPERATIONAL)&0x400)||!(seR(QUP_MX_OUTPUT_COUNT)&0xffff)):true;
        if(wrDone&&(!rxLen||left==0)){ok=true;break;}
        busyUs(50);}
    uint32_t err=seR(QUP_ERROR_FLAGS),sts=seR(I2C_M_STATUS);
    if(ok&&rx){
        for(unsigned i=0;i<rxLen;i+=4){uint32_t w=seR(QUP_IN_FIFO);
            for(unsigned j=0;j<4&&i+j<rxLen;++j)rx[i+j]=uint8_t(w>>(8*j));}}
    if(!ok&&!nack){if(failStreak<4){dump("timeout");IOLog("NATIVE_TOUCH_SYN: last err=%08x sts=%08x\n",err,sts);}}
    seW(QUP_ERROR_FLAGS,seR(QUP_ERROR_FLAGS));
    if(nack){++failStreak;return false;}
    if(!ok){++failStreak;return false;}
    failStreak=0;return true;
}

int NativeTouchSyna::bringUp(){
    // H789: clocks BEFORE any SE access. The old order read QUP_HW_VERSION while the
    // QUP5 clock branch was still gated - an unclocked BLSP register access can hang
    // the bus, which fits the silent ~15 s pre-ring pre-USB deaths of H782b/H788.
    // The shared BLSP2 AHB CCGRP (0x25004) becomes READ-ONLY for us (DinnerABC
    // fail-closed policy): force-gating it could break every other BLSP2 consumer.
    uint32_t cbcr0=gcc[0x2E008/4],ahb0=gcc[0x25004/4];
    IOLog("NATIVE_TOUCH_SYN: stage=2 pre cbcr=%08x ahb=%08x\n",cbcr0,ahb0);
    if((cbcr0&(1u<<4))==0&&(cbcr0&(1u<<31))==0){
        gcc[0x2E020/4]=(1u<<28)|(1u<<8);            // CMD_RCGR: CXO + UPDATE (QUP5 only)
        for(int i=0;i<200;i++){if(((gcc[0x2E028/4]>>8)&0xfu)==1)break;busyUs(10);}
        gcc[0x2E008/4]=(1u<<31)|(1u<<4);            // CBCR: FORCE + ENABLE (QUP5 branch only)
    }
    uint32_t hw=seR(QUP_HW_VERSION);
    IOLog("NATIVE_TOUCH_SYN: SE hw=%08x cbcr=%08x\n",hw,gcc[0x2E008/4]);
    if(hw==0u||hw==0xffffffffu){IOLog("NATIVE_TOUCH_SYN: stage=2 fail (SE reads dead)\n");return -2;}
    // SE reset and TAG2 mini-core configuration (mirrors i2c_msm_qup_init)
    seW(QUP_SW_RESET,1);for(int i=0;i<200&&seR(QUP_SW_RESET);++i)busyUs(2);
    seW(QUP_CONFIG,0x207u);
    seW(QUP_IO_MODES,(1u<<15)|(1u<<14));           // PACK+UNPACK, FIFO mode (00)
    seW(QUP_ERROR_FLAGS_EN,0);seW(QUP_OPERATIONAL_MASK,0);
    seW(I2C_M_CONFIG,1u);                          // TAG2
    seW(I2C_M_CLK,(14u<<16)|28u);                  // 400k fs=28 ht=14
    stateTo(0);
    // TLMM: 87/88 mux sweep 1..7; 89 output high; 125 input with pull-up
    volatile uint32_t *r89=cfg(89);
    *r89=(*r89&~(0x1f8fcu))|(1u<<8);               // mux 0 gpio + output enable
    volatile uint32_t *c1=cfg(89)+1;               // CONFIG1: out data bit 0 on v3
    *c1|=1u;
    volatile uint32_t *r125=cfg(125);
    *r125=(*r125&~(0x1f8fcu))|(1u<<9)|(1u<<13);    // mux 0 gpio + input enable + pull up
    for(unsigned m=1;m<=7;++m){
        volatile uint32_t *a=cfg(87),*b=cfg(88);
        *a=(*a&~(7u<<10))|(m<<10);*b=(*b&~(7u<<10))|(m<<10);
        uint8_t sel[2]={0xFF,0x00};
        if(!xfer(sel,2,nullptr,0))continue;
        uint8_t dd[4]={};if(!readReg(0xDD,dd,4))continue;
        muxFound=m;f12Data=dd[3];
        IOLog("NATIVE_TOUCH_SYN: ACK mux=%u F12 q/c/ctl/data=%02x/%02x/%02x/%02x\n",m,dd[0],dd[1],dd[2],dd[3]);
        uint8_t f01[4]={};if(readReg(0xE3,f01,4))
            IOLog("NATIVE_TOUCH_SYN: F01 q/c/ctl/data=%02x/%02x/%02x/%02x\n",f01[0],f01[1],f01[2],f01[3]);
        uint8_t id[8]={};if(readReg(static_cast<uint8_t>(f01[0]+11),id,4))
            IOLog("NATIVE_TOUCH_SYN: device id=%02x%02x%02x%02x\n",id[0],id[1],id[2],id[3]);
        return 0;
    }
    dump("no ACK on any mux");
    return -1;
}

void NativeTouchSyna::poll(){
    if(!muxFound)return;
    if(!pageSelect(0)){if(failStreak>200)muxFound=0;return;}
    uint8_t att[2]={0,0};
    if(!readReg(static_cast<uint8_t>(f12Attn),att,2))return;
    unsigned n=0;for(unsigned i=0;i<16;++i)if((i<8?(att[0]>>i):(att[1]>>(i-8)))&1u)++n;
    if(!n){
        if(lastCount){native_touch_count=0;native_touch_seq=native_touch_seq+1;touchFrames=touchFrames+1;
            touchSinkNotify();}
        lastCount=0;
        if(touchFrames&&touchFrames%64==0)IOLog("NATIVE_TOUCH_SYN: released seq=%u\n",native_touch_seq);
        return;}
    if(n>10)return;
    uint8_t buf[1+80];
    if(!readReg(static_cast<uint8_t>(f12Data),buf,1+n*8))return;
    unsigned cnt=0;
    for(unsigned i=0;i<n;++i){const uint8_t *r=buf+1+i*8;unsigned status=r[0];
        if(!(status&7u))continue;
        unsigned x=(unsigned(r[2]&0xf)<<8)|r[1];unsigned y=(unsigned(r[4]&0xf)<<8)|r[3];
        if(cnt<12){native_touch_xs[cnt]=int(x);native_touch_ys[cnt]=int(y);native_touch_ids[cnt]=int(status>>5);}
        ++cnt;}
    native_touch_count=cnt;native_touch_seq=native_touch_seq+1;attFrames=attFrames+1;
    if(attFrames<=8||attFrames%128==0)
        IOLog("NATIVE_TOUCH_SYN: attn seq=%u n=%u x0=%d y0=%d status0=%02x\n",
            native_touch_seq,cnt,native_touch_xs[0],native_touch_ys[0],buf[1]);
    lastCount=cnt;touchSinkNotify();
}

void NativeTouchSyna::tick(OSObject *,IOTimerEventSource *){
    NativeTouchSyna *d=gTouch;
    if(d){d->poll();if(d->timer)d->timer->setTimeoutMS(40);}
}

bool NativeTouchSyna::start(IOService *provider){
    if(!IOService::start(provider))return false;
    // H788: kext-boot auto-matching NEVER touches hardware - early bringUp()/MMIO was
    // convicted for the pre-CDC EDL death by the H782b-vs-H787 pair. The late bsd_init
    // hook calls arm() explicitly once UFS/USB/clocks are settled.
    setProperty("touchStartIdle",1u);
    return true;
}

bool NativeTouchSyna::arm(){
    if(armed)return true;
    {IODeviceMemory *mem=IODeviceMemory::withRange(0xc179000ULL,0x1000);
        if(mem){seMap=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!seMap){IOLog("NATIVE_TOUCH_SYN: SE map failed\n");return false;}
        se=reinterpret_cast<volatile uint32_t *>(seMap->getAddress());}
    {IODeviceMemory *mem=IODeviceMemory::withRange(0x03400000ULL,0x300000);
        if(mem){tlmmMap=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!tlmmMap){IOLog("NATIVE_TOUCH_SYN: TLMM map failed\n");return false;}
        tlmm=reinterpret_cast<volatile uint32_t *>(tlmmMap->getAddress());}
    {IODeviceMemory *mem=IODeviceMemory::withRange(0x00100000ULL,0x40000);
        if(mem){gccMap=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!gccMap){IOLog("NATIVE_TOUCH_SYN: GCC map failed\n");return false;}
        gcc=reinterpret_cast<volatile uint32_t *>(gccMap->getAddress());}
    IOLog("NATIVE_TOUCH_SYN: windows mapped se=%p\n",(void *)se);
    int rc=bringUp();
    setProperty("touchAlive",rc==0?1u:0u);
    if(rc==0){auto wl=getWorkLoop();timer=IOTimerEventSource::timerEventSource(this,&NativeTouchSyna::tick);
        if(wl&&timer&&wl->addEventSource(timer)==kIOReturnSuccess)timer->setTimeoutMS(200);
        else IOLog("NATIVE_TOUCH_SYN: timer attach failed\n");}
    armed=true;
    return rc==0;
}

void NativeTouchSyna::stop(IOService *provider){
    if(timer){if(auto wl=getWorkLoop())wl->removeEventSource(timer);OSSafeReleaseNULL(timer);}
    IOService::stop(provider);
}

// Boot integration: called from the legacy display probe once the display path
// has settled; also publishes the NativeHidInput digitizer device (touch-only
// personality) through the same metaclass window, following the dizi pattern.
/* The kernel link is -undefined error: optional HID symbols are WEAK DEFINITIONS here.
 * When the qualified NativeHidInput archive is linked, its strong definitions win;
 * otherwise these fall back to "no HID stage". */
extern "C" void native_hid_static_init(void) __asm__("__GLOBAL__sub_I_NativeHidInput.cpp") __attribute__((weak));
void native_hid_static_init(void){}
extern "C" void native_touch_syna_static_init(void) __asm__("__GLOBAL__sub_I_NativeTouchSyna.cpp");
extern "C" IOService *native_hid_touch_allocate(void) __attribute__((weak));
IOService *native_hid_touch_allocate(void){return nullptr;}
extern "C" int OSKextLoadKextWithIdentifier(const char *);
extern "C" void native_touch_syna_probe(void){
    unsigned v=0;
    if(!PE_parse_boot_argn("cheeseburger-touch",&v,sizeof v)||v!=1){return;}
    if(gTouch)return;
    int hidLoad=OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    IOLog("NATIVE_TOUCH_SYN: iohid load=%d\n",hidLoad);
    void *handle=OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if(!handle){IOLog("NATIVE_TOUCH_SYN: preModLoad failed\n");return;}
    native_touch_syna_static_init();
    native_hid_static_init();
    OSMetaClass::postModLoad(handle);
    IOService *resource=IOService::getResourceService();
    if(!resource){IOLog("NATIVE_TOUCH_SYN: no resource service\n");return;}
    IOService *hid=native_hid_touch_allocate();
    IOLog("NATIVE_TOUCH_SYN: hid allocate=%s\n",hid?"ok":"absent (HID archive not linked)");
    if(hid&&hid->init()){
        if(hid->attach(resource))hid->start(resource);
        else {IOLog("NATIVE_TOUCH_SYN: hid attach failed\n");hid->release();}
    } else if(hid) IOLog("NATIVE_TOUCH_SYN: hid init failed\n");
    NativeTouchSyna *d=new NativeTouchSyna;
    if(d&&d->init()){
        if(d->attach(resource)){gTouch=d;
            if(!d->start(resource)){IOLog("NATIVE_TOUCH_SYN: start failed\\n");}
            else if(!d->arm()){IOLog("NATIVE_TOUCH_SYN: arm failed\\n");}}
        else {IOLog("NATIVE_TOUCH_SYN: attach failed\n");d->release();}
    } else if(d) IOLog("NATIVE_TOUCH_SYN: alloc failed\n");
}