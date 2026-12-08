/*
 * bsd/dev/kebab_task_report.c -- kebab 0018: what Safari's processes are doing.
 *
 * Console command WEBKIT?: for each process whose name starts with "com.apple.WebKit" (WebContent,
 * Networking, GPU) or is MobileSafari or com.apple.Safari.*, the kernel's existing thread snapshot
 * (osfmk/kern/kebab_bootdiag.c, kebab_task_threads_report via kebab_named_task_report): every
 * thread's state, CPU time, the kernel wait and its frames, and for a thread waiting in a system
 * call the user frames and the Mach port it waits on. Read-only; no thread is suspended. Run 20
 * (2026-12-08): pages arrive over Wi-Fi but Safari freezes, even on a page of plain HTML.
 */
#if defined(KEBAB)
#include <kern/task.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <sys/proc.h>
#include <sys/proc_internal.h>
#include <sys/systm.h>

extern void kebab_named_task_report(task_t task, const char *label);
extern void kebab_usb_log_flush(void);
extern boolean_t ml_at_interrupt_context(void);
extern boolean_t ml_get_interrupts_enabled(void);
extern int get_preemption_level(void);

#define WK_MOST 10

struct wk_selection {
	unsigned scanned, count;
	struct {
		task_t task;
		int pid;
		unsigned uid;
		char name[sizeof(proc_name_t)];
	} found[WK_MOST];
};

static bool
wk_wanted(const char *name)
{
	return strncmp(name, "com.apple.WebKit", 16) == 0 || strcmp(name, "MobileSafari") == 0 ||
	       strncmp(name, "com.apple.Safari", 16) == 0;
}

static int
wk_select(proc_t process, void *argument)
{
	struct wk_selection *selection = argument;
	char name[sizeof(proc_name_t)] = {};

	selection->scanned++;
	proc_lock(process);
	strlcpy(name, proc_best_name(process), sizeof(name));
	proc_unlock(process);
	if (wk_wanted(name) && selection->count < WK_MOST) {
		task_t task = proc_task(process);

		if (task != TASK_NULL) {
			task_reference(task);
			selection->found[selection->count].task = task;
			selection->found[selection->count].pid = proc_pid(process);
			selection->found[selection->count].uid = proc_getuid(process);
			strlcpy(selection->found[selection->count].name, name, sizeof(selection->found[0].name));
			selection->count++;
		}
	}
	return selection->scanned >= 1024 ? PROC_RETURNED_DONE : PROC_RETURNED;
}

void kebab_webkit_report(void);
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
	printf("KEBAB WEBKIT: %u processes of Safari's (of %u scanned)\n", selection.count, selection.scanned);
	for (unsigned i = 0; i < selection.count; i++) {
		printf("KEBAB WEBKIT: pid %d uid %u %s\n", selection.found[i].pid, selection.found[i].uid, selection.found[i].name);
	}
	kebab_usb_log_flush();
	for (unsigned i = 0; i < selection.count; i++) {
		snprintf(label, sizeof(label), "WK-%d", selection.found[i].pid);
		kebab_named_task_report(selection.found[i].task, label);
		task_deallocate(selection.found[i].task);
		kebab_usb_log_flush();
	}
	printf("KEBAB WEBKIT: end\n");
	kebab_usb_log_flush();
}
#endif /* KEBAB */
