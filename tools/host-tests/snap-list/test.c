/*
 * kebab 0103 to 0107 host test: kebab_snap_list(), kebab_snap_move(), kebab_snap_get(), kebab_pb_move() and
 * kebab_poster_move() as cut from the patched kebab_log_pull.c (snap.inc; pb.inc; poster.inc; the sending helpers sent.inc
 * and file_read() fileread.inc; get.inc), over SNAP_TREE.
 *   test                   SNAPLS
 *   test aside|back TEXT   SNAPASIDE or SNAPBACK: TEXT is what follows the command in the console's buffer, copied
 *                          to a buffer of exactly its length (no NUL after it), then the move
 *   test move              the move, nothing asked
 *   test twice TEXT        SNAPASIDE TEXT, then the move again, nothing asked
 *   test get TEXT          SNAPGET TEXT
 *   test getnone           SNAPGET, nothing asked
 *   test gettwice TEXT     SNAPGET TEXT, then SNAPGET again, nothing asked
 *   test getstale TEXT     SNAPGET TEXT; then SNAPASIDE's arming alone, then SNAPGET (nothing asked of it)
 *   test getmove TEXT      SNAPGET TEXT, then a move with nothing armed for it
 *   test pbaside|pbback    PBASIDE or PBBACK
 *   test pbmove            PaperBoardUI's move, nothing asked
 *   test pbtwice           PBASIDE, then its move again, nothing asked
 *   test pbcross           PBASIDE's arming, then SNAPASIDE's move (nothing asked of it), then PBASIDE's
 *   test snapcross TEXT    SNAPASIDE TEXT's arming, then PaperBoardUI's move (nothing asked of it), then SNAPASIDE's
 *   test posteraside|posterback TEXT   POSTERASIDE or POSTERBACK, TEXT as for aside
 *   test postermove        the poster's move, nothing asked
 *   test postertwice TEXT  POSTERASIDE TEXT, then its move again, nothing asked
 *   test postercross TEXT  POSTERASIDE TEXT's arming, then SNAPASIDE's and PaperBoardUI's moves (nothing asked of them),
 *                          then the poster's
 *   test crossposter TEXT  SNAPASIDE TEXT's and PBASIDE's arming, then the poster's move (nothing asked of it), then
 *                          SNAPASIDE's and PaperBoardUI's
 */
#include <stdarg.h>
#include <stdlib.h>
#include "kshim.h"

#define dirent          kebab_dirent
#define DIRBUF          8192u
#define DIRENT_MIN      ((uint32_t)offsetof(struct dirent, d_name))
#define LINE_BYTES      96u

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
#include "pb.inc"
#include "poster.inc"
#include "sent.inc"
#include "fileread.inc"
#include "get.inc"

/* the console's buffer: the text, and nothing after it */
static void
arm(bool back, const char *text)
{
	size_t length = strlen(text);
	char *buf = malloc(length > 0 ? length : 1);

	memcpy(buf, text, length);
	kebab_snap_move_arm(back, buf, (uint32_t)length);
	free(buf);
}

static void
arm_get(const char *text)
{
	size_t length = strlen(text);
	char *buf = malloc(length > 0 ? length : 1);

	memcpy(buf, text, length);
	kebab_snap_get_arm(buf, (uint32_t)length);
	free(buf);
}

static void
arm_poster(bool back, const char *text)
{
	size_t length = strlen(text);
	char *buf = malloc(length > 0 ? length : 1);

	memcpy(buf, text, length);
	kebab_poster_move_arm(back, buf, (uint32_t)length);
	free(buf);
}

int
main(int argc, char **argv)
{
	if (argc == 1) {
		kebab_snap_list();
	} else if (argc == 3 && (strcmp(argv[1], "aside") == 0 || strcmp(argv[1], "back") == 0)) {
		arm(argv[1][0] == 'b', argv[2]);
		kebab_snap_move();
	} else if (argc == 2 && strcmp(argv[1], "move") == 0) {
		kebab_snap_move();
	} else if (argc == 3 && strcmp(argv[1], "twice") == 0) {
		arm(false, argv[2]);
		kebab_snap_move();
		kebab_snap_move();
	} else if (argc == 3 && strcmp(argv[1], "get") == 0) {
		arm_get(argv[2]);
		kebab_snap_get();
	} else if (argc == 2 && strcmp(argv[1], "getnone") == 0) {
		kebab_snap_get();
	} else if (argc == 3 && strcmp(argv[1], "gettwice") == 0) {
		arm_get(argv[2]);
		kebab_snap_get();
		kebab_snap_get();
	} else if (argc == 3 && strcmp(argv[1], "getmove") == 0) {
		arm_get(argv[2]);
		kebab_snap_get();
		kebab_snap_move();
	} else if (argc == 3 && strcmp(argv[1], "getstale") == 0) {
		arm_get(argv[2]);
		kebab_snap_get();
		arm(false, argv[2]);
		kebab_snap_get();
	} else if (argc == 2 && (strcmp(argv[1], "pbaside") == 0 || strcmp(argv[1], "pbback") == 0)) {
		kebab_pb_move_arm(argv[1][2] == 'b');
		kebab_pb_move();
	} else if (argc == 2 && strcmp(argv[1], "pbmove") == 0) {
		kebab_pb_move();
	} else if (argc == 2 && strcmp(argv[1], "pbtwice") == 0) {
		kebab_pb_move_arm(false);
		kebab_pb_move();
		kebab_pb_move();
	} else if (argc == 2 && strcmp(argv[1], "pbcross") == 0) {
		kebab_pb_move_arm(false);
		kebab_snap_move();
		kebab_pb_move();
	} else if (argc == 3 && strcmp(argv[1], "snapcross") == 0) {
		arm(false, argv[2]);
		kebab_pb_move();
		kebab_snap_move();
	} else if (argc == 3 && (strcmp(argv[1], "posteraside") == 0 || strcmp(argv[1], "posterback") == 0)) {
		arm_poster(argv[1][6] == 'b', argv[2]);
		kebab_poster_move();
	} else if (argc == 2 && strcmp(argv[1], "postermove") == 0) {
		kebab_poster_move();
	} else if (argc == 3 && strcmp(argv[1], "postertwice") == 0) {
		arm_poster(false, argv[2]);
		kebab_poster_move();
		kebab_poster_move();
	} else if (argc == 3 && strcmp(argv[1], "postercross") == 0) {
		arm_poster(false, argv[2]);
		kebab_snap_move();
		kebab_pb_move();
		kebab_poster_move();
	} else if (argc == 3 && strcmp(argv[1], "crossposter") == 0) {
		arm(false, argv[2]);
		kebab_pb_move_arm(false);
		kebab_poster_move();
		kebab_snap_move();
		kebab_pb_move();
	} else {
		fprintf(stderr, "usage: test [aside|back|twice|get|gettwice|getstale|getmove|snapcross TEXT | move | getnone |\n"
		    "            pbaside | pbback | pbmove | pbtwice | pbcross |\n"
		    "            posteraside|posterback|postertwice|postercross|crossposter TEXT | postermove]\n");
		return 2;
	}
	fflush(stdout);
	if (shim_vnodes() != 0 || shim_opens() != 0 || shim_allocs() != 0) {
		fprintf(stderr, "left behind: %d vnodes, %d opens, %ld allocations\n", shim_vnodes(), shim_opens(),
		    shim_allocs());
		return 1;
	}
	return 0;
}
