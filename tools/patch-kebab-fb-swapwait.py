#!/usr/bin/env python3
"""SwapWait as 20H392's own display driver does it (kebab 0024, on top of 0023).

Run 32 (2026-12-08): FBCHECK with a band on the panel found the panel equal to iOS's surface (0 of
2400 rows differ): the stale strips are in what iOS drew, not in our copy. The same check counted
iOS's SwapWait calls: of 1,040, 752 were answered "not found" at once and none ever waited, because
iOS calls it as (0, 2, 0) and (0, 0x80000003, 0), while the fork's driver took the scalars as
[swap id, timeout ms, 0] (its notes: a convention, no reverse-engineering evidence) and rejects id 0.

The donor kernelcache's IOMobileFramebufferLegacy::swap_wait (0xfffffff005c130d8) and
swap_wait_gated (0xfffffff005c11160; log "IOMFB %s: swapId = %d, options = 0x%x, noBlock = 0x%x")
take [swap id, options, timeout ms]; options bit 31 is no-block, the low bits the mode:
  0  until the swap is neither displayed nor pending/queued (its buffers are released)
  1  until the swap is no longer pending/queued (it has been displayed)
  2  until there is no pending swap and the swap queue is empty
  3, 4  answered at once (with no-block: kIOReturnBusy while swaps are in flight)
Nothing to wait for returns kIOReturnSuccess (its common exit); no-block where a wait is needed
returns kIOReturnBusy; the wait itself is commandSleep on the swap queue, re-checked after every
wake, with a 5 s guard. This copy driver "displays" a swap by copying it, after which its surfaces
are free, so modes 0 and 1 both wait for the copy, and mode 2 waits until nothing is queued. The
timeout stays bounded by KEBAB_FB_SWAP_WAIT_MAX_MS (kIOReturnTimeout). While the panel is off a
queued swap is completed without a copy (display on presents the kept record, as before), so no
wait can stall on a dark panel. FBCHECK reports the new outcome counts, the modes asked for, and
how many swaps a newer swap replaced before their copy.

usage: patch-kebab-fb-swapwait.py XNU_TREE
"""
import sys
from pathlib import Path

OLD_WAIT_START = '\tcase kKebabFBSwapWait: {\n'
OLD_WAIT_END = '\tcase kKebabFBGetID:\n'
NEW_WAIT = """	case kKebabFBSwapWait: {
		/*
		 * kebab 0024: 20H392's IOMobileFramebufferLegacy::swap_wait / swap_wait_gated, read from
		 * the donor kernelcache: [swap id, options, timeout ms]; options bit 31 = no-block, the
		 * low bits the mode (0: until the swap's buffers are released, 1: until it has been shown,
		 * 2: until nothing is queued -- iOS's usual 0/2/0 --, 3 and 4: never wait). Nothing to wait
		 * for is success; no-block where a wait is needed is Busy. Shown = copied here: the panel
		 * holds a copy, so a copied swap's surfaces are free at once.
		 */
		uint32_t swapID = args->scalarInputCount > 0 ? (uint32_t)args->scalarInput[0] : 0;
		uint32_t options = args->scalarInputCount > 1 ? (uint32_t)args->scalarInput[1] : 0;
		uint32_t timeout = args->scalarInputCount > 2 ? (uint32_t)args->scalarInput[2] : 0;
		bool noBlock = (options & 0x80000000u) != 0;
		uint32_t mode = options & 0x7fffffffu;
		uint64_t deadline = 0;
		bool waited = false;
		if (timeout == 0 || timeout > KEBAB_FB_SWAP_WAIT_MAX_MS) {
			timeout = KEBAB_FB_SWAP_WAIT_MAX_MS;    /* Apple: no deadline, a 5 s guard */
		}
		clock_interval_to_deadline(timeout, kMillisecondScale, &deadline);
		IOLockLock(fFB->fLock);
		for (uint32_t i = 0; i < 3; i++) {
			fFB->fWaitArgs[i] = i < args->scalarInputCount ? args->scalarInput[i] : 0;
		}
		fFB->fWaitModes[mode < 5 ? mode : 5]++;
		for (;;) {
			bool inflight = fFB->fPendingValid || fFB->fCompletedID < fFB->fQueuedID;
			bool waiting;
			if (!fFB->availableLocked()) {
				ret = kIOReturnNoDevice;
				break;
			}
			if (mode == 3 || mode == 4) {
				ret = noBlock && inflight ? kIOReturnBusy : kIOReturnSuccess;
				if (ret == kIOReturnBusy) {
					fFB->fWaitBusy++;
				} else {
					fFB->fWaitAlready++;
				}
				break;
			}
			if (mode == 0 || mode == 1) {
				waiting = swapID != 0 && swapID <= fFB->fQueuedID && swapID > fFB->fCompletedID;
			} else if (mode == 2) {
				waiting = inflight;
			} else {
				ret = kIOReturnBadArgument;
				break;
			}
			if (!waiting) {
				ret = kIOReturnSuccess;
				if (waited) {
					fFB->fWaitOK++;
				} else {
					fFB->fWaitAlready++;
				}
				break;
			}
			if (noBlock) {
				ret = kIOReturnBusy;
				fFB->fWaitBusy++;
				break;
			}
			int result = IOLockSleepDeadline(fFB->fLock, &fFB->fCompletedID, deadline, THREAD_ABORTSAFE);
			waited = true;
			if (result == THREAD_TIMED_OUT) {
				ret = kIOReturnTimeout;
				fFB->fWaitTimeout++;
				break;
			}
			if (result == THREAD_INTERRUPTED) {
				ret = kIOReturnAborted;
				break;
			}
		}
		IOLockUnlock(fFB->fLock);
		break;
	}
"""

