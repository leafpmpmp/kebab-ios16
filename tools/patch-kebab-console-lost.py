#!/usr/bin/env python3
"""The console's lost output is marked where it was lost, and less of it is lost (kebab 0067),
after run 98.

Run 98: kernel 94 ran GPURESET on the console thread, which is also the only thread that empties
the console's 16 KiB ring regularly. iOS's start-up filled the ring within those 2.1 s and the
rest of GPURESET's output was dropped without a trace in the log; a capture then showed GPURESET
had passed. Runs 93 and 94 had been read as hangs from the same missing lines.

1. The ring is 256 KiB (was 16 KiB): about 20 s of iOS's start-up output while the console thread
   is busy, where 16 KiB held under 2 s.
2. Output that is dropped is counted (log_lost), and the next write that has room first puts
   "KEBAB CONSOLE: N bytes of output lost here" into the ring, at the place of the gap. The notice
   is formatted by hand: this is the console's own output path, so printf would come back here.
3. A write that finds another CPU copying into the ring waits for it, at most 50 us, instead of
   dropping at once. The holder copies with interrupts disabled, so it cannot be preempted; it is
   never this CPU's own (a fault while holding), which is not waited for.
4. A write goes in whole or not at all (it went in as far as it fitted). Every write today is one
   character (_cnputc), a KDP frame or a whole line (kebab_usb_log_whole), so only the frames change:
   a part of one was useless.

kebab_usb_log_whole() keeps its wait for room (about 4 s) and writes the notice first too. Nothing
else in the console changes: the ring is emptied as before, 511 bytes a packet.

usage: patch-kebab-console-lost.py TREE   (the xnu tree, after kebab 0066)
"""
import sys
from pathlib import Path

NAME = 'bsd/dev/kebab_usb.c'

EDITS = [
    ('#define LOG_RING_SIZE  16384\n',
     '#define LOG_RING_SIZE  (256u * 1024u)  /* kebab 0067: was 16 KiB */\n'
     '#define UD_LOG_WAIT_NS 50000u          /* kebab 0067: the longest wait for another CPU\'s copy */\n'
     '#define UD_LOG_NOTICE_MAX 80u          /* kebab 0067: the lost-output notice, 65 bytes at most */\n'),
    ('    uint64_t log_dropped;\n',
     '    uint64_t log_dropped;\n'
     '    uint64_t log_lost;      /* kebab 0067: dropped since the last notice in the ring */\n'),
]

LOG_START = 'void\nkebab_usb_log(const char *buf, size_t len)\n{'
LOG_LAST = 'if (panic_active()) kebab_usb_log_flush();\n}\n'
LOG_HAS = ('kebab_klog_put(buf, len);', 'os_atomic_cmpxchg(&ud.log_busy, 0u, cpu, acquire)',
           'ud.log_ring[head] = buf[i];')

