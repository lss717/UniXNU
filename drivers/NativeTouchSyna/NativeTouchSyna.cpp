// NativeTouchSyna: bring-up driver for the OnePlus 5 (cheeseburger) Synaptics
// S3320 touch controller over the QUPv2.2.1 SE at 0xc179000 (BLSP1_QUP5),
// fingers published through the offline HID sink contract.
//
// H790: the hardware layer is ported from the working DinnerABC cheeseburger
// recipe (package/BoardRuntime/CheeseburgerTouch.cpp) after H782b/H788/H789
// died at the first SE access: the old code clocked BLSP2_QUP5 with FORCE+bit4
// semantics (clearing an enabled BIT(0) branch!) while the SE sits on BLSP1,
// wrote the shared BLSP2 AHB STATUS as if it were an enable, and indexed TLMM
// with an 8-byte stride where msm8998 pages each pin 0x1000 apart. Facts now
// follow mainline gcc-msm8998/msm8998.dtsi: BLSP1_QUP5 i2c@c179000, branch
// enable 0x21008 BIT(0), AHB enable 0x52004 BIT(17), halt status 0x17004,
// pins 87/88 mux 3 (blsp_i2c5), reset 89, attention 125.
#include <IOKit/IOService.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSKext.h>
#include <IOKit/OSMessageNotification.h>   // OSNoRetain (kept from the pre-H790 file)
extern "C" {
#include <kern/thread.h>
#include <kern/sched_prim.h>
}
extern "C" {
#include <pexpert/pexpert.h>
extern struct kmod_info g_kernel_kmod_info;
}

extern "C" {
volatile uint32_t native_touch_seq=0, native_touch_count=0, native_touch_hid_reports=0;
volatile int native_touch_xs[12]={}, native_touch_ys[12]={}, native_touch_ids[12]={};
volatile uint32_t native_touch_raw_max_x=4095, native_touch_raw_max_y=4095;
// DinnerABC/UniXNU-cheeseburger commit a42377d proved that this panel is
// mounted inverted but the iOS UI is already upright: raw axes must not be
// flipped or swapped. Keep the boot argument as the one-axis retry override.
volatile uint32_t native_touch_max_x=30480,native_touch_max_y=20320,native_touch_transform=0;
}
extern volatile uint32_t native_legacy_transfer_calls;
extern volatile uint32_t native_hid_key_home_command;
typedef void (*TouchSink)(void *);
static TouchSink gTouchSink=nullptr;static void *gTouchSinkTarget=nullptr;
extern "C" void native_touch_set_sink(TouchSink cb,void *target){gTouchSink=cb;gTouchSinkTarget=target;}
static void touchSinkNotify(){if(gTouchSink)gTouchSink(gTouchSinkTarget);}
extern "C" void native_touch_set_sink(TouchSink, void *);
#include "NativeCheeseburgerButtons.inc"

// H902: bounded RMI4 descriptor parser. F12 function/control/data register
// numbers are not fixed: Control8 and Data1 live at descriptor-relative offsets.
struct NativeRmiItem {uint8_t number,size,offset;uint8_t subcount;};
struct NativeRmiDesc {NativeRmiItem items[40];uint8_t count;};

// QUPv2.2.1 SE registers (i2c-qup.c layout)
enum : unsigned { QUP_CONFIG=0x00,QUP_STATE=0x04,QUP_IO_MODES=0x08,QUP_SW_RESET=0x0C,
    QUP_OPERATIONAL=0x18,QUP_ERROR_FLAGS=0x1C,QUP_HW_VERSION=0x30,QUP_MX_OUTPUT_COUNT=0x100,QUP_OUT_FIFO=0x110,
    QUP_MX_DATA_WR_COUNT=0x150,QUP_MX_INPUT_COUNT=0x200,QUP_MX_READ_COUNT=0x208,
    QUP_IN_FIFO=0x218,I2C_M_CLK=0x400,I2C_M_STATUS=0x404,QUP_I2C_MASTER_GEN=0x408 };
enum : uint32_t { QP_CONFIG=0x207u, QP_NO_INPUT=0x80u, QP_IO_REPACK=0xC000u, QP_IO_IN_BLK=0x1000u,
    QP_OP_OUT_SVC=0x100u, QP_OP_IN_SVC=0x200u, QP_OP_OUT_DONE=0x400u, QP_OP_IN_BLK_REQ=0x2000u,
    QP_STATUS_NACK=0x8u, QP_STATUS_MASK=0x38000fcu, QP_STATUS_BUSY=0x100u };
enum : uint32_t { TAG_START=0x81,TAG_WRITE_STOP=0x83,TAG_READ_STOP=0x87 };
static const uint32_t kSlave=0x20;
static constexpr unsigned kTlmmGpioIoWord = 0x04 / sizeof(uint32_t);

static void busyUs(uint64_t us){uint64_t t0,t;
    __asm__ volatile("isb\n\tmrs %0, cntpct_el0":"=r"(t0));
    do{__asm__ volatile("isb\n\tmrs %0, cntpct_el0":"=r"(t));}while((t-t0)/24<us);}

class NativeTouchSyna;
static NativeTouchSyna *gTouch=nullptr;
static bool gHidStarted=false;
static int gHidLoad=-999,gHidEventLoad=-999,gHidMetaStatus=-999;
static uint32_t gHidClassSize=0;
static int native_touch_hid_start(void);
extern "C" IOService *native_hid_touch_allocate(void) __attribute__((weak));

