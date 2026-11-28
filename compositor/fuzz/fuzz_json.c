/* Fuzzes json_escape, which every word the desktop says to the shell goes
 * through. The output is checked for the two things a caller relies on: it
 * ends in a NUL, and it stays inside the buffer whatever the input was.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "json.h"

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
	/* json_escape takes a C string, so the input gets a NUL, and an
	 * embedded NUL is simply where the string ends - which is what a
	 * window title with a NUL in it would do too. */
	char *in = malloc(size + 1);
	if (in == NULL) {
		return 0;
	}
	if (size > 0) {
		memcpy(in, data, size);
	}
	in[size] = '\0';

	char out[256];
	memset(out, 'X', sizeof(out));
	json_escape(out, sizeof(out), in);

	size_t length = strnlen(out, sizeof(out));
	/* Not a crash, but the same kind of bug: the caller would read past the
	 * end of a buffer that was never terminated. */
	if (length == sizeof(out)) {
		abort();
	}
	free(in);
	return 0;
}