LOG_NEW = r'''/* kebab 0067 begin: ring writers */
#ifndef UD_PAUSE
#define UD_PAUSE() __builtin_arm_yield()
#endif

/*
 * kebab 0067: output the console cannot keep is no longer lost without a trace.
 * The bytes dropped since the last notice are counted in log_lost, and the next
 * write with room for it puts "KEBAB CONSOLE: N bytes of output lost here" into
 * the ring first, at the place of the gap.  The notice is formatted by hand:
 * this is the console's own output path, so printf would come back here.
 */
static uint32_t
ud_log_notice(char *out, uint64_t lost)
{
	static const char first[] = "\r\nKEBAB CONSOLE: ";
	static const char last[] = " bytes of output lost here\r\n";
	char digits[20];
	uint32_t n = 0, d = 0;

	for (uint32_t i = 0; i < sizeof(first) - 1; i++) out[n++] = first[i];
	do {
		digits[d++] = (char)('0' + lost % 10);
		lost /= 10;
	} while (lost != 0 && d < sizeof(digits));
	while (d != 0) out[n++] = digits[--d];
	for (uint32_t i = 0; i < sizeof(last) - 1; i++) out[n++] = last[i];
	return n;
}

static void
ud_log_lose(size_t len)
{
	os_atomic_add(&ud.log_dropped, (uint64_t)len, relaxed);
	os_atomic_add(&ud.log_lost, (uint64_t)len, relaxed);
}

/*
 * Put buf into the ring whole, after the notice that is due, if any.  False, and
 * nothing written, when there is no room for both.  The caller holds log_busy
 * with interrupts disabled.
 */
static bool
ud_log_put_locked(const char *buf, size_t len)
{
	char notice[UD_LOG_NOTICE_MAX];
	uint64_t lost = os_atomic_load(&ud.log_lost, relaxed);
	uint32_t n = lost ? ud_log_notice(notice, lost) : 0;
	uint32_t head = os_atomic_load(&ud.log_head, relaxed);
	uint32_t tail = os_atomic_load(&ud.log_tail, acquire);
	uint32_t room = (tail + LOG_RING_SIZE - head - 1) % LOG_RING_SIZE;

	if ((uint64_t)n + len > room) return false;
	for (uint32_t i = 0; i < n; i++) {
		ud.log_ring[head] = notice[i];
		head = (head + 1) % LOG_RING_SIZE;
	}
	for (size_t i = 0; i < len; i++) {
		ud.log_ring[head] = buf[i];
		head = (head + 1) % LOG_RING_SIZE;
	}
	/* Bytes another CPU lost meanwhile stay counted for the next notice. */
	if (lost) os_atomic_sub(&ud.log_lost, lost, relaxed);
	os_atomic_store(&ud.log_head, head, release);
	return true;
}

/*
 * Take log_busy.  Another CPU holds it only while it copies into the ring with
 * interrupts disabled, so it cannot be preempted: wait for it, but no longer
 * than UD_LOG_WAIT_NS.  Never wait for this CPU's own hold (a fault inside it).
 */
static bool
ud_log_claim(uint32_t cpu)
{
	uint64_t wait, until;

	if (os_atomic_cmpxchg(&ud.log_busy, 0u, cpu, acquire)) return true;
	nanoseconds_to_absolutetime(UD_LOG_WAIT_NS, &wait);
	until = mach_absolute_time() + wait;
	do {
		uint32_t holder = os_atomic_load(&ud.log_busy, relaxed);

		if (holder == cpu) return false;
		if (holder == 0 && os_atomic_cmpxchg(&ud.log_busy, 0u, cpu, acquire)) return true;
		UD_PAUSE();
	} while (mach_absolute_time() < until);
	return false;
}

void
kebab_usb_log(const char *buf, size_t len)
{
	/* Capture into the kernel ring so a later crash can still be read. */
	extern void kebab_klog_put(const char *buf, size_t len);

	kebab_klog_put(buf, len);
	if (!ud.running || !buf || !len) return;
	boolean_t irq = ml_set_interrupts_enabled(FALSE);
	uint32_t cpu = (uint32_t)cpu_number() + 1;
	if (!ud_log_claim(cpu)) {
		ud_log_lose(len);
		ml_set_interrupts_enabled(irq);
		return;
	}
	if (!ud_log_put_locked(buf, len)) ud_log_lose(len);
	os_atomic_store(&ud.log_busy, 0u, release);
	ml_set_interrupts_enabled(irq);
	if (panic_active()) kebab_usb_log_flush();
}
/* kebab 0067 end: ring writers */
'''

WHOLE_START = ('/*\n * kebab 0042: a whole line that is not dropped, for a reader sending a file (kebab_log_pull.c).\n'
               ' * kebab_usb_log() drops a line when the ring is full or another CPU is writing; this waits for both,\n')
WHOLE_LAST = 'if (ud.running) os_atomic_add(&ud.log_dropped, (uint64_t)len, relaxed);\n}\n'
WHOLE_HAS = ('kebab_usb_log_whole(const char *buf, size_t len)', 'tries < 200000', 'delay(20);')

WHOLE_NEW = r'''/*
 * kebab 0042: a whole line that is not dropped, for a reader sending a file (kebab_log_pull.c).
 * kebab_usb_log() drops what has no room or waits too long for another CPU; this waits for both,
 * draining the ring meanwhile, and gives up only after about 4 s. It does not go to the crash ring.
 * kebab 0067: a notice that is due goes in first, and a line given up is counted for the next one.
 */
void
kebab_usb_log_whole(const char *buf, size_t len)
{
	if (!buf || len == 0 || len >= LOG_RING_SIZE / 2) return;
	for (unsigned tries = 0; ud.running && tries < 200000; tries++) {
		boolean_t irq = ml_set_interrupts_enabled(FALSE);
		uint32_t cpu = (uint32_t)cpu_number() + 1;
		bool put = false;

		if (os_atomic_cmpxchg(&ud.log_busy, 0u, cpu, acquire)) {
			put = ud_log_put_locked(buf, len);
			os_atomic_store(&ud.log_busy, 0u, release);
		}
		ml_set_interrupts_enabled(irq);
		if (put) return;
		kebab_usb_log_flush();
		delay(20);
	}
	if (ud.running) ud_log_lose(len);
}
'''


def swap(text, start, last, has, new):
    if text.count(start) != 1:
        raise SystemExit(f'{NAME}: expected exactly one copy of:\n{start}')
    a = text.index(start)
    b = text.find(last, a)
    if b < 0:
        raise SystemExit(f'{NAME}: no end after:\n{start}')
    b += len(last)
    old = text[a:b]
    for piece in has:
        if piece not in old:
            raise SystemExit(f'{NAME}: the function changed; no:\n{piece}')
    return text[:a] + new + text[b:]


def main():
    tree = Path(sys.argv[1])
    path = tree / NAME
    text = path.read_text()
    if 'kebab 0067' in text:
        raise SystemExit(f'{path}: already patched')
    if 'kebab 0066' not in text:
        raise SystemExit(f'{path}: kebab 0066 is not there')
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{NAME}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    text = swap(text, LOG_START, LOG_LAST, LOG_HAS, LOG_NEW)
    text = swap(text, WHOLE_START, WHOLE_LAST, WHOLE_HAS, WHOLE_NEW)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
