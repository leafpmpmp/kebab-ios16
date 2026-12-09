#!/usr/bin/env python3
"""GPUPOWER's gate accepts our boot's RPMh state (kebab 0050, on top of 0049).

GPUPOWER re-sends the CX and MX boot floor (level 5) through the APPS RSC's TCS1. Its gate
compares the RSC's 676 query words with a snapshot compiled from the fork's boots, where TCS1
had carried only the two touch-rail ENABLEs (used_mask exactly 5, TCS1 cmd0 = 0x42f04 <- 1).
Our boots also vote the Wi-Fi rails, SN12 and (sometimes) DDR through the same TCS1, so on run
72 (capture source 17, read-only) exactly two words differed: TCS1 cmd0's address and data, the
leftover of our own last vote (BCM 0x50088 <- 0x60004001), and used_mask was 0x4fff5.

The gate now also accepts, in TCS1 cmd0 only, a command that our own owner provably sent:
kebab_rpmh_cmd_allowed() (exactly a command our tables produce: message, address and data),
its kebab_rpmh_cmd_bit() set in used_mask, and not an ARC address. used_mask must contain the
binding's touch bits (5) instead of equalling them. Every other word, including the CX/MX floor
in TCS0 and all of TCS2..7, must still equal the binding exactly; the status rule for TCS1 cmd0
(0 or 0x10101) is unchanged, and no other code path changes.

usage: patch-kebab-gpu-power-gate.py XNU_TREE
"""
import sys
from pathlib import Path

EDITS = {
    'osfmk/kern/KebabGpuCxMxReassert.h': [
        ('''static inline int KebabGpuCxMxBaseline(const KebabRscQueryRecord *q,uint32_t used)
{
 unsigned t,s;const uint32_t *p;
 if(q->result || q->valid_words[0]!=676 || q->valid_words[1]!=676 || q->stable_words!=676 ||
 q->num_tcs!=8 || q->num_commands!=16 || q->irq_status || (q->irq_enable&2) || used!=5)return 0;
''', '''/* kebab 0050: own(msgid,address,data,used) is 1 only for a command the caller's own RPMh owner
 * provably sent (exactly a table command, its used_mask bit set). NULL keeps the fork's exact rule. */
typedef int (*KebabGpuCxMxOwnCommand)(uint32_t,uint32_t,uint32_t,uint32_t);
static inline int KebabGpuCxMxBaseline(const KebabRscQueryRecord *q,uint32_t used,KebabGpuCxMxOwnCommand own)
{
 unsigned t,s;const uint32_t *p;
 if(q->result || q->valid_words[0]!=676 || q->valid_words[1]!=676 || q->stable_words!=676 ||
 q->num_tcs!=8 || q->num_commands!=16 || q->irq_status || (q->irq_enable&2) || (own?(used&5u)!=5u:used!=5))return 0;
'''),
        ('''   if(t==1 && s==0) {
    if(p[4]!=0x10108 || address!=0x42f04 || p[6]!=1 || (status!=0 && status!=0x10101))return 0;
   } else if(status)return 0;
''', '''   if(t==1 && s==0) {
    /* kebab 0050: the fork's touch ENABLE, or the last command our own owner sent */
    if((status!=0 && status!=0x10101) ||
     ((p[4]!=0x10108 || address!=0x42f04 || p[6]!=1) && !(own && own(p[4],address,p[6],used))))return 0;
   } else if(status)return 0;
'''),
        ('''static inline int KebabGpuCxMxFresh(KebabGpuCxMxContext *c)
''', '''/* kebab 0050: the binding's 676 words, except TCS1 cmd0's message, address and data when they
 * are our own owner's last command (Baseline has already required that or the fork's value). */
static inline int KebabGpuCxMxDiffers(const KebabGpuCxMxBinding *b,const KebabRscQueryRecord *q,uint32_t used,KebabGpuCxMxOwnCommand own)
{
 unsigned i;const uint32_t *p=&q->sample[0][4+84];
 int ours=own && own(p[4],p[5],p[6],used);
 for(i=0;i<KebabRscQueryWords;i++) {
  if(ours && i>=4+84+4 && i<=4+84+6)continue;
  if(b->expected[i]!=q->sample[0][i])return 1;
 }
 return 0;
}
static inline int KebabGpuCxMxFresh(KebabGpuCxMxContext *c)
'''),
        ('''static inline int KebabGpuCxMxRun(const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,
 uint32_t owner_used,uint32_t used_mask,KebabGpuCxMxLedger *ledger,KebabGpuCxMxRecord *r)
''', '''static inline int KebabGpuCxMxRun(const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,
 uint32_t owner_used,uint32_t used_mask,KebabGpuCxMxLedger *ledger,KebabGpuCxMxRecord *r,KebabGpuCxMxOwnCommand own)
'''),
        (''' if(owner_used!=1 || used_mask!=binding->expected_used_mask || !KebabGpuCxMxBaseline(&r->before,used_mask)) {r->gate_reason=5;result=95;goto done;}
 if(memcmp(binding->expected,r->before.sample[0],sizeof binding->expected)) {r->gate_reason=6;result=11;goto done;}
''', ''' if(owner_used!=1 ||
  (own?(used_mask&binding->expected_used_mask)!=binding->expected_used_mask:used_mask!=binding->expected_used_mask) ||
  !KebabGpuCxMxBaseline(&r->before,used_mask,own)) {r->gate_reason=5;result=95;goto done;}
 if(KebabGpuCxMxDiffers(binding,&r->before,used_mask,own)) {r->gate_reason=6;result=11;goto done;}
'''),
    ],
    'bsd/dev/KebabGpuCxMxOwner.inc': [
        ('''int kebab_rpmh_gpu_cxmx(unsigned action,const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,KebabGpuCxMxRecord *out)
''', '''/* kebab 0050: TCS1 cmd0 keeps the last command this owner sent (touch, Wi-Fi or DDR). Accept it only
 * if our tables produce exactly that command and its used_mask bit is set; never an ARC address. */
static int kebab_gpu_cxmx_own_command(uint32_t msgid,uint32_t addr,uint32_t data,uint32_t used)
{
 kebab_rpmh_cmd cmd={msgid,addr,data};uint32_t bit;
 if(((addr>>16)&15u)==3u || !kebab_rpmh_cmd_allowed(&cmd))return 0;
 bit=kebab_rpmh_cmd_bit(&cmd);
 return bit!=0 && (used&bit)==bit;
}
int kebab_rpmh_gpu_cxmx(unsigned action,const KebabGpuCxMxIo *io,const KebabGpuCxMxBinding *binding,KebabGpuCxMxRecord *out)
'''),
        ('''used_mask,&kebab_gpu_cxmx_ledger,out);''', '''used_mask,&kebab_gpu_cxmx_ledger,out,kebab_gpu_cxmx_own_command);'''),
    ],
}


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0050' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
