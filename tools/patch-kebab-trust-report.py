#!/usr/bin/env python3
"""The owner trust module's load check (kebab 0071, stage 3 step 2; on top of 0070).

DarwinBoot hands the kernel a bundle of trust cache modules. load_static_trust_cache() loads the first as
the static trust cache, the second as the second static one (CONFIG_SECOND_STATIC_TRUST_CACHE), and every
later one as an engineering trust cache, which our DEVELOPMENT configuration allows
(TRUST_CACHE_INCLUDE_INTERNAL_CODE). A module that fails to load as engineering only prints a line, and
those lines come before the USB console starts, so they are never seen. Stage 3's owner module (the
cdhashes of our builds of the NativeAdrenoMetal plug-in and Turnip, tools/kebab-trust-bundle.py --owner)
is the fourth module, after Apple's three.

The loader now records what it did with each of the first 8 modules: the type it loaded it as, and
loaded, skipped (engineering not allowed) or failed with its TCReturn. Console TRUST? (127, read-only, on
the console's thread) prints AMFI's trust cache interface version, the runtime's settings and each
module's record. For each loaded module it then asks the runtime, through query_trust_cache() as the
kernel's code signing does, about the module's first and last cdhash: once with the static query (which
includes engineering trust caches) and once with the query of all types. Each answer names the module
that answered, its trust cache type, and the entry's hash type, flags and constraint category. An all-zero
cdhash, which no module holds, is the control and must come back absent. Nothing is written; no GPU.

usage: patch-kebab-trust-report.py XNU_TREE
"""
import sys
from pathlib import Path

TRUSTCACHE = 'bsd/kern/kern_trustcache.c'
USB = 'bsd/dev/kebab_usb.c'

RECORDS = r'''
#if defined(KEBAB)
/*
 * kebab 0071: what load_static_trust_cache() did with each external module, for the console's TRUST?
 * (its printf lines come before the USB console starts and are never seen). Written once, early in
 * boot on one thread, before the console can read them.
 */
#define KEBAB_TC_RECORDS 8u
#define KEBAB_TC_LOADED  1
#define KEBAB_TC_SKIPPED 2
#define KEBAB_TC_FAILED  3
struct kebab_tc_record {
	uintptr_t module;                       /* the module, in the trust cache segment */
	const TrustCache_t *trust_cache;        /* set when loaded */
	TCType_t type;                          /* the type it was loaded as */
	uint8_t state;
	TCReturn_t result;
};
static bool kebab_tc_attempted;
static uint32_t kebab_tc_count;
static struct kebab_tc_record kebab_tc_records[KEBAB_TC_RECORDS];

static void
kebab_tc_note(uint32_t index, uintptr_t module, const TrustCache_t *trust_cache, TCType_t type,
    uint8_t state, TCReturn_t result)
{
	if (index >= KEBAB_TC_RECORDS) {
		return;
	}
	kebab_tc_records[index] = (struct kebab_tc_record){
		.module = module, .trust_cache = trust_cache, .type = type, .state = state, .result = result,
	};
}
#endif /* KEBAB */
'''

