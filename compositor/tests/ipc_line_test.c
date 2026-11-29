/* The socket's line splitter, tried on the cases a client can send.
 *
 * A fuzzer finds what nobody thought of; this says what the rules are, so that
 * a later edit that changes one has to argue with a failing test rather than
 * quietly changing what a request means. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ipc_line.h"

static int failures;

static void check(const char *what, int got, int want) {
	if (got != want) {
		fprintf(stderr, "%s: got %d, wanted %d\n", what, got, want);
		failures++;
	}
}

int main(void) {
	struct ipc_line_split split = { false };
	char out[64];
	size_t used = 0;

	/* A request and its newline. */
	check("plain line", ipc_line_next("state\n", 6, &split, out, sizeof(out), &used),
			IPC_LINE_READY);
	check("plain line text", strcmp(out, "state") == 0, 1);
	check("plain line consumed", (int)used, 6);

	/* CRLF is a line ending, not two characters of the request. */
	split = (struct ipc_line_split){ false };
	check("crlf", ipc_line_next("lock\r\n", 6, &split, out, sizeof(out), &used),
			IPC_LINE_READY);
	check("crlf text", strcmp(out, "lock") == 0, 1);
	check("crlf consumed", (int)used, 6);

	/* Half a request is not a request. */
	split = (struct ipc_line_split){ false };
	check("no newline", ipc_line_next("sta", 3, &split, out, sizeof(out), &used),
			IPC_LINE_NONE);
	check("no newline consumed", (int)used, 0);

	/* An empty line says nothing, and the CRLF-only line likewise. */
	split = (struct ipc_line_split){ false };
	check("empty line", ipc_line_next("\n", 1, &split, out, sizeof(out), &used),
			IPC_LINE_EMPTY);
	check("empty line consumed", (int)used, 1);
	check("empty crlf line", ipc_line_next("\r\n", 2, &split, out, sizeof(out), &used),
			IPC_LINE_EMPTY);

	/* A line that does not fit is refused, and does not poison the next one. */
	split = (struct ipc_line_split){ false };
	char big[80];
	memset(big, 'x', sizeof(big));
	big[sizeof(big) - 1] = '\n';
	check("too long", ipc_line_next(big, sizeof(big), &split, out, 8, &used),
			IPC_LINE_TOO_LONG);
	check("too long consumed", (int)used, (int)sizeof(big));
	check("too long is not discarding", split.discarding, false);
	check("the next line still works",
			ipc_line_next("state\n", 6, &split, out, 8, &used), IPC_LINE_READY);

	/* A request the caller already refused: the tail goes, then reading works. */
	split = (struct ipc_line_split){ false };
	split.discarding = true;
	check("tail without end", ipc_line_next("more of it", 10, &split, out, 8, &used),
			IPC_LINE_NONE);
	check("tail without end is dropped", (int)used, 10);
	check("the end of the tail", ipc_line_next("rest\n", 5, &split, out, 8, &used),
			IPC_LINE_DISCARDED);
	check("the end of the tail is dropped", (int)used, 5);
	check("discarding is over", split.discarding, false);
	check("reading again", ipc_line_next("state\n", 6, &split, out, 8, &used),
			IPC_LINE_READY);

	/* A CR alone is not an ending, and must not become one. */
	split = (struct ipc_line_split){ false };
	check("cr alone", ipc_line_next("a\rb", 3, &split, out, sizeof(out), &used),
			IPC_LINE_NONE);

	if (failures != 0) {
		fprintf(stderr, "%d checks failed\n", failures);
		return 1;
	}
	printf("the socket's line splitter behaves as described\n");
	return 0;
}
