#define _POSIX_C_SOURCE 200809L
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "config.h"

static void copy_str(char *dst, size_t size, const char *src) {
	snprintf(dst, size, "%s", src);
}

static char *trim(char *s) {
	while (isspace((unsigned char)*s)) {
		s++;
	}
	char *end = s + strlen(s);
	while (end > s && isspace((unsigned char)end[-1])) {
		*--end = '\0';
	}
	/* Strip matching quotes, as used in /etc/default/keyboard. */
	size_t len = strlen(s);
	if (len >= 2 && (s[0] == '"' || s[0] == '\'') && s[len - 1] == s[0]) {
		s[len - 1] = '\0';
		s++;
	}
	return s;
}

static bool parse_bool(const char *v) {
	return strcmp(v, "true") == 0 || strcmp(v, "yes") == 0 || strcmp(v, "1") == 0 ||
		strcmp(v, "on") == 0;
}

/* "HH:MM" to minutes after midnight; -1 if invalid. Strict: the whole
 * value must be digits, a colon, and digits, with nothing after it, so
 * "20:00garbage" is a mistake rather than 20:00. */
static int parse_time(const char *v) {
	char *end = NULL;
	errno = 0;
	long h = strtol(v, &end, 10);
	if (errno != 0 || end == v || *end != ':' || h < 0 || h > 23) {
		return -1;
	}
	const char *min_part = end + 1;
	errno = 0;
	long m = strtol(min_part, &end, 10);
	if (errno != 0 || end == min_part || *end != '\0' || m < 0 || m > 59) {
		return -1;
	}
	return (int)(h * 60 + m);
}

/* A whole integer, or 0 when the value is not one. Used for
 * idle minutes, where atof/atoi would accept "12abc" as 12. */
static long parse_int(const char *v) {
	if (v == NULL || v[0] == '\0') {
		return 0;
	}
	char *end = NULL;
	errno = 0;
	long n = strtol(v, &end, 10);
	if (errno != 0 || end == v || *end != '\0') {
		return 0;
	}
	return n;
}

/* The gaps setting, with the table the shell mirrors in
 * tessera_shell/main.py (`gaps_for_config`): unset, empty, not a whole
 * number, or negative all mean -1 ("follow layout_size", 8 or 14 pixels);
 * 0 to 64 is used as written, and anything larger is 64. parse_int alone
 * cannot say this, because it answers 0 for a value that is not a number
 * as well as for a written 0 - and those two must not be confused, or a
 * mistyped gaps= would quietly take the gaps away. */
static int parse_gaps(const char *v) {
	if (v == NULL || v[0] == '\0') {
		return -1;
	}
	char *end = NULL;
	errno = 0;
	long n = strtol(v, &end, 10);
	if (errno != 0 || end == v || *end != '\0' || n < 0) {
		return -1;
	}
	return n > 64 ? 64 : (int)n;
}

/* A whole number, or 0 when the value is not one. Used for pointer
 * speed, where atof would accept "0.5abc" as 0.5. */
static double parse_double(const char *v) {
	if (v == NULL || v[0] == '\0') {
		return 0;
	}
	char *end = NULL;
	errno = 0;
	double n = strtod(v, &end);
	if (errno != 0 || end == v || *end != '\0' || !isfinite(n)) {
		return 0;
	}
	return n;
}

/* True when the chunk just read fills the buffer with no newline in it:
 * the line goes on past the buffer, so the rest of it is still in the file
 * and must not be read as a setting of its own. The whole over-long line
 * is skipped rather than half-parsed. The shell's reader skips the same
 * lines (theme.py `read_config_file`). */
static bool line_overflowed(FILE *f, const char *line, size_t size) {
	size_t len = strlen(line);
	if (len < size - 1 || (len > 0 && line[len - 1] == '\n') || feof(f)) {
		return false;
	}
	int ch;
	while ((ch = fgetc(f)) != EOF && ch != '\n') {
		/* throwing the rest of the line away */
	}
	return true;
}