REPORT = r'''
#if defined(KEBAB)
/*
 * kebab 0071: console TRUST? (read-only). Each module's record, then the runtime's answers for each loaded
 * module's first and last cdhash and for an all-zero cdhash that no module holds.
 */
static int
kebab_tc_index(const TrustCache_t *trust_cache)
{
	for (uint32_t i = 0; i < KEBAB_TC_RECORDS; i++) {
		if (trust_cache != NULL && kebab_tc_records[i].trust_cache == trust_cache) {
			return (int)i;
		}
	}
	return -1;
}

static const char *
kebab_tc_type_name(TCType_t type)
{
	return type == kTCTypeStatic ? "static" : type == kTCTypeEngineering ? "engineering" : "other";
}

/* Appends "<kind> m<module> type <t> hash <h> flags 0x<f> category <c>", "<kind> absent" or "<kind> error <kr>". */
static void
kebab_tc_query(char *line, size_t size, const char *kind, TCQueryType_t query,
    const uint8_t cdhash[kTCEntryHashSize])
{
	char piece[128];
	TrustCacheQueryToken_t token = {0};
	kern_return_t kr = query_trust_cache(query, cdhash, &token);

	if (kr == KERN_NOT_FOUND) {
		snprintf(piece, sizeof(piece), "%s absent", kind);
	} else if (kr != KERN_SUCCESS) {
		snprintf(piece, sizeof(piece), "%s error %d", kind, kr);
	} else {
		TCType_t type = kTCTypeInvalid;
		uint8_t hash = 0, category = 0;
		uint64_t flags = 0;
		const bool got_type = amfi->TrustCache.queryGetTCType(&token, &type).error == kTCReturnSuccess;
		const bool got_hash = amfi->TrustCache.queryGetHashType(&token, &hash).error == kTCReturnSuccess;
		const bool got_flags = amfi->TrustCache.queryGetFlags(&token, &flags).error == kTCReturnSuccess;
		const bool got_category =
		    amfi->TrustCache.queryGetConstraintCategory(&token, &category).error == kTCReturnSuccess;
		snprintf(piece, sizeof(piece), "%s m%d type %s hash %d flags %s0x%llx category %d", kind,
		    kebab_tc_index(token.trustCache), got_type ? kebab_tc_type_name(type) : "-",
		    got_hash ? hash : -1, got_flags ? "" : "-", got_flags ? (unsigned long long)flags : 0ULL,
		    got_category ? category : -1);
	}
	strlcat(line, piece, size);
}

static void
kebab_tc_ask(const char *what, const uint8_t cdhash[kTCEntryHashSize])
{
	char line[320];
	char piece[8];

	strlcpy(line, "KEBAB TRUST: ", sizeof(line));
	strlcat(line, what, sizeof(line));
	strlcat(line, " ", sizeof(line));
	for (unsigned i = 0; i < kTCEntryHashSize; i++) {
		snprintf(piece, sizeof(piece), "%02x", cdhash[i]);
		strlcat(line, piece, sizeof(line));
	}
	strlcat(line, ": ", sizeof(line));
	kebab_tc_query(line, sizeof(line), "static", kTCQueryTypeStatic, cdhash);
	strlcat(line, "; ", sizeof(line));
	kebab_tc_query(line, sizeof(line), "all", kTCQueryTypeAll, cdhash);
	printf("%s\n", line);
}

void kebab_trust_report(void);         /* called by the console (kebab_usb.c) */

void
kebab_trust_report(void)
{
	static const uint8_t absent[kTCEntryHashSize] = {0};
	char what[48];

	if (trust_cache_rt == NULL || amfi == NULL) {
		printf("KEBAB TRUST: no trust cache runtime (AMFI or Image4 missing); nothing was loaded\n");
		return;
	}
	printf("KEBAB TRUST: report; AMFI trust cache interface %u; second static %d engineering %d; "
	    "modules %u%s\n", amfi->TrustCache.version, trust_cache_rt->allowSecondStaticTC,
	    trust_cache_rt->allowEngineeringTC, kebab_tc_count, kebab_tc_attempted ? "" : " (none attempted)");
	for (uint32_t i = 0; i < kebab_tc_count && i < KEBAB_TC_RECORDS; i++) {
		const struct kebab_tc_record *record = &kebab_tc_records[i];
		uint32_t version = 0, entries = 0;

		if (record->state == KEBAB_TC_FAILED) {
			printf("KEBAB TRUST: module %u %s failed (TCReturn 0x%02X | 0x%02X | %u)\n", i,
			    kebab_tc_type_name(record->type), record->result.component, record->result.error,
			    record->result.uniqueError);
			continue;
		} else if (record->state != KEBAB_TC_LOADED) {
			printf("KEBAB TRUST: module %u %s %s\n", i, kebab_tc_type_name(record->type),
			    record->state == KEBAB_TC_SKIPPED ? "skipped (engineering trust caches not allowed)" :
			    "not reached");
			continue;
		}
		/* Loaded, so the runtime checked its header and size: version, UUID, count, then 24-byte entries. */
		memcpy(&version, (const void *)record->module, sizeof(version));
		memcpy(&entries, (const void *)(record->module + 20), sizeof(entries));
		printf("KEBAB TRUST: module %u %s loaded; version %u entries %u\n", i,
		    kebab_tc_type_name(record->type), version, entries);
		if (entries == 0) {
			continue;
		}
		snprintf(what, sizeof(what), "module %u entry 0", i);
		kebab_tc_ask(what, (const uint8_t *)record->module + 24);
		if (entries > 1) {
			snprintf(what, sizeof(what), "module %u entry %u", i, entries - 1);
			kebab_tc_ask(what, (const uint8_t *)record->module + 24 + 24 * (size_t)(entries - 1));
		}
	}
	if (kebab_tc_count > KEBAB_TC_RECORDS) {
		printf("KEBAB TRUST: modules past the first %u are not recorded\n", KEBAB_TC_RECORDS);
	}
	kebab_tc_ask("control", absent);
	printf("KEBAB TRUST: end\n");
}
#endif /* KEBAB */
'''

