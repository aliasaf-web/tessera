#include <string.h>

#include "ipc_line.h"

enum ipc_line_result ipc_line_next(const char *buf, size_t len,
		struct ipc_line_split *split, char *out, size_t out_size,
		size_t *consumed) {
	/* Checked before anything is written through it: cppcheck is right that the
	 * other order dereferences a pointer before asking whether it is one. */
	if (consumed == NULL) {
		return IPC_LINE_NONE;
	}
	*consumed = 0;
	if (buf == NULL || split == NULL) {
		return IPC_LINE_NONE;
	}

	const char *nl = memchr(buf, '\n', len);
	if (nl == NULL) {
		/* No end yet. Inside a refused request the bytes so far are still
		 * the tail of it, so they can go; otherwise they are half a request
		 * and have to stay. */
		if (split->discarding) {
			*consumed = len;
		}
		return IPC_LINE_NONE;
	}

	size_t line_len = (size_t)(nl - buf);
	*consumed = line_len + 1;
	if (line_len > 0 && buf[line_len - 1] == '\r') {
		line_len--;
	}

	if (split->discarding) {
		split->discarding = false;
		return IPC_LINE_DISCARDED;
	}
	if (line_len == 0) {
		return IPC_LINE_EMPTY;
	}
	if (out == NULL || out_size == 0 || line_len >= out_size) {
		/* The whole line arrived and none of it fits: refuse it, and only it.
		 * A line too long to arrive at all is the caller's buffer filling
		 * without a newline, and that is what sets `discarding`. */
		return IPC_LINE_TOO_LONG;
	}
	memcpy(out, buf, line_len);
	out[line_len] = '\0';
	return IPC_LINE_READY;
}