void config_read_keyboard(struct ts_config *c, const char *path) {
	FILE *f = fopen(path, "r");
	if (f == NULL) {
		return;
	}
	char line[512];
	while (fgets(line, sizeof(line), f)) {
		if (line_overflowed(f, line, sizeof(line))) {
			continue;
		}
		char *s = trim(line);
		if (s[0] == '#' || s[0] == '\0') {
			continue;
		}
		char *eq = strchr(s, '=');
		if (eq == NULL) {
			continue;
		}
		*eq = '\0';
		char *key = trim(s);
		char *val = trim(eq + 1);
		if (strcmp(key, "XKBLAYOUT") == 0) {
			copy_str(c->kb_layout, sizeof(c->kb_layout), val);
		} else if (strcmp(key, "XKBVARIANT") == 0) {
			copy_str(c->kb_variant, sizeof(c->kb_variant), val);
		} else if (strcmp(key, "XKBOPTIONS") == 0) {
			copy_str(c->kb_options, sizeof(c->kb_options), val);
		} else if (strcmp(key, "XKBMODEL") == 0) {
			copy_str(c->kb_model, sizeof(c->kb_model), val);
		}
	}
	fclose(f);
}

static struct ts_display_config *display_entry(struct ts_config *c, const char *name) {
	for (int i = 0; i < c->display_count; i++) {
		if (strcmp(c->displays[i].name, name) == 0) {
			return &c->displays[i];
		}
	}
	if (c->display_count == TS_MAX_DISPLAYS) {
		return NULL;
	}
	struct ts_display_config *d = &c->displays[c->display_count++];
	memset(d, 0, sizeof(*d));
	copy_str(d->name, sizeof(d->name), name);
	return d;
}

/* display.PORT.enabled = true | false
 * display.PORT.mode     = auto | WIDTHxHEIGHT | WIDTHxHEIGHT@HZ
 * display.PORT.scale    = auto | 1 | 1.25 | ...
 * display.PORT.position = auto | right | left | above | below | mirror | X,Y
 * right, left, above and below are next to the main screen (the built-in
 * one if it is in use). */
/* A scale, from "auto", a number, or something nobody meant. Out of range
 * falls back to 0 (work it out) rather than being clamped to an edge: a value
 * outside it is not a smaller or larger scale, it is a mistake. Strict:
 * "1.25abc" is not 1.25, and "nan"/"inf" are not scales. */
static double parse_scale(const char *val) {
	if (strcmp(val, "auto") == 0) {
		return 0;
	}
	char *end = NULL;
	errno = 0;
	double scale = strtod(val, &end);
	if (errno != 0 || end == val || *end != '\0' || !isfinite(scale)) {
		return 0;
	}
	return scale >= TS_SCALE_MIN && scale <= TS_SCALE_MAX ? scale : 0;
}

/* WIDTHxHEIGHT with an optional @HZ, or nothing. Strict: the whole
 * value must be consumed, and the size must be a plausible screen. */
static bool parse_mode(const char *val, int *w, int *h, int *refresh) {
	*w = *h = *refresh = 0;
	if (strcmp(val, "auto") == 0) {
		return true;
	}
	char *end = NULL;
	errno = 0;
	long width = strtol(val, &end, 10);
	if (errno != 0 || end == val || *end != 'x' || width <= 0 || width > 16384) {
		return false;
	}
	const char *height_part = end + 1;
	errno = 0;
	long height = strtol(height_part, &end, 10);
	if (errno != 0 || end == height_part || height <= 0 || height > 16384) {
		return false;
	}
	double hz = 0;
	if (*end == '@') {
		const char *hz_part = end + 1;
		errno = 0;
		hz = strtod(hz_part, &end);
		if (errno != 0 || end == hz_part || !isfinite(hz) || hz <= 0 || hz > 1000) {
			return false;
		}
	}
	if (*end != '\0') {
		return false;
	}
	*w = (int)width;
	*h = (int)height;
	*refresh = hz > 0 ? (int)(hz * 1000 + 0.5) : 0;
	return true;
}

/* X,Y with both numbers whole, or nothing. Strict: "100,-50abc" is
 * not a position. */
static bool parse_position(const char *val, int *x, int *y) {
	char *end = NULL;
	errno = 0;
	long px = strtol(val, &end, 10);
	if (errno != 0 || end == val || *end != ',') {
		return false;
	}
	const char *y_part = end + 1;
	errno = 0;
	long py = strtol(y_part, &end, 10);
	if (errno != 0 || end == y_part || *end != '\0') {
		return false;
	}
	/* Far beyond any desk of screens, and small enough that adding screen
	 * sizes to it cannot overflow. */
	if (px < -100000 || px > 100000 || py < -100000 || py > 100000) {
		return false;
	}
	*x = (int)px;
	*y = (int)py;
	return true;
}