class NativeTouchSyna : public IOService {
    OSDeclareDefaultStructors(NativeTouchSyna)
    OSSharedPtr<IOMemoryMap> seMap,gccMap,pinMap[4];
    volatile uint32_t *se=nullptr,*gcc=nullptr,*pin[4]={};
    IOTimerEventSource *timer=nullptr;
    IOTimerEventSource *armTimer=nullptr;
    IOWorkLoop *ownWl=nullptr;   // H791b: this IOService has no loop before start(); we own ours
    uint32_t hbTicks=0;
    unsigned outFifo=0,inFifo=0,outBlock=0,inBlock=0;
    uint32_t clockCtl=0x300|93;
    uint32_t f12Query=0,f12Control=0,f12Data=0,f12Attn=0x0C;
    uint32_t touchObjects=10,touchPacket=80;
    uint32_t touchFrames=0,attFrames=0,failStreak=0;
    uint32_t lastCount=0;
    bool armed=false;
    static void tick(OSObject *,IOTimerEventSource *);
    static void armFired(OSObject *,IOTimerEventSource *);
    uint32_t seR(unsigned o){uint32_t x=se[o/4];__asm__ volatile("dmb sy":::"memory");return x;}
    void seW(unsigned o,uint32_t v){se[o/4]=v;__asm__ volatile("dsb sy":::"memory");}
    int qupState(unsigned req,unsigned mask){for(unsigned i=0;i<200;++i){uint32_t v=seR(QUP_STATE);
        if((v&4u)&&((v&mask)==req))return 0;busyUs(1000);}return -5;}
    int qupSetState(unsigned s){int e;if((e=qupState(0,0)))return e;seW(QUP_STATE,s);return qupState(s,3);}
    int qupSizes(unsigned m){static const unsigned bs[]={4,16,32};
        unsigned ob=m&3,ib=(m>>5)&3;if(ob>2||ib>2)return -56;
        outBlock=bs[ob];outFifo=outBlock*(2<<((m>>2)&7));
        inBlock=bs[ib];inFifo=inBlock*(2<<((m>>7)&7));return 0;}
    int qupInit(){int e;if(qupState(0,0))return -5;seW(QUP_SW_RESET,1);
        if((e=qupState(0,3)))return e;
        unsigned m=seR(QUP_IO_MODES);if(qupSizes(m))return -56;
        uint32_t st=seR(I2C_M_STATUS)&QP_STATUS_MASK;if(st)seW(I2C_M_STATUS,st);
        seW(QUP_CONFIG,QP_CONFIG);seW(QUP_I2C_MASTER_GEN,1);
        if((e=qupState(0x10,0x10)))return e;
        seW(QUP_ERROR_FLAGS,0x7c);return 0;}
    void qupPush(const uint8_t *p,unsigned n){for(unsigned i=0;i<n;i+=4){uint32_t w=0;
        for(unsigned k=0;k<4&&i+k<n;++k)w|=uint32_t(p[i+k])<<(8*k);seW(QUP_OUT_FIFO,w);}}
    int qupErrors(){uint32_t st=seR(I2C_M_STATUS),er=seR(QUP_ERROR_FLAGS);
        if(st&QP_STATUS_MASK){IOLog("NATIVE_TOUCH_SYN: QUP master error sts=%08x err=%08x nack=%u\n",st,er,(st&QP_STATUS_NACK)?1u:0u);seW(I2C_M_STATUS,st&QP_STATUS_MASK);return (st&QP_STATUS_NACK)?-6:-7;}
        if(er&0x7cu){seW(QUP_ERROR_FLAGS,er&0x7cu);return -7;}return 0;}
    void dump(const char *why){IOLog("NATIVE_TOUCH_SYN: %s cfg=%08x state=%08x io=%08x op=%08x err=%08x sts=%08x\n",
        why,seR(QUP_CONFIG),seR(QUP_STATE),seR(QUP_IO_MODES),seR(QUP_OPERATIONAL),seR(QUP_ERROR_FLAGS),seR(I2C_M_STATUS));}
    bool qupTransfer(const uint8_t *tx,unsigned nt,uint8_t *rx,unsigned nr);
    void scanOtherSEs();
    int bringUp();
    void poll();
public:
    bool start(IOService *provider) override;
    bool arm();
    void stop(IOService *provider) override;
    bool pageSelect(uint8_t page){uint8_t b[2]={0xFF,page};return qupTransfer(b,2,nullptr,0);}
    bool readReg(unsigned reg,uint8_t *out,unsigned len){if(reg>0xff)return false;uint8_t a[1]={uint8_t(reg)};
        return qupTransfer(a,1,out,len);}
    bool readPageReg(uint16_t reg,uint8_t *out,unsigned len){
        if(!pageSelect(uint8_t(reg>>8)))return false;
        return readReg(reg&0xff,out,len);
    }
    static const NativeRmiItem *descriptorItem(const NativeRmiDesc &d,uint8_t number){
        for(unsigned i=0;i<d.count;++i)if(d.items[i].number==number)return &d.items[i];
        return nullptr;
    }
    bool readDescriptor(uint16_t base,NativeRmiDesc &desc){
        desc.count=0;uint8_t n=0,presence[35]={},sizes[255]={};
        if(!readPageReg(base,&n,1)||!n||n>sizeof(presence))return false;
        if(!readPageReg(base+1,presence,n))return false;
        const unsigned prefix=presence[0]?1:3;
        const unsigned size=presence[0]?presence[0]:(unsigned(presence[1])|unsigned(presence[2])<<8);
        if(n<prefix||!size||size>sizeof(sizes))return false;
        if(!readPageReg(base+2,sizes,size))return false;
        unsigned at=0,offset=0;
        for(unsigned bit=0;bit<(n-prefix)*8;++bit){
            if(!(presence[prefix+bit/8]&(1u<<(bit%8))))continue;
            if(desc.count>=sizeof(desc.items)/sizeof(desc.items[0])||at>=size)return false;
            unsigned itemSize=sizes[at++],subcount=0;
            if(!itemSize){if(at+2>size)return false;itemSize=unsigned(sizes[at])|unsigned(sizes[at+1])<<8;at+=2;}
            if(!itemSize){if(at+4>size)return false;itemSize=unsigned(sizes[at])|unsigned(sizes[at+1])<<8|unsigned(sizes[at+2])<<16|unsigned(sizes[at+3])<<24;at+=4;}
            if(!itemSize||itemSize>255)return false;
            uint8_t bits;
            do{ if(at>=size)return false;bits=sizes[at++];for(unsigned k=0;k<7;++k)if(bits&(1u<<k))++subcount; }while(bits&0x80);
            desc.items[desc.count++]={uint8_t(bit),uint8_t(itemSize),uint8_t(offset++),uint8_t(subcount)};
        }
        return desc.count!=0;
    }
};
OSDefineMetaClassAndStructors(NativeTouchSyna,IOService)

