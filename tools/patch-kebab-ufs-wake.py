#!/usr/bin/env python3
"""Wake the UFS device the bootloader left in a low-power mode (on top of 0006).

Phase 5 boot 0d: every TEST UNIT READY came back NOT READY, LOGICAL UNIT NOT
READY, INITIALIZING COMMAND REQUIRED (sense key 2, ASC 04h, ASCQ 02h), 20 times
over 2 s. That is what a UFS logical unit reports while the device is in UFS-Sleep
or UFS-PowerDown, where XBL/ABL leave it at ExitBootServices. Linux brings it back
with ufshcd_set_dev_pwr_mode(UFS_ACTIVE_PWR_MODE): START STOP UNIT with POWER
CONDITION = 1 (Active), CDB byte 4 = 0x10, sent to the UFS Device well-known LU
(UPIU LUN 0xD0). GFander's firmware re-initialised UFS before hand-off, so the
fork's driver never needed this.

Changes (bsd/dev/kebab_ufs.c):
  1. ufs_scsi remembers the last sense key/ASC/ASCQ (key 0xff when none).
  2. In the TEST UNIT READY loop, the first 2/04/02 sends that START STOP UNIT to
     LUN 0xD0 (up to 4 tries, 10 ms apart, so a unit attention on the W-LUN is
     consumed), restores the LUN and tests again.

usage: patch-kebab-ufs-wake.py path/to/kebab_ufs.c
"""
import sys
from pathlib import Path

DECL_ANCHOR = "static int\nufs_scsi(const uint8_t *cdb, unsigned cdb_len, uint32_t len, bool write)\n{\n"
DECL = ("/* Last sense from a CHECK CONDITION; key 0xff when the last command had none. */\n"
        "static uint8_t ufs_sense_key = 0xff, ufs_sense_asc = 0xff, ufs_sense_ascq = 0xff;\n\n")

OLD_START = """	if (su.failed) {
		return EIO;
	}
	if (cdb_len > 16 || len > BOUNCE_SIZE || (len & 3)) {
"""
NEW_START = """	if (su.failed) {
		return EIO;
	}
	ufs_sense_key = ufs_sense_asc = ufs_sense_ascq = 0xff;
	if (cdb_len > 16 || len > BOUNCE_SIZE || (len & 3)) {
"""

OLD_SENSE = """			    sense_len);
		}
"""
NEW_SENSE = """			    sense_len);
			if (fixed || descriptor) {
				ufs_sense_key = (uint8_t)key;
				ufs_sense_asc = fixed && sense_len >= 14 ? ucd->resp[46] : descriptor ? ucd->resp[36] : 0xff;
				ufs_sense_ascq = fixed && sense_len >= 14 ? ucd->resp[47] : descriptor ? ucd->resp[37] : 0xff;
			}
		}
"""

OLD_LOOP = """		for (int i = 0; i < 20; i++) {
			error = ufs_scsi(tur, sizeof(tur), 0, false);
			if (error != EAGAIN) {
				break;
			}
			delay(100000);  /* 100 ms */
		}
"""
NEW_LOOP = """		bool woken = false;
		for (int i = 0; i < 20; i++) {
			error = ufs_scsi(tur, sizeof(tur), 0, false);
			if (error != EAGAIN) {
				break;
			}
			/*
			 * NOT READY, LOGICAL UNIT NOT READY, INITIALIZING COMMAND REQUIRED
			 * (2/04/02): the bootloader left the device in a low-power mode.
			 * Like Linux ufshcd_set_dev_pwr_mode(UFS_ACTIVE_PWR_MODE), send
			 * START STOP UNIT with POWER CONDITION = Active to the UFS Device
			 * well-known LU (UPIU LUN 0xD0) once, then test again.
			 */
			if (!woken && ufs_sense_key == 2 && ufs_sense_asc == 0x04 && ufs_sense_ascq == 0x02) {
				static const uint8_t ssu[6] = { 0x1b, 0, 0, 0, 0x10, 0 };
				uint8_t saved_lun = su.lun;
				int ssu_error = EIO;
				woken = true;
				su.lun = 0xd0;
				for (int j = 0; j < 4 && !su.failed; j++) {
					ssu_error = ufs_scsi(ssu, sizeof(ssu), 0, false);
					if (ssu_error == 0) {
						break;
					}
					delay(10000);  /* 10 ms; a unit attention clears once reported */
				}
				su.lun = saved_lun;
				printf("KEBAB UFS: START STOP UNIT (power condition active) to the device W-LUN: %d\\n",
				    ssu_error);
				continue;
			}
			delay(100000);  /* 100 ms */
		}
"""


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    for old in (DECL_ANCHOR, OLD_START, OLD_SENSE, OLD_LOOP):
        if text.count(old) != 1:
            raise SystemExit(f'expected exactly one copy of:\n{old}')
    text = text.replace(DECL_ANCHOR, DECL + DECL_ANCHOR)
    text = text.replace(OLD_START, NEW_START).replace(OLD_SENSE, NEW_SENSE).replace(OLD_LOOP, NEW_LOOP)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
