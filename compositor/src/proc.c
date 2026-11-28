#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "proc.h"

/* A process cannot choose who forked it, so the parent is worth reading when
 * the question is "did the desktop ask for this, or a program in the session".
 * getppid() is 1 when the parent has already gone, which reads as a different
 * executable and is refused - the right answer, since there is then no desktop
 * waiting for the result.
 *
 * This is defence in depth, not a vault door: a program running as the same
 * user can copy the binary and fork the helper from the copy, which looks
 * the same. The real brute-force defence is the compositor's 2-to-60-second
 * backoff plus PAM's own delay (see lock.c and data/pam-tessera). The extra
 * TESSERA_PID check below raises the bar a little: the helper must also be
 * a child of the desktop that set the variable. See SECURITY.md. */
bool proc_parent_is_self(void) {
	char self[4096], parent[4096];
	ssize_t n = readlink("/proc/self/exe", self, sizeof(self) - 1);
	if (n <= 0) {
		return false;
	}
	self[n] = '\0';
	char link[64];
	snprintf(link, sizeof(link), "/proc/%d/exe", (int)getppid());
	ssize_t m = readlink(link, parent, sizeof(parent) - 1);
	if (m <= 0) {
		return false;
	}
	parent[m] = '\0';
	if (strcmp(self, parent) != 0) {
		return false;
	}
	/* The desktop sets TESSERA_PID to its own pid before it forks the
	 * helper, so the helper must be a child of that pid when the
	 * variable is present. Without it (a unit test, a manual run) the
	 * executable check above is all there is. */
	const char *pid_env = getenv("TESSERA_PID");
	if (pid_env != NULL && pid_env[0] != '\0') {
		char want[32];
		snprintf(want, sizeof(want), "%d", (int)getppid());
		if (strcmp(pid_env, want) != 0) {
			return false;
		}
	}
	return true;
}
