#!/usr/bin/env python3
"""The software scaler scales w30r, SpringBoard's app-snapshot format (kebab 0032, on top of 0031).

With 0031 SpringBoard opens KebabSoftwareScaler, but every snapshot transfer still fails, so the app
switcher keeps showing grey cards. Run 45 logged the formats: SpringBoard scales its 1125x2436 app
snapshots to 787x1705 (the switcher card) and 282x609, source and destination both 0x77333072, 'w30r'
(CoreVideo's 30RGBLEPackedWideGamut, Metal's BGR10_XR: one little-endian 32-bit word per pixel,
B in bits 0-9, G in 10-19, R in 20-29, two padding bits, the same extended-range code as w40a: 384
is 0.0, 894 is 1.0). ksc_extent() admits only BGRA and w40a, so every transfer was refused with
KSC_UNSUPPORTED (validation=2).

Now w30r (bytes per element 4, one plane) is a third format. It uses the w40a path: each 10-bit code
goes through the existing extended-sRGB table to linear light, is filtered, and is encoded to the
nearest code again, so an unscaled pixel keeps its code. w30r has no alpha: it reads as opaque, and
the padding bits are written as 11. A w30r pixel is one word, so the filter now hands a whole pixel
to kpf_write_pixel() (one store for w30r, per channel as before for the other formats). The first
two transfers also log the w30r code ranges and padding values of source and destination, so the
layout can be checked on the phone.

usage: patch-kebab-scaler-w30r.py XNU_TREE
"""
import sys
from pathlib import Path

ARM = 'iokit/Kernel/arm'

PIXEL = [
    ("""/* CPU storage conversion for CV w40a / Metal BGRA10_XR_sRGB.
""", """/* CPU storage conversion for CV w40a / Metal BGRA10_XR_sRGB and, kebab 0032,
 * CV w30r / Metal BGR10_XR_sRGB: one LE 32-bit word, B bits 0-9, G 10-19,
 * R 20-29, two padding bits; no alpha (read as opaque, padding written as 11).
"""),
    ("""#define KPF_W40A 0x77343061u
""", """#define KPF_W40A 0x77343061u
#define KPF_W30R 0x77333072u
"""),
    ("""    if(format == KPF_BGRA) return kpf_div_round((int64_t)p[ch]*65536,255);
""", """    if(format == KPF_BGRA) return kpf_div_round((int64_t)p[ch]*65536,255);
    if(format == KPF_W30R) {
        if(ch==3)return 65536;
        uint32_t word=(uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;
        return kpf_xr_linear[(word>>(10*ch))&1023];
    }
"""),
    ("""static inline void kpf_write(uint8_t *p,uint32_t format,unsigned ch,int32_t linear)
{""", """/* Nearest extended-range code (0..1023) for a linear RGB component. */
static inline int32_t kpf_xr_code(int32_t linear)
{
    unsigned lo=0,hi=1023;
    while(lo<hi){unsigned mid=(lo+hi)/2;if(kpf_xr_linear[mid]<linear)lo=mid+1;else hi=mid;}
    int32_t code=(int32_t)lo;
    if(lo && (int64_t)linear-kpf_xr_linear[lo-1] < (int64_t)kpf_xr_linear[lo]-linear)code--;
    return code;
}
static inline void kpf_write(uint8_t *p,uint32_t format,unsigned ch,int32_t linear)
{"""),
    ("""    else {
        unsigned lo=0,hi=1023;
        while(lo<hi){unsigned mid=(lo+hi)/2;if(kpf_xr_linear[mid]<linear)lo=mid+1;else hi=mid;}
        code=(int32_t)lo;
        if(lo && (int64_t)linear-kpf_xr_linear[lo-1] < (int64_t)kpf_xr_linear[lo]-linear)code--;
    }
    if(code<0)code=0;if(code>1023)code=1023;
    uint16_t word=(uint16_t)(code<<6);p[ch*2]=(uint8_t)word;p[ch*2+1]=(uint8_t)(word>>8);
}
""", """    else code=kpf_xr_code(linear);
    if(code<0)code=0;if(code>1023)code=1023;
    uint16_t word=(uint16_t)(code<<6);p[ch*2]=(uint8_t)word;p[ch*2+1]=(uint8_t)(word>>8);
}
/* A whole pixel from its four filtered linear components (B,G,R,A). A w30r
 * pixel is one word and is stored once; other formats per channel. */
static inline void kpf_write_pixel(uint8_t *p,uint32_t format,const int32_t linear[4])
{
    if(format==KPF_W30R) {
        uint32_t word=3u<<30;
        for(unsigned ch=0;ch<3;ch++)word|=(uint32_t)kpf_xr_code(linear[ch])<<(10*ch);
        p[0]=(uint8_t)word;p[1]=(uint8_t)(word>>8);p[2]=(uint8_t)(word>>16);p[3]=(uint8_t)(word>>24);
        return;
    }
    for(unsigned ch=0;ch<4;ch++)kpf_write(p,format,ch,linear[ch]);
}
"""),
]

