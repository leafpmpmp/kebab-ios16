#!/usr/bin/env python3
"""IOKit lookups that find nothing, and opens that fail, by process (kebab 0030, on top of 0029).

The app switcher shows every app but the current one as a solid grey card (owner, 2026-12-08): the
snapshots SpringBoard keeps of apps are not made. Userland logs do not reach the console, so this
shows from the kernel side what userland asks IOKit for and does not get, e.g. a hardware service
the snapshot path wants (a scaler, an image encoder) that this port does not have.

In iokit/Kernel/IOUserClient.cpp, internal_io_service_get_matching_service() (one service, nothing
found), internal_io_service_get_matching_services() (an iterator that is empty: its first object is
peeked and the iterator reset before it is handed out) and is_io_service_open_extended() (a result
other than success) record the calling process's name, a short form of the matching dictionary
(IOProviderClass, IONameMatch, IOPropertyMatch's first key, IOResourceMatch, ...) or the service's
class and the connection type, and the result. Each (process, kind, query) once, with a count, in a
table of 160 kept since the last dump. Console IOMISS? prints the table and empties it, so a dump
before and after an action shows what that action looked for. Reads only; lookups that find
something are not touched.

usage: patch-kebab-iokit-misses.py XNU_TREE
"""
import sys
from pathlib import Path

UC_EDITS = [
    # the table, the describer and the report, before the plural matching helper
    ("""static kern_return_t
internal_io_service_get_matching_services(
""", """#if defined(KEBAB)
/* kebab 0030: lookups that find nothing and opens that fail, by process and query, each once. */
extern "C" void proc_selfname(char *buf, int size);
#define KEBAB_IOMISS_MAX 160u
static struct {
	char proc[17], what[72];
	uint32_t kind, count;
	int result;
} kebab_iomiss[KEBAB_IOMISS_MAX];
static uint32_t kebab_iomiss_used, kebab_iomiss_dropped;
static LCK_GRP_DECLARE(kebab_iomiss_grp, "kebab_iomiss");
static LCK_MTX_DECLARE(kebab_iomiss_lock, &kebab_iomiss_grp);

static void
kebab_iomiss_describe(OSDictionary *dict, char *out, size_t size)
{
	static const char *const keys[] = {
		"IOProviderClass", "IONameMatch", "IOPropertyMatch", "IOResourceMatch",
		"IOPathMatch", "IOParentMatch", "IOLocationMatch", "IOPropertyExistsMatch",
	};
	size_t n = 0;

	out[0] = 0;
	for (unsigned i = 0; dict != NULL && i < sizeof(keys) / sizeof(keys[0]) && n + 2 < size; i++) {
		OSObject *o = dict->getObject(keys[i]);
		const char *value = NULL;
		if (o == NULL) {
			continue;
		}
		OSString *s = OSDynamicCast(OSString, o);
		OSArray *a = OSDynamicCast(OSArray, o);
		OSDictionary *d = OSDynamicCast(OSDictionary, o);
		if (s == NULL && a != NULL && a->getCount() > 0) {
			s = OSDynamicCast(OSString, a->getObject(0));
		}
		if (s != NULL) {
			value = s->getCStringNoCopy();
		} else if (d != NULL) {
			OSCollectionIterator *it = OSCollectionIterator::withCollection(d);
			OSSymbol *k = it ? OSDynamicCast(OSSymbol, it->getNextObject()) : NULL;
			n += (size_t)snprintf(out + n, size - n, "%s%s:%s", n ? " " : "", keys[i] + 2,
			    k ? k->getCStringNoCopy() : "?");
			OSSafeReleaseNULL(it);
			continue;
		}
		n += (size_t)snprintf(out + n, size - n, "%s%s:%s", n ? " " : "", keys[i] + 2, value ? value : "?");
	}
	if (out[0] == 0) {
		strlcpy(out, dict ? "(no class keys)" : "(not a dictionary)", size);
	}
}

static void
kebab_iomiss_note(uint32_t kind, const char *what, int result)
{
	char proc[17];
	proc_selfname(proc, sizeof(proc));
	lck_mtx_lock(&kebab_iomiss_lock);
	uint32_t i;
	for (i = 0; i < kebab_iomiss_used; i++) {
		if (kebab_iomiss[i].kind == kind && !strcmp(kebab_iomiss[i].proc, proc) &&
		    !strcmp(kebab_iomiss[i].what, what)) {
			kebab_iomiss[i].count++;
			kebab_iomiss[i].result = result;
			break;
		}
	}
	if (i == kebab_iomiss_used) {
		if (kebab_iomiss_used < KEBAB_IOMISS_MAX) {
			strlcpy(kebab_iomiss[i].proc, proc, sizeof(kebab_iomiss[i].proc));
			strlcpy(kebab_iomiss[i].what, what, sizeof(kebab_iomiss[i].what));
			kebab_iomiss[i].kind = kind;
			kebab_iomiss[i].count = 1;
			kebab_iomiss[i].result = result;
			kebab_iomiss_used++;
		} else {
			kebab_iomiss_dropped++;
		}
	}
	lck_mtx_unlock(&kebab_iomiss_lock);
}

static void
kebab_iomiss_note_dict(uint32_t kind, OSDictionary *dict, int result)
{
	char what[72];
	kebab_iomiss_describe(dict, what, sizeof(what));
	kebab_iomiss_note(kind, what, result);
}

/* IOMISS?: print the table, then empty it. */
extern "C" void kebab_iokit_miss_report(void);
extern "C" void
kebab_iokit_miss_report(void)
{
	static const char *const kinds[] = { "?", "find-one", "find-all", "open" };
	lck_mtx_lock(&kebab_iomiss_lock);
	IOLog("KEBAB IOMISS: %u kinds of miss since the last dump%s\\n", kebab_iomiss_used,
	    kebab_iomiss_dropped ? " (table full: some dropped)" : "");
	for (uint32_t i = 0; i < kebab_iomiss_used; i++) {
		IOLog("KEBAB IOMISS: %-16s %-8s %s -> 0x%x x%u\\n", kebab_iomiss[i].proc,
		    kinds[kebab_iomiss[i].kind < 4 ? kebab_iomiss[i].kind : 0], kebab_iomiss[i].what,
		    (unsigned)kebab_iomiss[i].result, kebab_iomiss[i].count);
	}
	kebab_iomiss_used = 0;
	kebab_iomiss_dropped = 0;
	lck_mtx_unlock(&kebab_iomiss_lock);
}
#endif

static kern_return_t
internal_io_service_get_matching_services(
"""),
    # plural: peek for emptiness
    ("""		IOTaskRegistryCompatibilityMatching(current_task(), dict);
		*existing = IOUserIterator::withIterator(IOService::getMatchingServices( dict ));
		kr = kIOReturnSuccess;
""", """		IOTaskRegistryCompatibilityMatching(current_task(), dict);
#if defined(KEBAB)
		{
			/* kebab 0030: an empty answer is a miss; peek, then hand out from the start */
			OSIterator *kebab_iter = IOService::getMatchingServices( dict );
			if (kebab_iter == NULL || kebab_iter->getNextObject() == NULL) {
				kebab_iomiss_note_dict(2, dict, kebab_iter ? 0 : kIOReturnNoMemory);
			}
			if (kebab_iter != NULL) {
				kebab_iter->reset();
			}
			*existing = IOUserIterator::withIterator(kebab_iter);
		}
#else
		*existing = IOUserIterator::withIterator(IOService::getMatchingServices( dict ));
#endif
		kr = kIOReturnSuccess;
"""),
    # singular
    ("""		*service = IOService::copyMatchingService( dict );
		kr = *service ? kIOReturnSuccess : kIOReturnNotFound;
""", """		*service = IOService::copyMatchingService( dict );
		kr = *service ? kIOReturnSuccess : kIOReturnNotFound;
#if defined(KEBAB)
		if (*service == NULL) {
			kebab_iomiss_note_dict(1, dict, kr);   /* kebab 0030 */
		}
#endif
"""),
    # open
    ("""	*connection = client;
	*result = res;
#if defined(KEBAB)
 if(kebab_fairplay_resource_observer_enabled())
  kebab_fairplay_service_evidence(4,service->getMetaClass()->getClassName(),128,res,(int)connect_type);
#endif
""", """	*connection = client;
	*result = res;
#if defined(KEBAB)
 if(kebab_fairplay_resource_observer_enabled())
  kebab_fairplay_service_evidence(4,service->getMetaClass()->getClassName(),128,res,(int)connect_type);
	if (res != kIOReturnSuccess) {          /* kebab 0030 */
		char what[72];
		snprintf(what, sizeof(what), "%s type %u", service->getMetaClass()->getClassName(), (unsigned)connect_type);
		kebab_iomiss_note(3, what, res);
	}
#endif
"""),
]