EDITS = {
    TRUSTCACHE: [
        ('''#if CONFIG_SECOND_STATIC_TRUST_CACHE
SECURITY_READ_ONLY_LATE(TrustCache_t) trust_cache_static1 = {0};
#endif
''', '''#if CONFIG_SECOND_STATIC_TRUST_CACHE
SECURITY_READ_ONLY_LATE(TrustCache_t) trust_cache_static1 = {0};
#endif
''' + RECORDS),
        ('''	printf("attempting to load %u external trust cache modules\\n", tc_offsets->num_caches);
''', '''	printf("attempting to load %u external trust cache modules\\n", tc_offsets->num_caches);
#if defined(KEBAB)
	kebab_tc_attempted = true;
	kebab_tc_count = tc_offsets->num_caches;
#endif
'''),
        ('''				printf("skipping engineering trust cache module: %u\\n", i);
				continue;
''', '''				printf("skipping engineering trust cache module: %u\\n", i);
#if defined(KEBAB)
				kebab_tc_note(i, tc_module, NULL, tc_type, KEBAB_TC_SKIPPED, tc_ret);
#endif
				continue;
'''),
        ('''			printf("unable to load trust cache module: %u (TCReturn: 0x%02X | 0x%02X | %u)\\n",
			    i, tc_ret.component, tc_ret.error, tc_ret.uniqueError);
''', '''			printf("unable to load trust cache module: %u (TCReturn: 0x%02X | 0x%02X | %u)\\n",
			    i, tc_ret.component, tc_ret.error, tc_ret.uniqueError);
#if defined(KEBAB)
			kebab_tc_note(i, tc_module, NULL, tc_type, KEBAB_TC_FAILED, tc_ret);
#endif
'''),
        ('''		printf("loaded external trust cache module: %u\\n", i);
''', '''		printf("loaded external trust cache module: %u\\n", i);
#if defined(KEBAB)
		kebab_tc_note(i, tc_module, trust_cache, tc_type, KEBAB_TC_LOADED, tc_ret);
#endif
'''),
    ],
    USB: [
        ('''extern void kebab_gpu_surface_test(void);        /* kebab 0070 */
''', '''extern void kebab_gpu_surface_test(void);        /* kebab 0070 */
#define UD_TRUST_REPORT 127u       /* kebab 0071 */
extern void kebab_trust_report(void);            /* kebab 0071 */
'''),
        ('''		if (ud_command_seen(buf, received, "GPUSURF\\n", sizeof("GPUSURF\\n") - 1)) {
			return UD_GPU_SURF;           /* kebab 0070 */
		}
''', '''		if (ud_command_seen(buf, received, "GPUSURF\\n", sizeof("GPUSURF\\n") - 1)) {
			return UD_GPU_SURF;           /* kebab 0070 */
		}
		if (ud_command_seen(buf, received, "TRUST?\\n", sizeof("TRUST?\\n") - 1)) {
			return UD_TRUST_REPORT;       /* kebab 0071 */
		}
'''),
        ('''	} else if (command == UD_GPU_ACCEL_REPORT) {    /* kebab 0068: read-only, no GPU access */
		kebab_gpu_accel_report();
''', '''	} else if (command == UD_GPU_ACCEL_REPORT) {    /* kebab 0068: read-only, no GPU access */
		kebab_gpu_accel_report();
	} else if (command == UD_TRUST_REPORT) {        /* kebab 0071: read-only, no GPU access */
		kebab_trust_report();
'''),
    ],
}

TAIL = '''	return KERN_SUCCESS;
}
'''


def main():
    tree = Path(sys.argv[1])
    texts = {}
    for name, edits in EDITS.items():
        text = (tree / name).read_text()
        if 'kebab 0071' in text:
            raise SystemExit(f'{name}: already patched')
        for old, repl in edits:
            if text.count(old) != 1:
                raise SystemExit(f'{name}: expected exactly one copy of:\n{old}')
            text = text.replace(old, repl)
        texts[name] = text
    if not texts[TRUSTCACHE].endswith(TAIL):
        raise SystemExit(f'{TRUSTCACHE}: does not end with static_trust_cache_capabilities()')
    texts[TRUSTCACHE] += REPORT
    for name, text in texts.items():
        (tree / name).write_text(text)
        print('patched', tree / name)


if __name__ == '__main__':
    main()