static void parse_display(struct ts_config *c, const char *key, const char *val) {
	const char *port = key + strlen("display.");
	const char *dot = strrchr(port, '.');
	if (dot == NULL || dot == port || (size_t)(dot - port) >= sizeof(c->displays[0].name)) {
		return;
	}
	char name[sizeof(c->displays[0].name)];
	memcpy(name, port, dot - port);
	name[dot - port] = '\0';
	const char *field = dot + 1;
	struct ts_display_config *d = display_entry(c, name);
	if (d == NULL) {
		return;
	}
	if (strcmp(field, "enabled") == 0) {
		d->off = !parse_bool(val);
	} else if (strcmp(field, "mode") == 0) {
		int w = 0, h = 0, refresh = 0;
		if (parse_mode(val, &w, &h, &refresh)) {
			d->width = w;
			d->height = h;
			d->refresh = refresh;
		}
	} else if (strcmp(field, "scale") == 0) {
		d->scale = parse_scale(val);
	} else if (strcmp(field, "position") == 0) {
		static const struct {
			const char *word;
			enum ts_display_place place;
		} words[] = {
			{ "right", TS_PLACE_RIGHT }, { "left", TS_PLACE_LEFT },
			{ "above", TS_PLACE_ABOVE }, { "below", TS_PLACE_BELOW },
			{ "mirror", TS_PLACE_MIRROR },
		};
		d->place = TS_PLACE_AUTO;
		for (size_t i = 0; i < sizeof(words) / sizeof(words[0]); i++) {
			if (strcmp(val, words[i].word) == 0) {
				d->place = words[i].place;
			}
		}
		int x = 0, y = 0;
		if (d->place == TS_PLACE_AUTO && parse_position(val, &x, &y)) {
			d->place = TS_PLACE_AT;
			d->x = x;
			d->y = y;
		}
	}
}

void config_read_file(struct ts_config *c, const char *path) {
	FILE *f = fopen(path, "r");
	if (f == NULL) {
		return;
	}
	char line[1024];
	while (fgets(line, sizeof(line), f)) {
		if (line_overflowed(f, line, sizeof(line))) {
			continue;
		}
		char *s = trim(line);
		if (s[0] == '#' || s[0] == '\0') {
			continue;
		}
		char *eq = strchr(s, '=');
		if (eq == NULL) {
			continue;
		}
		*eq = '\0';
		char *key = trim(s);
		char *val = trim(eq + 1);
		if (strcmp(key, "theme") == 0) {
			copy_str(c->theme, sizeof(c->theme), val);
		} else if (strcmp(key, "accent") == 0) {
			copy_str(c->accent, sizeof(c->accent), val);
		} else if (strcmp(key, "keyboard_layout") == 0 && val[0]) {
			copy_str(c->kb_layout, sizeof(c->kb_layout), val);
		} else if (strcmp(key, "keyboard_variant") == 0 && val[0]) {
			copy_str(c->kb_variant, sizeof(c->kb_variant), val);
		} else if (strcmp(key, "keyboard_options") == 0 && val[0]) {
			copy_str(c->kb_options, sizeof(c->kb_options), val);
		} else if (strcmp(key, "tap_to_click") == 0) {
			c->tap_to_click = parse_bool(val);
		} else if (strcmp(key, "natural_scroll") == 0) {
			c->natural_scroll = parse_bool(val);
		} else if (strcmp(key, "pointer_speed") == 0) {
			c->pointer_speed = parse_double(val);
		} else if (strcmp(key, "scroll_speed") == 0) {
			c->scroll_speed = parse_double(val);
		} else if (strcmp(key, "gestures") == 0) {
			c->gestures = parse_bool(val);
		} else if (strcmp(key, "swipe_direction") == 0) {
			c->swipe_reversed = strcmp(val, "reversed") == 0;
		} else if (strcmp(key, "animations") == 0) {
			c->animations = parse_bool(val);
		} else if (strcmp(key, "scale") == 0) {
			c->scale = parse_scale(val);
		} else if (strcmp(key, "gaps") == 0) {
			c->gaps = parse_gaps(val);
		} else if (strcmp(key, "layout_size") == 0) {
			copy_str(c->layout_size, sizeof(c->layout_size), val);
		} else if (strcmp(key, "corner_radius") == 0) {
			c->corner_radius = (int)parse_int(val);
		} else if (strcmp(key, "idle_lock_minutes") == 0) {
			c->idle_lock_minutes = (int)parse_int(val);
		} else if (strcmp(key, "idle_screen_off_minutes") == 0) {
			c->idle_screen_off_minutes = (int)parse_int(val);
		} else if (strcmp(key, "night_light") == 0) {
			copy_str(c->night_light, sizeof(c->night_light), val);
		} else if (strcmp(key, "night_light_from") == 0) {
			int t = parse_time(val);
			if (t >= 0) {
				c->night_from = t;
			}
		} else if (strcmp(key, "night_light_to") == 0) {
			int t = parse_time(val);
			if (t >= 0) {
				c->night_to = t;
			}
		} else if (strcmp(key, "night_light_temperature") == 0) {
			c->night_temperature = (int)parse_int(val);
		} else if (strcmp(key, "wallpaper") == 0) {
			copy_str(c->wallpaper, sizeof(c->wallpaper), val[0] ? val : "none");
		} else if (strcmp(key, "terminal") == 0) {
			copy_str(c->terminal, sizeof(c->terminal), val);
		} else if (strcmp(key, "files") == 0) {
			copy_str(c->files, sizeof(c->files), val);
		} else if (strcmp(key, "browser") == 0) {
			copy_str(c->browser, sizeof(c->browser), val);
		} else if (strncmp(key, "display.", strlen("display.")) == 0) {
			parse_display(c, key, val);
		}
	}
	fclose(f);
}