FB_EDITS = [
    ("""	uint64_t      fWaitArgs[3];
""", """	uint64_t      fWaitArgs[3];
	uint64_t      fWaitBusy, fWaitModes[6], fReplaced;      /* kebab 0024 */
"""),
    # swap(): a queued swap replaced before its copy
    ("""	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
""", """	if (fPendingValid) {
		fReplaced++;            /* kebab 0024: the waiting swap is replaced before its copy */
	}
	memcpy(fPending, rec, KEBAB_FB_SWAP_REC_SIZE);
	fPendingID = id;
"""),
    # vsyncFired(): complete a queued swap on a dark panel
    ("""	bool repaint = false;   /* kebab 0023: FBREPAINT, only when no new swap replaces it */
""", """	if (fb->fPowerOff && fb->fPendingValid) {
		/* kebab 0024: a dark panel shows nothing; complete the queued swap so that no SwapWait
		 * waits on it. fPending keeps the record: display on presents it (powerChangeAction). */
		fb->fPendingValid = false;
		if (fb->fPendingID > fb->fCompletedID) {
			fb->fCompletedID = fb->fPendingID;
		}
		fb->fCompletedTime = now;
		IOLockWakeup(fb->fLock, &fb->fCompletedID, false);
	}
	bool repaint = false;   /* kebab 0023: FBREPAINT, only when no new swap replaces it */
"""),
    # FBCHECK: the new counters
    ("""	uint64_t presented_at, swapped_at, ok, already, timedout, notfound, wargs[3];
""", """	uint64_t presented_at, swapped_at, ok, already, timedout, notfound, wargs[3];
	uint64_t busy, modes[6], replaced;      /* kebab 0024 */
"""),
    ("""	memcpy(wargs, fb->fWaitArgs, sizeof(wargs));
	IOLockUnlock(fb->fLock);
""", """	memcpy(wargs, fb->fWaitArgs, sizeof(wargs));
	busy = fb->fWaitBusy;
	memcpy(modes, fb->fWaitModes, sizeof(modes));
	replaced = fb->fReplaced;
	IOLockUnlock(fb->fLock);
"""),
    ("""	IOLog("KEBAB FB CHECK: SwapWait %llu done after a wait, %llu already done, %llu timed out, %llu not found (last: id %u, %u queued); last call %llu/%llu/%llu\\n",
	    ok, already, timedout, notfound, nf_id, nf_queued, wargs[0], wargs[1], wargs[2]);
""", """	IOLog("KEBAB FB CHECK: SwapWait %llu done after a wait, %llu nothing to wait for, %llu busy (no-block), %llu timed out; last call %llu/0x%llx/%llu\\n",
	    ok, already, busy, timedout, wargs[0], wargs[1], wargs[2]);
	IOLog("KEBAB FB CHECK: SwapWait modes 0-4 %llu/%llu/%llu/%llu/%llu, other %llu; %llu swaps replaced before their copy\\n",
	    modes[0], modes[1], modes[2], modes[3], modes[4], modes[5], replaced);
	(void)notfound;
	(void)nf_id;
	(void)nf_queued;
"""),
]


def main():
    tree = Path(sys.argv[1])
    path = tree / 'iokit/Kernel/arm/KebabFramebuffer.cpp'
    text = path.read_text()
    if 'kebab 0024' in text:
        raise SystemExit('already patched')
    if 'kebab_framebuffer_check' not in text:
        raise SystemExit('0023 first')
    start = text.find(OLD_WAIT_START)
    end = text.find(OLD_WAIT_END, start)
    if start < 0 or end < 0 or text.count(OLD_WAIT_START) != 1 or 'fWaitNotFound++' not in text[start:end]:
        raise SystemExit(f'{path}: the 0023 SwapWait case was not found')
    text = text[:start] + NEW_WAIT + text[end:]
    for old, new in FB_EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
