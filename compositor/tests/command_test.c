/* Checks which shortcut commands count as installed. */
#define _POSIX_C_SOURCE 200809L
#include "../src/command_found.h"

static const struct {
	const char *cmd;
	bool found;
} cases[] = {
	{ "sh", true },
	{ "  sh -c true", true },
	{ "/bin/sh", true },
	{ "no-such-program-here", false },
	{ "no-such-program-here --new-window", false },
	{ "/no/such/program", false },
	{ "/bin", false },        /* a folder is not a program */
	{ "", false },
	{ "   ", false },
	{ "MOZ=1 firefox", true },    /* left to the shell */
	{ "\"/opt/My App/run\"", true },
	{ "~/bin/browser", true },
};

int main(void) {
	int failures = 0;
	for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
		if (command_found(cases[i].cmd, "/no/such/folder:/usr/bin:/bin") != cases[i].found) {
			fprintf(stderr, "FAIL: \"%s\" should be %s\n", cases[i].cmd,
				cases[i].found ? "found" : "missing");
			failures++;
		}
	}
	/* A path too long to check is not one that can be run. */
	char long_path[5000];
	memset(long_path, 'a', sizeof(long_path) - 1);
	long_path[0] = '/';
	long_path[sizeof(long_path) - 1] = '\0';
	if (command_found(long_path, "/bin")) {
		fprintf(stderr, "FAIL: an overlong path should be missing\n");
		failures++;
	}
	return failures > 0;
}
