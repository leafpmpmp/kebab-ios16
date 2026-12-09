#!/usr/bin/env python3
"""Console command SHARINGD?: thread snapshots of sharingd (kebab 0046, on top of 0045).

When Settings needs a Wi-Fi password, WiFiKit first asks +[SFPasswordSharingService
passwordSharingAvailability] whether a nearby Apple device could share it. That sends the question
to sharingd and waits on a semaphore for 10 s on Settings' main thread. sharingd's handler
(-[SDXPCConnection wifiPasswordSharingAvailabilityWithCompletion:]) answers at once from a cached
value, yet no answer comes: the password prompt is 10 s late every time, and sharingd logs nothing
after its first 16 s. sharingd is alive (the same pid since boot).

The WEBKIT? report of 0018 (bsd/dev/kebab_task_report.c) gets a name filter, and SHARINGD? runs it for
the process named "sharingd": every thread's state, CPU time, kernel wait and frames, and for a
thread waiting in a system call its user frames and the Mach port it waits on, with that port's
owner and launchd service. Read-only; no thread is suspended. WEBKIT? prints as before.
Console: UD_SHARINGD_REPORT 109, "SHARINGD?".

usage: patch-kebab-sharingd-report.py XNU_TREE
"""
import sys
from pathlib import Path

REPORT_EDITS = [
    (''' * (2026-12-08): pages arrive over Wi-Fi but Safari freezes, even on a page of plain HTML.
 */
''', ''' * (2026-12-08): pages arrive over Wi-Fi but Safari freezes, even on a page of plain HTML.
 *
 * kebab 0046: SHARINGD?, the same report for sharingd, which never answers Settings' question
 * whether a nearby device could share a Wi-Fi password (Settings waits 10 s for it).
 */
'''),
    ('''struct wk_selection {
	unsigned scanned, count;
''', '''struct wk_selection {
	bool (*wanted)(const char *name);   /* kebab 0046 */
	unsigned scanned, count;
'''),
    ('''	if (wk_wanted(name) && selection->count < WK_MOST) {
''', '''	if (selection->wanted(name) && selection->count < WK_MOST) {
'''),
    ('''void kebab_webkit_report(void);
void
kebab_webkit_report(void)
{
	static struct wk_selection selection;   /* (the console's thread only) */
	char label[24];

	if (ml_at_interrupt_context() || get_preemption_level() != 0 || !ml_get_interrupts_enabled()) {
		return;
	}
	bzero(&selection, sizeof(selection));
	proc_iterate(PROC_ALLPROCLIST | PROC_NOWAITTRANS, wk_select, &selection, NULL, NULL);
	printf("KEBAB WEBKIT: %u processes of Safari's (of %u scanned)\\n", selection.count, selection.scanned);
	for (unsigned i = 0; i < selection.count; i++) {
		printf("KEBAB WEBKIT: pid %d uid %u %s\\n", selection.found[i].pid, selection.found[i].uid, selection.found[i].name);
	}
	kebab_usb_log_flush();
	for (unsigned i = 0; i < selection.count; i++) {
		snprintf(label, sizeof(label), "WK-%d", selection.found[i].pid);
		kebab_named_task_report(selection.found[i].task, label);
		task_deallocate(selection.found[i].task);
		kebab_usb_log_flush();
	}
	printf("KEBAB WEBKIT: end\\n");
	kebab_usb_log_flush();
}
''', '''static bool
sd_wanted(const char *name)   /* kebab 0046 */
{
	return strcmp(name, "sharingd") == 0;
}

/* kebab 0046: one body for WEBKIT? and SHARINGD?; the names are fixed here, never taken from USB */
static void
task_report_run(bool (*wanted)(const char *), const char *title, const char *what, const char *prefix)
{
	static struct wk_selection selection;   /* (the console's thread only) */
	char label[24];

	if (ml_at_interrupt_context() || get_preemption_level() != 0 || !ml_get_interrupts_enabled()) {
		return;
	}
	bzero(&selection, sizeof(selection));
	selection.wanted = wanted;
	proc_iterate(PROC_ALLPROCLIST | PROC_NOWAITTRANS, wk_select, &selection, NULL, NULL);
	printf("KEBAB %s: %u %s (of %u scanned)\\n", title, selection.count, what, selection.scanned);
	for (unsigned i = 0; i < selection.count; i++) {
		printf("KEBAB %s: pid %d uid %u %s\\n", title, selection.found[i].pid, selection.found[i].uid, selection.found[i].name);
	}
	kebab_usb_log_flush();
	for (unsigned i = 0; i < selection.count; i++) {
		snprintf(label, sizeof(label), "%s-%d", prefix, selection.found[i].pid);
		kebab_named_task_report(selection.found[i].task, label);
		task_deallocate(selection.found[i].task);
		kebab_usb_log_flush();
	}
	printf("KEBAB %s: end\\n", title);
	kebab_usb_log_flush();
}

void kebab_webkit_report(void);
void
kebab_webkit_report(void)
{
	task_report_run(wk_wanted, "WEBKIT", "processes of Safari's", "WK");
}

void kebab_sharingd_report(void);   /* kebab 0046 */
void
kebab_sharingd_report(void)
{
	task_report_run(sd_wanted, "SHARINGD", "processes", "SD");
}
'''),
]

USB_EDITS = [
    ('#define UD_LOG_GET 108u      /* kebab 0042 */\n',
     '#define UD_LOG_GET 108u      /* kebab 0042 */\n#define UD_SHARINGD_REPORT 109u   /* kebab 0046 */\n'),
    ('extern void kebab_log_get(void);      /* kebab 0042 */\n',
     'extern void kebab_log_get(void);      /* kebab 0042 */\nextern void kebab_sharingd_report(void);   /* kebab 0046 */\n'),
    ('''		if (ud_command_seen(buf, received, "LOGLS\\n", sizeof("LOGLS\\n") - 1)) {
			return UD_LOG_LIST;           /* kebab 0042 */
		}
''', '''		if (ud_command_seen(buf, received, "LOGLS\\n", sizeof("LOGLS\\n") - 1)) {
			return UD_LOG_LIST;           /* kebab 0042 */
		}
		if (ud_command_seen(buf, received, "SHARINGD?\\n", sizeof("SHARINGD?\\n") - 1)) {
			return UD_SHARINGD_REPORT;    /* kebab 0046 */
		}
'''),
    ('''	} else if (command == UD_LOG_GET) {      /* kebab 0042 */
		kebab_log_get();
		kebab_usb_log_flush();
''', '''	} else if (command == UD_LOG_GET) {      /* kebab 0042 */
		kebab_log_get();
		kebab_usb_log_flush();
	} else if (command == UD_SHARINGD_REPORT) {   /* kebab 0046 */
		kebab_sharingd_report();
'''),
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
    if 'kebab_sharingd_report' in (tree / 'bsd/dev/kebab_usb.c').read_text():
        raise SystemExit('already patched')
    patch(tree / 'bsd/dev/kebab_task_report.c', REPORT_EDITS)
    patch(tree / 'bsd/dev/kebab_usb.c', USB_EDITS)


if __name__ == '__main__':
    main()
