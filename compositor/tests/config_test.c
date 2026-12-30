/* Reads tests/config-sample and checks every value. The shell's reader is
 * checked against the same file in tests/test_shell.py.
 *
 * A second file, compositor/tests/config-limits-sample, holds the values that
 * are not values: a scale of 8, of 99, of 0.1 and of nan. Every one of them
 * has to come out as 0 ("work it out"), because the only writer that is not a
 * person typing is the shell, and it writes from a list. */
#define _POSIX_C_SOURCE 200809L
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "../src/config.h"

static int failures;

static void check(int ok, const char *what) {
	if (!ok) {
		printf("FAIL: %s\n", what);
		failures++;
	}
}

/* Reads one setting line from a file of its own and returns the gaps it
 * leaves: several gaps values cannot share one sample file, because the
 * last one written is the one kept. */
static int gaps_in(const char *line) {
	char path[] = "/tmp/tessera-config-test-XXXXXX";
	int fd = mkstemp(path);
	if (fd < 0) {
		return -99;
	}
	FILE *f = fdopen(fd, "w");
	if (f == NULL) {
		close(fd);
		unlink(path);
		return -99;
	}
	fputs(line, f);
	fclose(f);
	struct ts_config c;
	config_defaults(&c);
	config_read_file(&c, path);
	config_limit(&c);
	unlink(path);
	return c.gaps;
}

/* The same, for the scroll speed multiplier. */
static double scroll_in(const char *line) {
	char path[] = "/tmp/tessera-config-test-XXXXXX";
	int fd = mkstemp(path);
	if (fd < 0) {
		return -99;
	}
	FILE *f = fdopen(fd, "w");
	if (f == NULL) {
		close(fd);
		unlink(path);
		return -99;
	}
	fputs(line, f);
	fclose(f);
	struct ts_config c;
	config_defaults(&c);
	config_read_file(&c, path);
	config_limit(&c);
	unlink(path);
	return c.scroll_speed;
}

/* The same, for the window corner radius. */
static int radius_in(const char *line) {
	char path[] = "/tmp/tessera-config-test-XXXXXX";
	int fd = mkstemp(path);
	if (fd < 0) {
		return -99;
	}
	FILE *f = fdopen(fd, "w");
	if (f == NULL) {
		close(fd);
		unlink(path);
		return -99;
	}
	fputs(line, f);
	fclose(f);
	struct ts_config c;
	config_defaults(&c);
	config_read_file(&c, path);
	config_limit(&c);
	unlink(path);
	return c.corner_radius;
}

static const struct ts_display_config *display(const struct ts_config *c, const char *name) {
	for (int i = 0; i < c->display_count; i++) {
		if (strcmp(c->displays[i].name, name) == 0) {
			return &c->displays[i];
		}
	}
	return NULL;
}

