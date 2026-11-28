/* Fuzzes the settings parser: the file is written out and read back with the
 * real function, so what is fuzzed is what ships.
 *
 * Build and run it as described in CONTRIBUTING.md. A crash here is a crash
 * for anyone who can write a config file, which is anyone at the keyboard; so
 * it is worth the two minutes.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "config.h"

/* One file, made once: libFuzzer calls the function below thousands of times
 * a second, and naming a new file each time is most of the cost. */
static char path[64];
static bool ready;

static const char *scratch_file(void) {
	if (!ready) {
		snprintf(path, sizeof(path), "/tmp/tessera-fuzz-config-XXXXXX");
		int fd = mkstemp(path);
		if (fd < 0) {
			path[0] = '\0';
		} else {
			close(fd);
		}
		ready = true;
	}
	return path[0] == '\0' ? NULL : path;
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size);
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
	struct ts_config config;
	config_defaults(&config);
	const char *file = scratch_file();
	if (file == NULL) {
		return 0;
	}
	FILE *f = fopen(file, "wb");
	if (f == NULL) {
		return 0;
	}
	if (size > 0) {
		fwrite(data, 1, size, f);
	}
	fclose(f);

	/* The same three calls start-up makes, in the same order. */
	config_read_file(&config, file);
	config_limit(&config);
	/* The keyboard file has its own small parser, with the same shape. */
	config_read_keyboard(&config, file);

	/* Read something back out of every string, so a field left unterminated
	 * is a finding here rather than a long walk off the end at run time. */
	(void)strnlen(config.wallpaper, sizeof(config.wallpaper));
	(void)strnlen(config.terminal, sizeof(config.terminal));
	(void)strnlen(config.layout_size, sizeof(config.layout_size));
	return 0;
}