bool NativeTouchSyna::qupTransfer(const uint8_t *tx,unsigned nt,uint8_t *rx,unsigned nr){
    unsigned txLen=nt?nt+4:0,rxLen=nr?nr+2:0;
    if(!nt&&!nr)return false;
    static unsigned pageZeroLogs = 0;
    const bool tracePageZero = nt == 2 && nr == 0 && tx[0] == 0xff && tx[1] == 0 && pageZeroLogs < 8;
    if(qupInit())return false;
    if(txLen>outFifo||nr>254)return false;
    bool rxBlk=rxLen>inFifo;
    seW(QUP_IO_MODES,QP_IO_REPACK|(rxBlk?QP_IO_IN_BLK:0));
    seW(QUP_MX_OUTPUT_COUNT,0);seW(QUP_MX_DATA_WR_COUNT,0);seW(QUP_MX_INPUT_COUNT,0);seW(QUP_MX_READ_COUNT,0);
    const uint8_t wa = kSlave << 1, ra = wa | 1;
    int e=0;
    if(nt){
        seW(QUP_MX_DATA_WR_COUNT,txLen);seW(QUP_MX_READ_COUNT,0);
        seW(QUP_CONFIG,QP_CONFIG|(nr?0:QP_NO_INPUT));
        if((e=qupSetState(1)))return false;
        seW(I2C_M_CLK,clockCtl);
        if((e=qupSetState(3)))return false;
        if (tracePageZero) {
            ++pageZeroLogs;
            const uint32_t before = seR(I2C_M_STATUS);
            if (before & QP_STATUS_MASK) {
                seW(I2C_M_STATUS, before & QP_STATUS_MASK);
            }
            const uint32_t after = seR(I2C_M_STATUS);
            IOLog("NATIVE_TOUCH_SYN: H818 page arm state=%08x clk=%08x count=%u sts=%08x->%08x sda=%u scl=%u\n",
                seR(QUP_STATE), seR(I2C_M_CLK), seR(QUP_MX_DATA_WR_COUNT),
                before, after, pin[0][kTlmmGpioIoWord] & 1u, pin[1][kTlmmGpioIoWord] & 1u);
            if ((after & (QP_STATUS_MASK | QP_STATUS_BUSY)) || seR(I2C_M_CLK) != clockCtl ||
                seR(QUP_MX_DATA_WR_COUNT) != txLen || (seR(QUP_ERROR_FLAGS) & 0x7cu)) {
                return false;
            }
        }
        uint8_t h[4]={TAG_START,wa,uint8_t(nr?0x82u:TAG_WRITE_STOP),uint8_t(nt)};
        qupPush(h,4);qupPush(tx,nt);
        if((e=qupSetState(1)))return false;
        bool txDone = false;
        for(unsigned ms=0;ms<50;++ms){
            if(qupErrors())return false;
            uint32_t op=seR(QUP_OPERATIONAL);
            if(op&QP_OP_OUT_SVC)seW(QUP_OPERATIONAL,QP_OP_OUT_SVC);
            if(op&QP_OP_OUT_DONE){seW(QUP_OPERATIONAL,QP_OP_OUT_DONE);txDone=true;break;}
            busyUs(1000);}
        if(!txDone){dump("QUP TX completion timeout");return false;}
        if(nr&&(e=qupSetState(3)))return false;
    }
    if(nr){
        unsigned run=nt?0x80000000u:0;
        seW(QUP_MX_DATA_WR_COUNT,4|run);seW(QUP_CONFIG,QP_CONFIG);
        if(rxBlk){seW(QUP_MX_READ_COUNT,0);seW(QUP_MX_INPUT_COUNT,rxLen|run);}
        else{seW(QUP_MX_INPUT_COUNT,0);seW(QUP_MX_READ_COUNT,rxLen|run);}
        if(!nt){
            if((e=qupSetState(1)))return false;
            seW(I2C_M_CLK,clockCtl);
            if((e=qupSetState(3)))return false;}
        uint8_t h[4]={TAG_START,ra,TAG_READ_STOP,uint8_t(nr)};
        qupPush(h,4);
        if((e=qupSetState(1)))return false;
        unsigned got=0,skip=2,stream=rxLen,used=0;e=-8;
        for(unsigned ms=0;ms<100;++ms){
            if(qupErrors())return false;
            uint32_t op=seR(QUP_OPERATIONAL);
            if(op&QP_OP_OUT_SVC)seW(QUP_OPERATIONAL,QP_OP_OUT_SVC);
            bool have=rxBlk?((op&QP_OP_IN_BLK_REQ)!=0):((op&QP_OP_IN_SVC)!=0);
            if(op&QP_OP_IN_SVC)seW(QUP_OPERATIONAL,QP_OP_IN_SVC);
            if(have){
                unsigned grant=stream-used;
                if(rxBlk){if(grant>inBlock)grant=inBlock;}
                else if(grant>inFifo)grant=inFifo;
                for(unsigned i=0;i<(grant+3)/4;++i){uint32_t w=seR(QUP_IN_FIFO);
                    for(unsigned k=0;k<4&&i*4+k<grant;++k){if(skip)--skip;else if(got<nr)rx[got++]=(w>>(8*k))&255;}}
                used+=grant;
                if(got==nr){e=0;break;}}
            busyUs(1000);}
        if(e)return false;
    }
    for(unsigned i=0;i<2000&&(seR(I2C_M_STATUS)&QP_STATUS_BUSY);++i)busyUs(10);
    if(seR(I2C_M_STATUS)&QP_STATUS_BUSY){dump("QUP bus idle timeout");return false;}
    qupSetState(0);
    return true;
}