CORE = [
    ("""    if (!((im->format==KSC_BGRA && im->bpe==4) || (im->format==KPF_W40A && im->bpe==8)) || im->element_width!=1 || im->element_height!=1 || im->planes)""",
     """    if (!((im->format==KSC_BGRA && im->bpe==4) || (im->format==KPF_W40A && im->bpe==8) ||
          (im->format==KPF_W30R && im->bpe==4)) || im->element_width!=1 || im->element_height!=1 || im->planes)"""),
    ("""    for(uint32_t y=0;y<s->height;y++) {
        const uint8_t *row=source+s->offset+(uint64_t)y*s->stride;""",
     """    if(s->format==KPF_W30R)return true; /* no alpha */
    for(uint32_t y=0;y<s->height;y++) {
        const uint8_t *row=source+s->offset+(uint64_t)y*s->stride;"""),
    ("""            for(unsigned ch=0;ch<4;ch++) {
                int64_t top=(int64_t)kpf_read(a,s->format,ch)*(65536-wx)+(int64_t)kpf_read(b,s->format,ch)*wx;
                int64_t bottom=(int64_t)kpf_read(c,s->format,ch)*(65536-wx)+(int64_t)kpf_read(e,s->format,ch)*wx;
                int64_t sum=top*(65536-wy)+bottom*wy;
                int32_t value=sum<0?-(int32_t)((-sum+INT64_C(0x80000000))>>32):(int32_t)((sum+INT64_C(0x80000000))>>32);
                kpf_write(row+(uint64_t)x*d->bpe,d->format,ch,value);
            }""",
     """            int32_t value[4];
            for(unsigned ch=0;ch<4;ch++) {
                int64_t top=(int64_t)kpf_read(a,s->format,ch)*(65536-wx)+(int64_t)kpf_read(b,s->format,ch)*wx;
                int64_t bottom=(int64_t)kpf_read(c,s->format,ch)*(65536-wx)+(int64_t)kpf_read(e,s->format,ch)*wx;
                int64_t sum=top*(65536-wy)+bottom*wy;
                value[ch]=sum<0?-(int32_t)((-sum+INT64_C(0x80000000))>>32):(int32_t)((sum+INT64_C(0x80000000))>>32);
            }
            kpf_write_pixel(row+(uint64_t)x*d->bpe,d->format,value);"""),
    ("""    if(s->format==KPF_W40A || d->format==KPF_W40A) {
        ksc_run_wide(p,s,d,source,destination);return;""",
     """    if(s->format==KPF_W40A || d->format==KPF_W40A || s->format==KPF_W30R || d->format==KPF_W30R) {
        ksc_run_wide(p,s,d,source,destination);return;"""),
]

SCALER = [
    ("""    setProperty("KebabBackend","CPU BGRA8/w40a linear components, SDR GOP; iOS16 IOSurfaceAccelerator ABI");""",
     """    setProperty("KebabBackend","CPU BGRA8/w40a/w30r linear components, SDR GOP; iOS16 IOSurfaceAccelerator ABI");"""),
    ("""    IOLog("KEBAB SCALER: CPU BGRA8/w40a copy/scale registered, no GPU/compressed/HDR display capability\\n");""",
     """    IOLog("KEBAB SCALER: CPU BGRA8/w40a/w30r copy/scale registered, no GPU/compressed/HDR display capability\\n");"""),
    ("""    if(im->format!=KPF_W40A)return;
    uint16_t minimum[4]""", """    if(im->format==KPF_W30R) { /* kebab 0032 */
        uint16_t low[3]={1023,1023,1023},high[3]={};uint64_t padding[4]={};
        for(uint32_t y=0;y<im->height;y++)for(uint32_t x=0;x<im->width;x++) {
            const uint8_t *pixel=base+im->offset+(uint64_t)y*im->stride+(uint64_t)x*4;
            uint32_t word=(uint32_t)pixel[0]|(uint32_t)pixel[1]<<8|(uint32_t)pixel[2]<<16|(uint32_t)pixel[3]<<24;
            for(unsigned ch=0;ch<3;ch++) {
                uint16_t code=(uint16_t)((word>>(10*ch))&1023);
                if(code<low[ch])low[ch]=code;if(code>high[ch])high[ch]=code;
            }
            padding[word>>30]++;
        }
        IOLog("KEBAB SCALER STORAGE: %s declared=w30r code-min=%u,%u,%u code-max=%u,%u,%u padding-00/01/10/11=%llu/%llu/%llu/%llu\\n",
            role,low[0],low[1],low[2],high[0],high[1],high[2],padding[0],padding[1],padding[2],padding[3]);
        return;
    }
    if(im->format!=KPF_W40A)return;
    uint16_t minimum[4]"""),
]


def apply(path, edits):
    text = path.read_text()
    if 'kebab 0032' in text:
        raise SystemExit(f'{path}: already patched')
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree = Path(sys.argv[1]) / ARM
    apply(tree / 'KebabPixelFormat.h', PIXEL)
    apply(tree / 'KebabScalerCore.h', CORE)
    apply(tree / 'KebabSoftwareScaler.cpp', SCALER)


if __name__ == '__main__':
    main()
