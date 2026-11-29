#ifndef TESSERA_IPC_LINE_H
#define TESSERA_IPC_LINE_H

#include <stdbool.h>
#include <stddef.h>

/* Cutting requests out of the bytes the control socket has received.
 *
 * These rules lived inside the reader in `ipc.c`, where the only way to try
 * them was to open a socket and speak carefully. They are the code a program of
 * the person's runs by talking to the socket, so they are the code most worth
 * feeding junk - and they cannot be fed junk while they are tangled up with the
 * event loop. Here they are a function of a buffer and a state.
 *
 * The rules, unchanged:
 *
 * - a request ends at '\n'; a '\r' just before it is part of the ending, not
 *   part of the request, so a client that says CRLF is understood;
 * - a line with nothing in it is not a request;
 * - a request too long to keep is refused once, and the rest of it - up to the
 *   next '\n' - is thrown away rather than read as a request of its own.
 */

enum ipc_line_result {
	IPC_LINE_NONE = 0,     /* no '\n' yet and nothing to throw away */
	IPC_LINE_READY = 1,    /* `out` holds one request, NUL-terminated */
	IPC_LINE_EMPTY = 2,    /* a complete line that says nothing */
	IPC_LINE_DISCARDED = 3,/* the tail of a request that was already refused */
	IPC_LINE_TOO_LONG = 4, /* a line longer than `out` can hold */
};

struct ipc_line_split {
	bool discarding; /* inside the tail of a request that was too long */
};

/* Take the next line out of buf[0..len).
 *
 * `*consumed` is always set to the number of bytes to drop from the front of
 * the buffer. It is 0 only when there is nothing to drop, which is the caller's
 * signal that it should read more before asking again.
 *
 * `out` is written only for IPC_LINE_READY, and is always NUL-terminated.
 */
enum ipc_line_result ipc_line_next(const char *buf, size_t len,
		struct ipc_line_split *split, char *out, size_t out_size,
		size_t *consumed);

#endif