int NativeTouchSyna::bringUp(){
    // Modes 3 and 4 isolate clock enables; mode 5 also reads QUP HW_VERSION.
    int runBringUp = 6;
    PE_parse_boot_argn("cheeseburger-touch-bringup", &runBringUp, sizeof runBringUp);
    if (runBringUp >= 3 && runBringUp <= 7) {
        constexpr unsigned voteOffset = 0x52004 / 4;
        constexpr unsigned statusOffset = 0x17004 / 4;
        constexpr uint32_t voteBit = 1u << 17;
        constexpr uint32_t clockOff = 1u << 31;
        const uint32_t before = gcc[voteOffset];
        const uint32_t statusBefore = gcc[statusOffset];
        IOLog("NATIVE_TOUCH_SYN: AHB vote begin vote=%08x status=%08x\n",
            before, statusBefore);
        if ((before & voteBit) == 0) {
            gcc[voteOffset] = before | voteBit;
            __asm__ volatile("dsb sy" ::: "memory");
        }
        uint64_t start, now, rate;
        __asm__ volatile("mrs %0, cntpct_el0" : "=r"(start));
        __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(rate));
        uint32_t status;
        do {
            status = gcc[statusOffset];
            __asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(now));
        } while ((status & clockOff) && now - start < rate / 50);
        IOLog("NATIVE_TOUCH_SYN: AHB vote done vote=%08x status=%08x halted=%u\n",
            gcc[voteOffset], status, (status & clockOff) != 0 ? 1u : 0u);
        if (runBringUp >= 4 && (status & clockOff) == 0) {
            constexpr unsigned i2cOffset = 0x21008 / 4;
            constexpr uint32_t enable = 1u;
            const uint32_t i2cBefore = gcc[i2cOffset];
            IOLog("NATIVE_TOUCH_SYN: I2C branch begin cbcr=%08x\n", i2cBefore);
            if ((i2cBefore & enable) == 0) {
                gcc[i2cOffset] = i2cBefore | enable;
                __asm__ volatile("dsb sy" ::: "memory");
            }
            __asm__ volatile("mrs %0, cntpct_el0" : "=r"(start));
            do {
                status = gcc[i2cOffset];
                __asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(now));
            } while ((status & clockOff) && now - start < rate / 50);
            IOLog("NATIVE_TOUCH_SYN: I2C branch done cbcr=%08x halted=%u\n",
                status, (status & clockOff) != 0 ? 1u : 0u);
            if (runBringUp >= 5) {
                const uint32_t ahbStatus = gcc[statusOffset];
                const uint32_t i2cStatus = gcc[i2cOffset];
                if ((i2cStatus & enable) == 0 || ((ahbStatus | i2cStatus) & clockOff) != 0) {
                    IOLog("NATIVE_TOUCH_SYN: clocked QUP version skipped i2c=%08x ahb=%08x\n",
                        i2cStatus, ahbStatus);
                    return -2;
                }
                IOLog("NATIVE_TOUCH_SYN: clocked QUP version begin\n");
                const uint32_t version = seR(QUP_HW_VERSION);
                IOLog("NATIVE_TOUCH_SYN: clocked QUP version done hw=%08x\n", version);
                if (runBringUp == 6 && version == 0x20070000u) {
                    const uint32_t config = gcc[0x21024 / 4];
                    if ((config & 0x700u) != 0 || (config & 0x1fu) > 1) {
                        IOLog("NATIVE_TOUCH_SYN: S3320 probe skipped clock cfg=%08x\n", config);
                        return -2;
                    }
                    constexpr uint32_t outputEnable = 1u << 9;
                    const uint32_t resetConfig = (pin[2][0] & ~(0x3fu | (7u << 6) | outputEnable)) |
                        (3u << 6) | 3u;
                    const auto tracePads = [this](const char *phase) {
                        const uint32_t resetIo = pin[2][kTlmmGpioIoWord];
                        const uint32_t sda = pin[0][kTlmmGpioIoWord];
                        const uint32_t scl = pin[1][kTlmmGpioIoWord];
                        const uint32_t status = seR(I2C_M_STATUS);
                        IOLog("NATIVE_TOUCH_SYN: H821 reset %s cfg89=%08x latch=%u in89=%u cfg87=%08x cfg88=%08x in87=%u in88=%u qup=%08x\n",
                            phase, pin[2][0], (resetIo >> 1) & 1u, resetIo & 1u,
                            pin[0][0], pin[1][0], sda & 1u, scl & 1u, status);
                    };
                    tracePads("before");
                    pin[2][kTlmmGpioIoWord] = 0;
                    pin[2][0] = resetConfig | outputEnable;
                    busyUs(2000);
                    tracePads("low");
                    pin[2][kTlmmGpioIoWord] = 2;
                    busyUs(50000);
                    tracePads("high");
                    return -3;
                }
            }
        }
        if (runBringUp != 7) return -1;
    }
    if (runBringUp != 1 && runBringUp != 2 && runBringUp != 7) {
        IOLog("NATIVE_TOUCH_SYN: bringUp skipped by boot configuration\n");
        return -1;
    }
    // MSM8998 GCC: QUP5 I2C CBCR at 0x21008; BLSP1 AHB status at 0x17004.
    constexpr uint32_t clockOff = 1u << 31;
    const uint32_t branch = gcc[0x21008 / 4];
    const uint32_t ahb = gcc[0x17004 / 4];
    IOLog("NATIVE_TOUCH_SYN: QUP clock gate i2c=%08x ahb=%08x\n", branch, ahb);
    if ((branch & 1u) == 0 || ((branch | ahb) & clockOff) != 0) {
        IOLog("NATIVE_TOUCH_SYN: QUP read skipped by clock gate\n");
        return -2;
    }
    IOLog("NATIVE_TOUCH_SYN: QUP HW_VERSION read begin\n");
    const uint32_t hw = seR(QUP_HW_VERSION);
    IOLog("NATIVE_TOUCH_SYN: QUP HW_VERSION read done hw=%08x\n", hw);
    if (runBringUp == 2 || hw == 0 || hw == 0xffffffffu) {
        return -2;
    }
    // pins 87/88 -> mux 3 (blsp_i2c5)
    for(unsigned p=0;p<2;++p)pin[p][0]=(pin[p][0]&~(0x3cu|0x200u))|(3u<<2);
    // RESET 89: drive low, release with pull, wait for the line (proven sequence)
    unsigned cfg89=(pin[2][0]&~(0x3fu|(7u<<6)|0x200u))|(3u<<6)|3u;
    pin[2][kTlmmGpioIoWord]=0;busyUs(2000);
    pin[2][0]=cfg89|0x200u;
    pin[2][kTlmmGpioIoWord]=2;busyUs(50000);
    uint32_t lvl=pin[2][kTlmmGpioIoWord]&1u;
    IOLog("NATIVE_TOUCH_SYN: stage=3 reset89 lvl=%u\n",lvl);
    if(!lvl){pin[2][0]=cfg89;dump("reset line stuck");return -3;}
    pin[2][0]=cfg89;
    // H797 pad electrics (DinnerABC's discriminators): idle levels should be HIGH
    // on external pull-ups; a driven-high readback of 0 means something on the
    // bus holds it (unpowered sensor clamping the line).
    IOLog("NATIVE_TOUCH_SYN: stage=3 pads idle 87=%u 88=%u\n",pin[0][kTlmmGpioIoWord]&1u,pin[1][kTlmmGpioIoWord]&1u);
    {
        unsigned d0=pin[0][0],d1=pin[1][0];
        pin[0][0]=(d0&~(0x3fu|(7u<<6)))|(3u<<6)|0x200u;
        pin[1][0]=(d1&~(0x3fu|(7u<<6)))|(3u<<6)|0x200u;
        pin[0][kTlmmGpioIoWord]=2;pin[1][kTlmmGpioIoWord]=2;busyUs(1000);
        IOLog("NATIVE_TOUCH_SYN: stage=3 pads drive 87=%u 88=%u\n",pin[0][kTlmmGpioIoWord]&1u,pin[1][kTlmmGpioIoWord]&1u);
        pin[0][kTlmmGpioIoWord]=0;pin[1][kTlmmGpioIoWord]=0;pin[0][0]=d0;pin[1][0]=d1;
    }
    IOLog("NATIVE_TOUCH_SYN: stage=2 post cfg=%08x status=%08x\n",gcc[0x21024/4],gcc[0x21028/4]);
    // ATTN 125: GPIO input with the recipe's bias bits
    pin[3][0]=(pin[3][0]&~(0x3fu|0x200u))|3u;
    if(qupInit()){dump("qupInit");return -4;}
    uint8_t pdt[4]={},f01[4]={},f12[6]={};
    if(!pageSelect(0)){dump("pageSelect(0) NACK");return -5;}
    if(!readReg(0x0d,pdt,4))IOLog("NATIVE_TOUCH_SYN: stage=4 pdt read failed\n");
    else IOLog("NATIVE_TOUCH_SYN: ACK pdt0=%02x%02x%02x%02x\n",pdt[0],pdt[1],pdt[2],pdt[3]);
    if(readReg(0xE3,f01,4))IOLog("NATIVE_TOUCH_SYN: F01 q/c/ctl/data=%02x/%02x/%02x/%02x\n",f01[0],f01[1],f01[2],f01[3]);
    if(readReg(0xDD,f12,6)){IOLog("NATIVE_H902_TOUCH_F12: query=%02x cmd=%02x control=%02x data=%02x irqs=%u fn=%02x\n",f12[0],f12[1],f12[2],f12[3],f12[4]&7,f12[5]);
        f12Query=f12[0];f12Control=f12[2];f12Data=f12[3];}
    NativeRmiDesc qdesc={},cdesc={},ddesc={};
    const int qok=f12Query&&readDescriptor(f12Query+1,qdesc);
    const int cok=f12Query&&readDescriptor(f12Query+4,cdesc);
    const int dok=f12Query&&readDescriptor(f12Query+7,ddesc);
    const NativeRmiItem *control8=descriptorItem(cdesc,8),*data1=descriptorItem(ddesc,1);
    uint32_t maxX=native_touch_max_x,maxY=native_touch_max_y,transform=0;
    uint8_t range[4]={};uint16_t rangeAddress=0;unsigned rangeSize=0;int rangeRc=0;const char *rangeSource="fallback";
    if(f12Control&&control8&&control8->size>=4){
        rangeSize=control8->size>sizeof(range)?sizeof(range):control8->size;
        rangeAddress=uint16_t(f12Control+control8->offset);
        rangeRc=readPageReg(rangeAddress,range,rangeSize)?0:-1;
        const uint32_t x=unsigned(range[0])|(unsigned(range[1])<<8);
        const uint32_t y=unsigned(range[2])|(unsigned(range[3])<<8);
        if(!rangeRc&&x&&y&&x<=4095&&y<=4095){maxX=x;maxY=y;rangeSource="f12";}
    }
    if(f12Data&&data1){f12Data+=data1->offset;touchObjects=data1->subcount?data1->subcount:10;touchPacket=data1->size?data1->size:80;}
    if(PE_parse_boot_argn("cheeseburger-touch-transform",&transform,sizeof(transform)))transform&=7;
    __atomic_store_n(&native_touch_max_x,maxX,__ATOMIC_RELEASE);
    __atomic_store_n(&native_touch_max_y,maxY,__ATOMIC_RELEASE);
    __atomic_store_n(&native_touch_transform,transform,__ATOMIC_RELEASE);
    IOLog("NATIVE_H902_TOUCH_RANGE: source=%s max=%u,%u transform=%u desc=%d/%d/%d c8=%d/%u/%u data1=%d/%u/%u addr=%02x rc=%d raw=%02x,%02x,%02x,%02x objects=%u packet=%u\n",
        rangeSource,maxX,maxY,transform,qok,cok,dok,control8?1:0,control8?control8->offset:0,rangeSize,
        data1?1:0,data1?data1->offset:0,data1?data1->size:0,rangeAddress,rangeRc,
        range[0],range[1],range[2],range[3],touchObjects,touchPacket);
    IOLog("NATIVE_H904_TOUCH_ID: transform=%u validity=0x3 id=slot+1\n",transform);
    IOLog("NATIVE_H906_TOUCH_MAP: raw=%u,%u physical=%u,%u transform=%u validity=0x3 id=slot+1\n",
        native_touch_raw_max_x,native_touch_raw_max_y,maxX,maxY,transform);
    return 0;
}

