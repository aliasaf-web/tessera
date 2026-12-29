/* Night light: what colour a temperature is, and when the schedule says
 * the light is on. Both are pure arithmetic in nightlight_math.h, so they
 * are checked here against the values the approximation is known for and
 * against the edges of the day. */
#include <math.h>
#include <stdio.h>
#include "../src/nightlight_math.h"

static int failures;

static void check(int ok, const char *what) {
	if (!ok) {
		printf("FAIL: %s\n", what);
		failures++;
	}
}

static int near(double a, double b) {
	return fabs(a - b) < 0.01;
}

int main(void) {
	double r, g, b;

	/* Daylight white: nothing taken away, to speak of. */
	temperature_to_rgb(6500, &r, &g, &b);
	check(near(r, 1.0) && near(g, 0.996) && near(b, 0.980), "6500 kelvin is white");

	/* A candle-warm setting from the range the config allows (2000 to
	 * 6500): full red, half green, almost no blue. */
	temperature_to_rgb(2000, &r, &g, &b);
	check(near(r, 1.0) && near(g, 0.537) && near(b, 0.055), "2000 kelvin is warm");

	/* Warmer is never bluer: blue rises with the temperature throughout
	 * the range settings can write, and stays inside 0..1 with red. */
	double prev_b = -1;
	for (int kelvin = 2000; kelvin <= 6500; kelvin += 250) {
		temperature_to_rgb(kelvin, &r, &g, &b);
		check(r >= 0 && r <= 1 && g >= 0 && g <= 1 && b >= 0 && b <= 1,
			"every colour is between 0 and 1");
		check(b >= prev_b, "blue rises with the temperature");
		prev_b = b;
	}

	/* Outside the settings' range the answer is still a colour, not a
	 * negative or a NaN the gamma ramp would turn into rubbish. */
	for (int kelvin = 500; kelvin <= 12000; kelvin += 500) {
		temperature_to_rgb(kelvin, &r, &g, &b);
		check(r >= 0 && r <= 1 && g >= 0 && g <= 1 && b >= 0 && b <= 1,
			"extreme temperatures still give colours in range");
	}

	/* The schedule, across midnight: 20:00 to 07:00. */
	check(!night_light_on_at("scheduled", 20 * 60, 7 * 60, 19 * 60 + 59),
		"before the evening start");
	check(night_light_on_at("scheduled", 20 * 60, 7 * 60, 20 * 60), "at the evening start");
	check(night_light_on_at("scheduled", 20 * 60, 7 * 60, 0), "at midnight");
	check(night_light_on_at("scheduled", 20 * 60, 7 * 60, 6 * 60 + 59),
		"just before the morning end");
	check(!night_light_on_at("scheduled", 20 * 60, 7 * 60, 7 * 60), "at the morning end");
	check(!night_light_on_at("scheduled", 20 * 60, 7 * 60, 12 * 60), "at midday");

	/* The schedule within the day: 09:00 to 17:00. */
	check(night_light_on_at("scheduled", 9 * 60, 17 * 60, 9 * 60), "a daytime start");
	check(!night_light_on_at("scheduled", 9 * 60, 17 * 60, 17 * 60), "a daytime end");

	/* The other modes. */
	check(night_light_on_at("always", 0, 0, 12 * 60), "always is on");
	check(!night_light_on_at("off", 20 * 60, 7 * 60, 23 * 60), "off is off");
	check(!night_light_on_at("scheduled", 12 * 60, 12 * 60, 12 * 60),
		"a schedule that starts when it ends is off");

	if (failures == 0) {
		printf("all night light colours correct\n");
	}
	return failures ? 1 : 0;
}
