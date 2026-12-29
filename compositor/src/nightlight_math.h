#ifndef TESSERA_NIGHTLIGHT_MATH_H
#define TESSERA_NIGHTLIGHT_MATH_H

#include <math.h>
#include <stdbool.h>
#include <string.h>

/* The colour of a temperature, as fractions of full red, green and blue -
 * the usual approximation (Tanner Helland's), clamped to 0..1 so no
 * temperature the settings can write (2000 to 6500 kelvin) comes out
 * negative or overbright. Kept here, like tile_math.h, so the tests can
 * call it without a screen. */
static inline void temperature_to_rgb(int kelvin, double *r, double *g, double *b) {
	double t = kelvin / 100.0;
	double red, green, blue;
	if (t <= 66) {
		red = 255;
		green = 99.4708025861 * log(t) - 161.1195681661;
	} else {
		red = 329.698727446 * pow(t - 60, -0.1332047592);
		green = 288.1221695283 * pow(t - 60, -0.0755148492);
	}
	if (t >= 66) {
		blue = 255;
	} else if (t <= 19) {
		blue = 0;
	} else {
		blue = 138.5177312231 * log(t - 10) - 305.0447927307;
	}
	*r = fmin(fmax(red, 0), 255) / 255.0;
	*g = fmin(fmax(green, 0), 255) / 255.0;
	*b = fmin(fmax(blue, 0), 255) / 255.0;
}

/* Whether night light is on at `minute` minutes after midnight, for the
 * mode written in the settings: "always", or "scheduled" between from and
 * to (which may cross midnight, and is off when the two are equal).
 * Anything else is off. Only the reading of the clock is left to
 * nightlight.c. */
static inline bool night_light_on_at(const char *mode, int from, int to, int minute) {
	if (strcmp(mode, "always") == 0) {
		return true;
	}
	if (strcmp(mode, "scheduled") != 0) {
		return false;
	}
	if (from == to) {
		return false;
	}
	if (from < to) {
		return minute >= from && minute < to;
	}
	return minute >= from || minute < to; /* across midnight */
}

#endif