// H799: the H798 transcript killed the ordering hypothesis - the UPDATE bit now
// clears cleanly but CFG/STATUS stay 0 and the sensor still NACKs with healthy
// pads. Either the RCG is secure-managed or the sensor hangs off a DIFFERENT SE
// (the 8998 SE numbering differs from the 8996; 0xc179000 was inferred). Purely
// passive scan: map each BLSP1/BLSP2 SE candidate, read HW_VER; on v2-looking
// hardware run ONE page-select probe and report ACK/NACK. No clock writes.
void NativeTouchSyna::scanOtherSEs(){
    static const uint64_t ses[]={0xc175000ULL,0xc176000ULL,0xc177000ULL,0xc178000ULL,0xc17a000ULL,0xc17b000ULL,
        0xc1b5000ULL,0xc1b6000ULL,0xc1b7000ULL,0xc1b8000ULL,0xc1ba000ULL,0xc1bb000ULL};
    for(unsigned k=0;k<12;++k){
        if(ses[k]==0xc179000ULL)continue;
        IODeviceMemory *m=IODeviceMemory::withRange(ses[k],0x1000);
        if(!m)continue;
        IOMemoryMap *mm=m->map(kIOMapAnywhere|kIOMapInhibitCache);m->release();
        if(!mm)continue;
        volatile uint32_t *v=reinterpret_cast<volatile uint32_t *>(mm->getAddress());
        uint32_t hw=v[0x30/4];
        if(hw==0u||hw==0xffffffffu){mm->release();continue;}
        v[0xc/4]=1;for(unsigned i=0;i<50&&v[0xc/4];++i)busyUs(20);
        v[0x0/4]=0x207u;v[0x408/4]=1;v[0x8/4]=0xc000u;
        v[0x100/4]=0;v[0x150/4]=0;v[0x200/4]=0;v[0x208/4]=0;
        v[0x4/4]=1;
        bool ready1=false;for(unsigned i=0;i<50;i++){if((v[0x4/4]&4u)&&((v[0x4/4]&3u)==1)){ready1=true;break;}busyUs(100);}
        if(!ready1){IOLog("NATIVE_TOUCH_SYN: scan %llx hw=%08x state=%08x no-run\n",ses[k],hw,v[0x4/4]);v[0x4/4]=0;mm->release();continue;}
        v[0x400/4]=0x35Du;v[0x4/4]=3;
        bool ready3=false;for(unsigned i=0;i<50;i++){if((v[0x4/4]&4u)&&((v[0x4/4]&3u)==3)){ready3=true;break;}busyUs(100);}
        if(!ready3){IOLog("NATIVE_TOUCH_SYN: scan %llx hw=%08x no-run3\n",ses[k],hw);v[0x4/4]=0;mm->release();continue;}
        uint32_t w0=(0x02u<<16)|(0x82u<<8)|0x81u;      // START, WRITE tag, slave 0x20, len 2
        uint32_t w1=(0xffu<<24)|(0x00u<<16)|(0x82u<<8)|0x83u; // reg 0xFF with WRITE_STOP
        v[0x150/4]=6;v[0x0/4]=0x207u|0x80u;            // WR_COUNT=6, NO_INPUT
        v[0x110/4]=w0;v[0x110/4]=w1;
        v[0x4/4]=1;
        bool run=false;for(unsigned i=0;i<100;i++){uint32_t st=v[0x4/4];if((st&4u)&&((st&3u)==1)){run=true;break;}busyUs(100);}
        uint32_t op=0,st=0,er=0;
        if(run){for(unsigned i=0;i<200;i++){op=v[0x18/4];if(op&0x400u){v[0x18/4]=0x400u;break;}if(v[0x1c/4]&0x7cu)break;busyUs(100);}
            st=v[0x404/4];er=v[0x1c/4];}
        IOLog("NATIVE_TOUCH_SYN: scan %llx hw=%08x run=%u op=%08x sts=%08x err=%08x %s\n",
            ses[k],hw,(unsigned)run,op,st,er,(!run||st||er)?"NACK/ERR":"ACK");
        v[0x4/4]=0;
        mm->release();
    }
}