void config_defaults(struct ts_config *c) {
	memset(c, 0, sizeof(*c));
	copy_str(c->theme, sizeof(c->theme), "dark");
	copy_str(c->kb_layout, sizeof(c->kb_layout), "gb");
	c->tap_to_click = true;
	c->natural_scroll = false;
	c->pointer_speed = 0;
	c->scroll_speed = 1;
	c->gestures = true;
	c->swipe_reversed = false;
	c->animations = true;
	c->scale = 0;
	c->gaps = -1;
	copy_str(c->layout_size, sizeof(c->layout_size), "auto");
	c->corner_radius = 6;
	c->idle_lock_minutes = 5;
	c->idle_screen_off_minutes = 10;
	copy_str(c->night_light, sizeof(c->night_light), "off");
	c->night_from = 20 * 60;
	c->night_to = 7 * 60;
	c->night_temperature = 4000;
	copy_str(c->wallpaper, sizeof(c->wallpaper), "none");
	copy_str(c->terminal, sizeof(c->terminal), "x-terminal-emulator");
	copy_str(c->files, sizeof(c->files), "xdg-open \"$HOME\"");
	copy_str(c->browser, sizeof(c->browser), "x-www-browser");
}

void config_limit(struct ts_config *c) {
	if (c->gaps > 64) {
		c->gaps = 64;
	} else if (c->gaps < -1) {
		c->gaps = -1;
	}
	/* Corner roundness: 0 is a square window. The top of the range
	 * keeps a typo from drawing corners wider than a title bar. */
	if (c->corner_radius < 0) {
		c->corner_radius = 0;
	} else if (c->corner_radius > 20) {
		c->corner_radius = 20;
	}
	/* Idle minutes are counted in minutes without input; a negative
	 * value would mean "never" in the plan, but it is a mistake in the
	 * file, so it is spelled 0 (never) instead. */
	if (c->idle_lock_minutes < 0) {
		c->idle_lock_minutes = 0;
	} else if (c->idle_lock_minutes > 1440) {
		c->idle_lock_minutes = 1440;
	}
	if (c->idle_screen_off_minutes < 0) {
		c->idle_screen_off_minutes = 0;
	} else if (c->idle_screen_off_minutes > 1440) {
		c->idle_screen_off_minutes = 1440;
	}
	if (c->pointer_speed < -1) {
		c->pointer_speed = -1;
	} else if (c->pointer_speed > 1) {
		c->pointer_speed = 1;
	}
	/* Scroll speed multiplies every wheel and touchpad step. 1 is
	 * normal; a value that is not a number, 0 or negative all read as
	 * 0 through parse_double and land here, and comparing this way
	 * round keeps a NaN out (NaN is not > 0). Anything still outside
	 * the range is clamped to it. */
	if (!(c->scroll_speed > 0)) {
		c->scroll_speed = 1;
	} else if (c->scroll_speed < 0.1) {
		c->scroll_speed = 0.1;
	} else if (c->scroll_speed > 3) {
		c->scroll_speed = 3;
	}
	/* Written so that 0 (automatic) and anything that is not a number at all
	 * both come out as 0, which is how "work it out from the screen" is
	 * spelled. Comparing the other way round would let a NaN through. */
	if (!(c->scale >= TS_SCALE_MIN && c->scale <= TS_SCALE_MAX)) {
		c->scale = 0;
	}
	if (c->night_temperature < 2000) {
		c->night_temperature = 2000;
	} else if (c->night_temperature > 6500) {
		c->night_temperature = 6500;
	}
}