USB_EDITS = [
    ('#define UD_KEYS_DUMP 91u   /* kebab 0028 */\n',
     '#define UD_KEYS_DUMP 91u   /* kebab 0028 */\n#define UD_IOKIT_MISSES 92u   /* kebab 0030 */\n'),
    ('extern void kebab_spmi_keys_dump(void);   /* kebab 0028 */\n',
     'extern void kebab_spmi_keys_dump(void);   /* kebab 0028 */\nextern void kebab_iokit_miss_report(void);   /* kebab 0030 */\n'),
    ("""		if (ud_command_seen(buf, received, "KEYS?\\n", sizeof("KEYS?\\n") - 1)) {
			return UD_KEYS_DUMP;          /* kebab 0028 */
		}
""", """		if (ud_command_seen(buf, received, "KEYS?\\n", sizeof("KEYS?\\n") - 1)) {
			return UD_KEYS_DUMP;          /* kebab 0028 */
		}
		if (ud_command_seen(buf, received, "IOMISS?\\n", sizeof("IOMISS?\\n") - 1)) {
			return UD_IOKIT_MISSES;       /* kebab 0030 */
		}
"""),
    ("""	} else if (command == UD_KEYS_DUMP) {      /* kebab 0028 */
		kebab_spmi_keys_dump();
		kebab_usb_log_flush();
""", """	} else if (command == UD_KEYS_DUMP) {      /* kebab 0028 */
		kebab_spmi_keys_dump();
		kebab_usb_log_flush();
	} else if (command == UD_IOKIT_MISSES) {      /* kebab 0030 */
		kebab_iokit_miss_report();
		kebab_usb_log_flush();
"""),
]


def patch(path, edits):
    text = path.read_text()
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f'{path}: expected exactly one copy of:\n{old}')
        text = text.replace(old, new)
    path.write_text(text)
    print('patched', path)


def main():
    tree = Path(sys.argv[1])
    uc = tree / 'iokit/Kernel/IOUserClient.cpp'
    if 'kebab_iomiss' in uc.read_text():
        raise SystemExit('already patched')
    patch(uc, UC_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