void NativeTouchSyna::poll(){
    static uint32_t lastHidAttempt=0;
    static uint32_t swipeState=0,swipeTicks=0,swipeFrame=0;
    static int swipeEnabled=-1;
    if(!gHidStarted && hbTicks>=260 && hbTicks!=lastHidAttempt) {
        lastHidAttempt=hbTicks;
        int hidStart=native_touch_hid_start();
        if(hidStart==0)IOLog("NATIVE_TOUCH_SYN: HID start rc=0 hb=%u\n",hbTicks);
    }
    // H791 bounded heartbeat: proves the timer (and thus bringUp rc==0) on the
    // live channels; ~9 lines total, then silence.
    hbTicks=hbTicks+1;
    if(hbTicks==1||hbTicks==13||hbTicks==25||hbTicks==38||hbTicks==50||hbTicks==75||hbTicks==100||hbTicks==150||hbTicks==200)
        IOLog("NATIVE_TOUCH_SYN: alive hb=%u fail=%u\n",hbTicks,failStreak);
    if(swipeEnabled<0) {
        unsigned enabled=0;
        swipeEnabled=(PE_parse_boot_argn("offline-hid-home",&enabled,sizeof(enabled))&&enabled==1)?1:0;
    }
    if(swipeEnabled && swipeState==0 &&
       __atomic_load_n(&native_legacy_transfer_calls,__ATOMIC_ACQUIRE)>=2 && lastCount==0) {
        swipeState=1;swipeTicks=0;
    }
    if(swipeState==1) {
        if(lastCount) swipeTicks=0;
        else if(++swipeTicks>=1250) {
            swipeState=2;swipeFrame=0;
            IOLog("NATIVE_H922_SWIPE: armed=1 delay_ticks=%u start=540,1910 end=540,800 frames=31\n",swipeTicks);
        }
    }
    if(swipeState==2) {
        if(swipeFrame<31) {
            native_touch_count=1;
            native_touch_ids[0]=7;
            native_touch_xs[0]=540;
            native_touch_ys[0]=int(1910U-((1110U*swipeFrame)/30U));
            native_touch_seq=(native_touch_seq&~1U)+2U;
            touchFrames=touchFrames+1;
            lastCount=1;
            touchSinkNotify();
            ++swipeFrame;
            return;
        }
        native_touch_count=0;
        native_touch_seq=(native_touch_seq&~1U)+2U;
        touchFrames=touchFrames+1;
        lastCount=0;
        touchSinkNotify();
        IOLog("NATIVE_H922_SWIPE: done=1 frames=31 transferred=%u home_delay_ticks=188\n",
              __atomic_load_n(&native_legacy_transfer_calls,__ATOMIC_ACQUIRE));
        swipeState=3;swipeTicks=0;
        return;
    }
    if(swipeState==3 && ++swipeTicks>=188) {
        __atomic_store_n(&native_hid_key_home_command,1,__ATOMIC_RELEASE);
        IOLog("NATIVE_H923_KEY_HOME: requested=CmdShiftH\n");
        swipeState=4;swipeTicks=0;
    }
    if(swipeState==4 && ++swipeTicks>=188) {
        __atomic_store_n(&native_hid_input_command,2,__ATOMIC_RELEASE);
        IOLog("NATIVE_H923_KEY_HOME: fallback=consumer-home\n");
        swipeState=5;swipeTicks=0;
    }
    if(!pageSelect(0)){if(failStreak>200)return;++failStreak;return;}
    failStreak=0;
    uint8_t att[2]={0,0};
    if(!readReg(f12Attn,att,2))return;
    unsigned n=0;for(unsigned i=0;i<16;++i)if((i<8?(att[0]>>i):(att[1]>>(i-8)))&1u)++n;
    if(!n){
        if(lastCount){native_touch_count=0;native_touch_seq=native_touch_seq+1;touchFrames=touchFrames+1;
            touchSinkNotify();}
        lastCount=0;
        if(touchFrames&&touchFrames%64==0)IOLog("NATIVE_TOUCH_SYN: released seq=%u\n",native_touch_seq);
        return;}
    if(n>touchObjects||touchPacket<8*touchObjects||touchPacket>80)return;
    uint8_t buf[80]={};
    if(touchPacket>sizeof(buf)||!readReg(f12Data,buf,touchPacket))return;
    unsigned cnt=0;
    for(unsigned i=0;i<n;++i){const uint8_t *r=buf+i*8;unsigned status=r[0];
        // H910: match DinnerABC's hardware-verified decoder. Data1 begins at
        // byte zero; the previous +1 read shifted status and both coordinates.
        // A present F12 object reports status 1. Do not derive contact identity
        // from high status bits.
        if(status!=1u)continue;
        unsigned x=(unsigned(r[2]&0xf)<<8)|r[1];unsigned y=(unsigned(r[4]&0xf)<<8)|r[3];
        if(cnt<12){native_touch_xs[cnt]=int(x);native_touch_ys[cnt]=int(y);native_touch_ids[cnt]=int(i+1);}
        ++cnt;}
    native_touch_count=cnt;native_touch_seq=native_touch_seq+1;attFrames=attFrames+1;
    if(attFrames<=8||attFrames%128==0)
        IOLog("NATIVE_TOUCH_SYN: attn seq=%u n=%u x0=%d y0=%d status0=%02x id0=%d\n",
            native_touch_seq,cnt,native_touch_xs[0],native_touch_ys[0],buf[1],native_touch_ids[0]);
    lastCount=cnt;touchSinkNotify();
}

