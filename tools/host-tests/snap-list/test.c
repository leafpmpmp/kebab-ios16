/* kebab 0103 host test: kebab_snap_list() as cut from the patched kebab_log_pull.c (snap.inc), over SNAP_TREE. */
#include <stdarg.h>
#include <stdlib.h>
#include "kshim.h"

#define dirent          kebab_dirent
#define DIRBUF          8192u
#define DIRENT_MIN      ((uint32_t)offsetof(struct dirent, d_name))

/* kebab_log_pull.c's say(): a line of at most 319 characters */
static void
say(const char *format, ...)
{
	char text[320];
	va_list ap;
	int length;

	va_start(ap, format);
	length = vsnprintf(text, sizeof(text), format, ap);
	va_end(ap);
	if (length > 0) {
		fwrite(text, 1, (size_t)length < sizeof(text) ? (size_t)length : sizeof(text) - 1, stdout);
	}
}

#include "snap.inc"

int
main(void)
{
	kebab_snap_list();
	fflush(stdout);
	if (shim_vnodes() != 0 || shim_opens() != 0 || shim_allocs() != 0) {
		fprintf(stderr, "left behind: %d vnodes, %d opens, %ld allocations\n", shim_vnodes(), shim_opens(),
		    shim_allocs());
		return 1;
	}
	return 0;
}
