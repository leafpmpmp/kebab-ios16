#!/usr/bin/env python3
"""Let kebab_ufs.c get past the first TEST UNIT READY after a bare ABL hand-off.

Phase 5 boot 0c: with the UFS IOMMU domain attached (firmware 10), the first
command reached the device and came back as
    KEBAB UFS: command 0x00 failed: ocs 0x0 upiu 0x21 response 0x1 status 0x2
i.e. CHECK CONDITION with the UPIU Response byte at 01h (Target Failure). The
driver latches any nonzero Response as fatal, so its own unit-attention retry
for this exact command never runs. GFander's firmware re-initialised UFS and
issued SCSI commands before hand-off, which consumed the pending condition; our
firmware does not touch UFS.

Changes (bsd/dev/kebab_ufs.c):
  1. CHECK CONDITION with Response 01h is a normal SCSI result: like Linux
     ufshcd, the status and sense data decide, nothing is latched.
  2. Every CHECK CONDITION prints the sense format, key, ASC and ASCQ.
  3. TEST UNIT READY is retried (up to 20 times, 100 ms apart) for a
     well-formed UNIT ATTENTION (key 6, as before) or NOT READY (key 2).

usage: patch-kebab-ufs-tur.py path/to/kebab_ufs.c
"""
import sys
from pathlib import Path

OLD_FAIL = """	if (ocs || ucd->resp[0] != 0x21 || ucd->resp[2] != su.lun ||
	    ucd->resp[3] != 0 || ucd->resp[6]) {
		ufs_fail();
	}
"""
NEW_FAIL = """	/*
	 * Response 01h (Target Failure) with CHECK CONDITION is how this device
	 * reports a pending unit attention after a bare bootloader hand-off. Like
	 * Linux ufshcd, let the SCSI status and sense data decide that case.
	 */
	bool check_condition = ucd->resp[6] == 1 && ucd->resp[7] == 2;
	if (ocs || ucd->resp[0] != 0x21 || ucd->resp[2] != su.lun ||
	    ucd->resp[3] != 0 || (ucd->resp[6] && !check_condition)) {
		ufs_fail();
	}
"""

OLD_RETRY = """		if (!su.failed && cdb[0] == 0 && ucd->resp[7] == 2 &&
		    sense_len >= 3 && sense_len <= 18 && data_len >= sense_len + 2 &&
		    data_len <= sizeof(ucd->resp) - 32 &&
		    (((sense_type == 0x70 || sense_type == 0x71) && (ucd->resp[36] & 0xf) == 6) ||
		    ((sense_type == 0x72 || sense_type == 0x73) && (ucd->resp[35] & 0xf) == 6))) {
			return EAGAIN;
		}
"""
NEW_RETRY = """		bool sense_ok = ucd->resp[7] == 2 && sense_len >= 3 && sense_len <= 18 &&
		    data_len >= sense_len + 2 && data_len <= sizeof(ucd->resp) - 32;
		bool fixed = sense_type == 0x70 || sense_type == 0x71;
		bool descriptor = sense_type == 0x72 || sense_type == 0x73;
		unsigned key = fixed ? (ucd->resp[36] & 0xf) : descriptor ? (ucd->resp[35] & 0xf) : 0xff;
		if (sense_ok) {
			printf("KEBAB UFS: sense format 0x%02x key 0x%x asc 0x%02x ascq 0x%02x (length %u)\\n",
			    sense_type, key,
			    fixed && sense_len >= 14 ? ucd->resp[46] : descriptor ? ucd->resp[36] : 0xff,
			    fixed && sense_len >= 14 ? ucd->resp[47] : descriptor ? ucd->resp[37] : 0xff,
			    sense_len);
		}
		/* UNIT ATTENTION (6) or NOT READY (2) on TEST UNIT READY: try again. */
		if (!su.failed && cdb[0] == 0 && sense_ok && (fixed || descriptor) &&
		    (key == 6 || key == 2)) {
			return EAGAIN;
		}
"""

OLD_LOOP = """		for (int i = 0; i < 3; i++) {
			error = ufs_scsi(tur, sizeof(tur), 0, false);
			if (error != EAGAIN) {
				break;
			}
		}
"""
NEW_LOOP = """		for (int i = 0; i < 20; i++) {
			error = ufs_scsi(tur, sizeof(tur), 0, false);
			if (error != EAGAIN) {
				break;
			}
			delay(100000);  /* 100 ms */
		}
		if (error == EAGAIN) {
			printf("KEBAB UFS: TEST UNIT READY still not ready after 20 tries\\n");
			error = EIO;
		}
"""


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    for old in (OLD_FAIL, OLD_RETRY, OLD_LOOP):
        if text.count(old) != 1:
            raise SystemExit(f'expected exactly one copy of:\n{old}')
    text = text.replace(OLD_FAIL, NEW_FAIL).replace(OLD_RETRY, NEW_RETRY).replace(OLD_LOOP, NEW_LOOP)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