void NativeTouchSyna::tick(OSObject *,IOTimerEventSource *){
    NativeTouchSyna *d=gTouch;
    if(d){d->poll();if(d->timer)d->timer->setTimeoutMS(8);}
}

bool NativeTouchSyna::start(IOService *provider){
    if(!IOService::start(provider))return false;
    // H788: kext-boot auto-matching NEVER touches hardware. The late bsd_init
    // hook calls arm() once UFS/USB/clocks are settled.
    setProperty("touchStartIdle",1u);
    return true;
}

bool NativeTouchSyna::arm(){
    if(armed)return true;
    h918_buttons_start();
    {IODeviceMemory *mem=IODeviceMemory::withRange(0xc179000ULL,0x1000);
        if(mem){seMap=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!seMap){IOLog("NATIVE_TOUCH_SYN: SE map failed\n");return false;}
        se=reinterpret_cast<volatile uint32_t *>(seMap->getAddress());}
    {IODeviceMemory *mem=IODeviceMemory::withRange(0x00100000ULL,0x53000);   // reach 0x52004
        if(mem){gccMap=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!gccMap){IOLog("NATIVE_TOUCH_SYN: GCC map failed\n");return false;}
        gcc=reinterpret_cast<volatile uint32_t *>(gccMap->getAddress());}
    const unsigned gp[]={87,88,89,125};
    for(unsigned i=0;i<4;++i){
        IODeviceMemory *mem=IODeviceMemory::withRange(0x03400000ULL+0x900000ULL+uint64_t(gp[i])*0x1000ULL,0x1000);
        if(mem){pinMap[i]=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);mem->release();}
        if(!pinMap[i]){IOLog("NATIVE_TOUCH_SYN: pin %u map failed\n",gp[i]);return false;}
        pin[i]=reinterpret_cast<volatile uint32_t *>(pinMap[i]->getAddress());}
    IOLog("NATIVE_TOUCH_SYN: windows mapped se=%p\n",(void *)se);
    // H791b: arm() may run BEFORE start(), when the object has no workloop yet -
    // getWorkLoop() would be null and the deferred bringUp timer would never fire
    // (observed: H791 reached kernel 231 s with no bringUp transcript at all).
    // Create and install our own workloop here; start() keeps it (IOService::start
    // only creates one when none exists) and both timers then have a real loop.
    if(!getWorkLoop()&&!ownWl){ownWl=IOWorkLoop::workLoop();}
    // H792: defer bringUp to t=78 s (CDC is up ~66-72 s; the flaky pump-fault window\n    // 89-99 s has not started yet; the 8 MB ring window evicts early rows on long\n    // boots, so the live stream at 78 s is the reliable transcript channel). The bsd_init hook runs at ~12 s, before the
    // CDC console (~26 s) and before the h103 ring writer (~27 s) exist, so every
    // stage line was screen-only evidence. At 60 s both channels are up and the
    // full bringUp transcript lands in the live stream and the ring.
    IOWorkLoop *wl=getWorkLoop();if(!wl)wl=ownWl;
    armTimer=IOTimerEventSource::timerEventSource(this,&NativeTouchSyna::armFired);
    if(!(wl&&armTimer&&wl->addEventSource(armTimer)==kIOReturnSuccess)){
        IOLog("NATIVE_TOUCH_SYN: arm timer attach failed; bringUp inline\n");
        int rc=bringUp();setProperty("touchAlive",rc==0?1u:0u);
        IOLog("NATIVE_TOUCH_SYN: bringUp rc=%d\n",rc);
        armed=true;return rc==0;}
    armTimer->setTimeoutMS(78000);
    armed=true;
    IOLog("NATIVE_TOUCH_SYN: armed, bringUp deferred to t=78s\n");
    return true;
}

