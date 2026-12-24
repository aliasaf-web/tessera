#ifndef TESSERA_COMMAND_FOUND_H
#define TESSERA_COMMAND_FOUND_H

/* Whether a command set for a shortcut names a program that can be run, so
 * that pressing the key can say what is missing instead of doing nothing.
 * Include after _POSIX_C_SOURCE is defined. */
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static inline bool program_at(const char *path) {
	struct stat st;
	return stat(path, &st) == 0 && S_ISREG(st.st_mode) && access(path, X_OK) == 0;
}

/* `path` is a PATH-style list. Only a plain program name or a full path at the
 * start of the command is judged; anything the shell would rewrite first
 * (quotes, variables, "~" and so on) counts as found and is left to the shell. */
static inline bool command_found(const char *cmd, const char *path) {
	if (cmd == NULL) {
		return false;
	}
	while (*cmd == ' ' || *cmd == '\t') {
		cmd++;
	}
	size_t len = strcspn(cmd, " \t");
	if (len == 0) {
		return false;
	}
	if (strcspn(cmd, "\"'`$~=;&|<>()*?[{\\") < len) {
		return true;
	}
	char file[4096];
	if (memchr(cmd, '/', len) != NULL) {
		int n = snprintf(file, sizeof(file), "%.*s", (int)len, cmd);
		return n < 0 || (size_t)n >= sizeof(file) || program_at(file);
	}
	while (path != NULL && *path != '\0') {
		size_t dir = strcspn(path, ":");
		int n = snprintf(file, sizeof(file), "%.*s/%.*s", (int)dir, path, (int)len, cmd);
		if (dir > 0 && n > 0 && (size_t)n < sizeof(file) && program_at(file)) {
			return true;
		}
		path += dir + (path[dir] == ':');
	}
	return false;
}

#endif
