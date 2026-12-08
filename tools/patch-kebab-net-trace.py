#!/usr/bin/env python3
"""en0's trace switches from the ADT as well (kebab 0017, on top of 0015).

The port's hk_net.c can log the first N frames either way (boot-arg net_trace=N) and every DNS
name asked and every TCP connection begun from the phone (net_names=1, up to 3000 lines). This
kernel's boot arguments have no room (604 of 608 bytes), so hk_net_init() also takes them from
/chosen/hios-net-trace and /chosen/hios-net-names (4-byte numbers). Without the properties,
nothing changes. What the trace says (names, addresses) goes to the console log only.

usage: patch-kebab-net-trace.py path/to/bsd/dev/hk_net.c
"""
import sys
from pathlib import Path

EDITS = [
    ('#include <pexpert/pexpert.h>\n', '#include <pexpert/device_tree.h>   /* kebab 0017 */\n#include <pexpert/pexpert.h>\n'),
    ("""	PE_parse_boot_argn("net_trace", &net_trace, sizeof(net_trace));
	PE_parse_boot_argn("net_names", &net_names, sizeof(net_names));
}
""", """	PE_parse_boot_argn("net_trace", &net_trace, sizeof(net_trace));
	PE_parse_boot_argn("net_names", &net_names, sizeof(net_names));
	/* kebab 0017: the boot arguments have no room; the ADT's /chosen says the same */
	{
		DTEntry entry;
		const void *data;
		unsigned int size;

		if (SecureDTLookupEntry(NULL, "/chosen", &entry) == kSuccess) {
			if (SecureDTGetProperty(entry, "hios-net-trace", &data, &size) == kSuccess && size >= sizeof(net_trace)) {
				memcpy(&net_trace, data, sizeof(net_trace));
			}
			if (SecureDTGetProperty(entry, "hios-net-names", &data, &size) == kSuccess && size >= sizeof(net_names)) {
				memcpy(&net_names, data, sizeof(net_names));
			}
		}
		if (net_trace || net_names) {
			printf("net: tracing: the first %u frames, %s\\n", net_trace, net_names ? "DNS names and TCP connections" : "no names");
		}
	}
}
"""),
]


def main():
    path = Path(sys.argv[1])
    text = path.read_text()
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


if __name__ == '__main__':
    main()
