/* Fuzzes the socket's line splitter: the code that decides where one request
 * ends and the next begins.
 *
 * Everything a program of the person's can do to the desktop arrives through
 * it, so the interesting inputs are the ones nobody types: a line that never
 * ends, an ending split across two reads, CRLF, a request refused for its
 * length followed by a real one, and a buffer of nothing but newlines.
 *
 * Two passes, one with room for any line and one with a buffer too small for
 * most of them, because the refusal path is a path of its own.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "ipc_line.h"

/* The exported signature is this one; the checking signature is here. */
int tessera_fuzz_ipc(const uint8_t *data, size_t size);

static void drain(const char *buf, size_t len, bool discarding, size_t out_size) {
	struct ipc_line_split split = { discarding };
	char out[1024];
	while (len > 0) {
		size_t consumed = 0;
		enum ipc_line_result result = ipc_line_next(buf, len, &split, out,
				out_size > sizeof(out) ? sizeof(out) : out_size, &consumed);
		if (consumed > len) {
			/* The splitter took more than it was given: that is the bug this
			 * harness exists to find, so it is not swallowed. */
			abort();
		}
		if (result == IPC_LINE_READY && strlen(out) >= out_size) {
			abort();
		}
		if (consumed == 0) {
			/* Nothing to drop means the rest is half a request. */
			break;
		}
		buf += consumed;
		len -= consumed;
	}
}

int tessera_fuzz_ipc(const uint8_t *data, size_t size) {
	if (size == 0) {
		return 0;
	}
	/* The first byte decides whether the reader is already inside a refused
	 * request, and the rest is what arrived on the socket. */
	bool discarding = (data[0] & 1) != 0;
	const char *buf = (const char *)data + 1;
	size_t len = size - 1;
	drain(buf, len, discarding, 1024);
	drain(buf, len, discarding, 8);
	return 0;
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
	return tessera_fuzz_ipc(data, size);
}