void NativeTouchSyna::armFired(OSObject *,IOTimerEventSource *t){
    NativeTouchSyna *d=gTouch;
    if(!d)return;
    if(t==d->armTimer){d->armTimer=nullptr;}
    int rc=d->bringUp();
    d->setProperty("touchAlive",rc==0?1u:0u);
    IOLog("NATIVE_TOUCH_SYN: bringUp rc=%d\n",rc);
    // During this comparison, leave other QUP controllers untouched.
    if(rc==0){IOWorkLoop *wl=d->getWorkLoop();if(!wl)wl=d->ownWl;
        d->timer=IOTimerEventSource::timerEventSource(d,&NativeTouchSyna::tick);
        if(wl&&d->timer&&wl->addEventSource(d->timer)==kIOReturnSuccess){
            d->timer->setTimeoutMS(200);
            IOLog("NATIVE_H910_TOUCH_LAYOUT: poll_ms=8 target_hz=125 transform=0 data_offset=0 packet=%u status=1\n",d->touchPacket);
        }
        else IOLog("NATIVE_TOUCH_SYN: timer attach failed\n");}
}

void NativeTouchSyna::stop(IOService *provider){
    if(timer){IOWorkLoop *wl=getWorkLoop();if(!wl)wl=ownWl;if(wl)wl->removeEventSource(timer);OSSafeReleaseNULL(timer);}
    if(armTimer){IOWorkLoop *wl=getWorkLoop();if(!wl)wl=ownWl;if(wl)wl->removeEventSource(armTimer);OSSafeReleaseNULL(armTimer);}
    if(ownWl){ownWl->release();ownWl=nullptr;}
    IOService::stop(provider);
}

extern "C" void native_hid_static_init(void) __asm__("__GLOBAL__sub_I_NativeHidInput.cpp") __attribute__((weak));
void native_hid_static_init(void){}
extern "C" void native_touch_syna_static_init(void) __asm__("__GLOBAL__sub_I_NativeTouchSyna.cpp");
IOService *native_hid_touch_allocate(void){return nullptr;}
extern "C" int OSKextLoadKextWithIdentifier(const char *);
static int native_touch_hid_start(void) {
    if(gHidStarted)return 0;
    if(gHidMetaStatus!=0 || gHidClassSize!=0xd0) {
        IOLog("NATIVE_TOUCH_SYN: HID metaclass gate meta=%d size=%u\n",gHidMetaStatus,gHidClassSize);
        return -7;
    }
    if(gHidLoad!=0)gHidLoad=OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    if(gHidLoad==0 && gHidEventLoad!=0)gHidEventLoad=OSKext::loadKextWithIdentifier("com.apple.iokit.IOHIDEventDriver",
        true,false,kOSKextExcludeNone,kOSKextExcludeNone,nullptr);
    OSDictionary *hidMatch=IOService::serviceMatching("IOHIDResource");
    IOService *provider=hidMatch?IOService::waitForMatchingService(hidMatch,0):nullptr;
    if(!provider){OSSafeReleaseNULL(hidMatch);return -2;}
    IOService *hid=native_hid_touch_allocate();
    if(!hid){OSSafeReleaseNULL(provider);OSSafeReleaseNULL(hidMatch);return -3;}
    if(!hid->init()){hid->release();OSSafeReleaseNULL(provider);OSSafeReleaseNULL(hidMatch);return -4;}
    if(!hid->attach(provider)){hid->release();OSSafeReleaseNULL(provider);OSSafeReleaseNULL(hidMatch);
        IOLog("NATIVE_TOUCH_SYN: deferred hid attach failed\n");return -5;}
    if(!hid->start(provider)){hid->detach(provider);hid->release();OSSafeReleaseNULL(provider);OSSafeReleaseNULL(hidMatch);
        IOLog("NATIVE_TOUCH_SYN: deferred hid start failed\n");return -6;}
    gHidStarted=true;
    OSSafeReleaseNULL(provider);OSSafeReleaseNULL(hidMatch);
    IOLog("NATIVE_TOUCH_SYN: deferred HID attached to IOHIDResource\n");
    return 0;
}
extern "C" void native_touch_syna_probe(void){
    unsigned v=0;
    if(!PE_parse_boot_argn("cheeseburger-touch",&v,sizeof v)||v!=1){return;}
    if(gTouch)return;
    gHidLoad=OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    gHidEventLoad=gHidLoad ? gHidLoad : OSKext::loadKextWithIdentifier("com.apple.iokit.IOHIDEventDriver",
        true,false,kOSKextExcludeNone,kOSKextExcludeNone,nullptr);
    IOLog("NATIVE_TOUCH_SYN: iohid load=%d event-driver=%d\n",gHidLoad,gHidEventLoad);
    void *handle=OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if(!handle){IOLog("NATIVE_TOUCH_SYN: preModLoad failed\n");return;}
    native_touch_syna_static_init();
    native_hid_static_init();
    gHidMetaStatus=OSMetaClass::postModLoad(handle);
    const OSSymbol *hidName=OSSymbol::withCString("IOHIDDevice");
    const OSMetaClass *hidMeta=hidName?OSMetaClass::getMetaClassWithName(hidName):nullptr;
    gHidClassSize=hidMeta?hidMeta->getClassSize():0;
    OSSafeReleaseNULL(hidName);
    IOLog("NATIVE_TOUCH_SYN: hid meta=%d class-size=%u\n",gHidMetaStatus,gHidClassSize);

    IOService *touchResource=IOService::getResourceService();
    if(!touchResource){IOLog("NATIVE_TOUCH_SYN: no resource service\n");return;}
    NativeTouchSyna *d=new NativeTouchSyna;
    if(d&&d->init()){
        if(d->attach(touchResource)){gTouch=d;
            if(!d->start(touchResource)){IOLog("NATIVE_TOUCH_SYN: start failed\n");}
            else if(!d->arm()){IOLog("NATIVE_TOUCH_SYN: arm failed\n");}}
        else {IOLog("NATIVE_TOUCH_SYN: attach failed\n");d->release();}
    } else if(d) IOLog("NATIVE_TOUCH_SYN: alloc failed\n");
    OSSafeReleaseNULL(touchResource);
}
