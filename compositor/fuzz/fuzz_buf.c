/* Fuzzes the buffer builder: the length it hands back is passed straight in
 * on the next call, which is exactly the shape of the bug it exists to stop.
 * The input is a script of appends - two bytes per piece, one for the length
 * and one for the characters - so libFuzzer explores short buffers, full ones
 * and the ones that only just fit.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "buf.h"

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
	char buf[64];
	size_t len = 0;
	/* Starting the buffer as empty text keeps the first check below honest
	 * even when the input is too short for a single piece. */
	buf[0] = '\0';
	for (size_t i = 0; i + 1 < size; i += 2) {
		static const char filler[] = "abcdefghijklmnopqrstuvwxyz0123456789";
		char piece[32];
		size_t want = (size_t)(data[i] % 31);
		for (size_t j = 0; j < want; j++) {
			piece[j] = filler[(data[i + 1] + j) % (sizeof(filler) - 1)];
		}
		piece[want] = '\0';
		/* Both ways in: the careful caller that asks first, and the one
		 * that appends whatever it has. */
		if (buf_fits(sizeof(buf), len, want)) {
			len = buf_append(buf, sizeof(buf), len, "%s", piece);
		} else {
			len = buf_append(buf, sizeof(buf), len, "%8s", piece);
		}
		/* Whatever happened, the buffer is still a C string that ends
		 * inside itself, and the length handed back is still a length it
		 * could have. */
		if (len > sizeof(buf) - 1 || strnlen(buf, sizeof(buf)) >= sizeof(buf) ||
				strnlen(buf, sizeof(buf)) != len) {
			abort();
		}
	}
	return 0;
}