int main(int argc, char **argv) {
	if (argc < 2) {
		printf("usage: config_test SAMPLE\n");
		return 2;
	}
	struct ts_config c;
	config_defaults(&c);
	config_read_file(&c, argv[1]);
	config_limit(&c);

	check(strcmp(c.theme, "light") == 0, "quotes are removed");
	check(strcmp(c.accent, "purple") == 0, "the last value wins, single quotes removed");
	check(strcmp(c.terminal, "foot --app-id test") == 0, "spaces around are removed");
	check(strcmp(c.wallpaper, "/home/me/My Pictures/sea.png") == 0, "spaces inside are kept");
	check(!c.gestures, "false");
	check(fabs(c.scale - 1.25) < 1e-9, "scale");
	check(c.gaps == 12, "gaps");
	check(fabs(c.scroll_speed - 1.0) < 1e-9, "scroll speed unset in the sample is normal");
	/* The gaps table the shell mirrors (main.py gaps_for_config): unset,
	 * empty, not a number and negative are all -1, "follow layout_size";
	 * a written 0 stays 0, and more than 64 is 64. */
	check(gaps_in("gaps=\n") == -1, "gaps empty means auto");
	check(gaps_in("gaps=auto\n") == -1, "gaps not a number means auto, not 0");
	check(gaps_in("gaps=12abc\n") == -1, "gaps with trailing junk means auto");
	check(gaps_in("gaps=-1\n") == -1, "gaps -1 means auto");
	check(gaps_in("gaps=-5\n") == -1, "gaps negative means auto");
	check(gaps_in("gaps=0\n") == 0, "gaps written 0 stays 0");
	check(gaps_in("gaps=200\n") == 64, "gaps over 64 is clamped to 64");
	check(gaps_in("theme=dark\n") == -1, "gaps unset means auto");

	/* Scroll speed is a multiplier, 1 is normal. Not a number, 0 and
	 * negative all read as 1 through parse_double and the limit; the
	 * ends of the range are clamped. */
	check(fabs(scroll_in("scroll_speed=0.4\n") - 0.4) < 1e-9, "scroll speed slower as written");
	check(fabs(scroll_in("scroll_speed=2\n") - 2.0) < 1e-9, "scroll speed faster as written");
	check(fabs(scroll_in("scroll_speed=abc\n") - 1.0) < 1e-9, "scroll speed not a number is normal");
	check(fabs(scroll_in("scroll_speed=0\n") - 1.0) < 1e-9, "scroll speed 0 is normal");
	check(fabs(scroll_in("scroll_speed=-1\n") - 1.0) < 1e-9, "scroll speed negative is normal");
	check(fabs(scroll_in("scroll_speed=nan\n") - 1.0) < 1e-9, "scroll speed nan is normal");
	check(fabs(scroll_in("scroll_speed=99\n") - 3.0) < 1e-9, "scroll speed over the top is clamped");
	check(fabs(scroll_in("scroll_speed=0.01\n") - 0.1) < 1e-9, "scroll speed under the bottom is clamped");

	/* Corner radius: 6 by default (it was a fixed 12), 0 is square and
	 * stays 0, and the ends clamp. Not a number reads as 0 through
	 * parse_int, which is square - a typo someone can see and fix. */
	check(c.corner_radius == 6, "corner radius unset in the sample is 6");
	check(radius_in("corner_radius=0\n") == 0, "corner radius 0 is square");
	check(radius_in("corner_radius=12\n") == 12, "corner radius as written");
	check(radius_in("corner_radius=-4\n") == 0, "corner radius negative is clamped to square");
	check(radius_in("corner_radius=99\n") == 20, "corner radius over the top is clamped");
	check(radius_in("corner_radius=abc\n") == 0, "corner radius not a number is square");
	check(radius_in("theme=dark\n") == 6, "corner radius unset means 6");

	/* A line longer than the buffer is skipped whole: its tail must not be
	 * read back as a setting of its own. Here the tail would be a perfectly
	 * good gaps=3 if the rest of the line were left in the file. */
	{
		char content[1200];
		memset(content, 'a', 1023);
		strcpy(content + 1023, "gaps=3\ntheme=light\n");
		char path[] = "/tmp/tessera-config-test-XXXXXX";
		int fd = mkstemp(path);
		check(fd >= 0, "long line temp file");
		if (fd >= 0) {
			FILE *f = fdopen(fd, "w");
			fputs(content, f);
			fclose(f);
			struct ts_config over;
			config_defaults(&over);
			config_read_file(&over, path);
			config_limit(&over);
			unlink(path);
			check(over.gaps == -1, "the tail of an over-long line is not a setting");
			check(strcmp(over.theme, "light") == 0, "the line after an over-long one is read");
		}
	}
	check(c.night_from == 21 * 60 + 30, "time");
	check(c.idle_lock_minutes == 5, "an unset value keeps its default");

	const struct ts_display_config *hdmi = display(&c, "HDMI-A-1");
	check(hdmi != NULL, "display.HDMI-A-1");
	if (hdmi) {
		check(hdmi->width == 1920 && hdmi->height == 1080, "mode size");
		check(hdmi->refresh == 59940, "refresh in mHz");
		check(hdmi->place == TS_PLACE_LEFT, "position left");
		check(fabs(hdmi->scale - 1.5) < 1e-9, "display scale");
		check(!hdmi->off, "on unless switched off");
	}
	const struct ts_display_config *edp = display(&c, "eDP-1");
	check(edp && edp->off, "enabled=false");
	const struct ts_display_config *dp = display(&c, "DP-2");
	check(dp && dp->place == TS_PLACE_AT && dp->x == 100 && dp->y == -50, "position X,Y");

	struct ts_config missing;
	config_defaults(&missing);
	config_read_file(&missing, "/nonexistent/tessera/config");
	check(strcmp(missing.theme, "dark") == 0, "a missing file changes nothing");

	if (argc >= 3) {
		struct ts_config limits;
		config_defaults(&limits);
		config_read_file(&limits, argv[2]);
		config_limit(&limits);
		check(limits.scale == 0, "a global scale outside 0.5 to 4 becomes automatic");
		const struct ts_display_config *big = display(&limits, "HDMI-A-1");
		check(big && big->scale == 0, "a screen scale of 99 becomes automatic");
		const struct ts_display_config *small = display(&limits, "DP-2");
		check(small && small->scale == 0, "a screen scale of 0.1 becomes automatic");
		const struct ts_display_config *nan = display(&limits, "eDP-1");
		check(nan && nan->scale == 0, "a screen scale of nan becomes automatic");
		const struct ts_display_config *far_x = display(&limits, "DP-3");
		check(far_x && far_x->place == TS_PLACE_AUTO, "an absurd X position is ignored");
		const struct ts_display_config *far_y = display(&limits, "DP-4");
		check(far_y && far_y->place == TS_PLACE_AUTO, "an absurd Y position is ignored");
	} else {
		printf("FAIL: no limits sample given\n");
		failures++;
	}

	if (failures == 0) {
		printf("all settings read correctly\n");
	}
	return failures ? 1 : 0;
}
