#ifndef TESSERA_TILE_MATH_H
#define TESSERA_TILE_MATH_H

#include <stdbool.h>
#include <wlr/util/box.h>

/* Where tiled window i of n goes in area: the first fills the left column
 * (ratio of the width), the rest share the right column, top to bottom,
 * with gap pixels between them.
 *
 * The extremes are clamped rather than trusted: gaps may be as large as
 * the settings allow (64) with more windows than the height can hold
 * between them, and a narrow area may be narrower than one gap. Without
 * this the stack's height went to zero and then negative - a box no size
 * request or frame can honour. When the gaps alone would take the whole
 * height the gaps between stacked windows shrink first, so every window
 * keeps at least a pixel; only an area shorter than the number of windows
 * in it overflows the bottom. */
static inline struct wlr_box tile_slot(struct wlr_box area, int gap, double ratio, int n, int i) {
	if (n <= 1) {
		return area;
	}
	if (gap < 0) {
		gap = 0;
	}
	if (ratio < 0) {
		ratio = 0;
	} else if (ratio > 1) {
		ratio = 1;
	}
	if (i < 0) {
		i = 0;
	} else if (i >= n) {
		i = n - 1;
	}
	int avail_w = area.width - gap;
	if (avail_w < 0) {
		avail_w = 0;
	}
	int main_width = (int)(avail_w * ratio);
	if (i == 0) {
		return (struct wlr_box){ area.x, area.y, main_width, area.height };
	}
	int stack_n = n - 1;
	int eff_gap = gap;
	int total = area.height - (stack_n - 1) * eff_gap;
	if (total < stack_n) {
		eff_gap = stack_n > 1 && area.height > stack_n
			? (area.height - stack_n) / (stack_n - 1) : 0;
		total = area.height - (stack_n - 1) * eff_gap;
		if (total < stack_n) {
			total = stack_n;
		}
	}
	int unit = total / stack_n;
	if (unit < 1) {
		unit = 1;
	}
	int stack_w = area.width - main_width - gap;
	if (stack_w < 0) {
		stack_w = 0;
	}
	int idx = i - 1;
	int y = area.y + idx * (unit + eff_gap);
	int height = idx == stack_n - 1 ? area.y + area.height - y : unit;
	if (height < 1) {
		height = 1;
	}
	return (struct wlr_box){ area.x + main_width + gap, y, stack_w, height };
}

/* How far the slide between two workspaces has carried a window, in pixels:
 * `eased` of the way across a screen `width` wide, in the direction the slide
 * travels. A window on the workspace being left moves out of the screen, one on
 * the workspace arrived at moves into it, and at either end of the slide the
 * answer is exactly 0 - the window's own place. That is what lets a window that
 * commits mid-slide be drawn where the slide has it rather than where it will
 * end up. */
static inline int slide_offset(int dir, int width, double eased, bool from, bool to) {
	if (from) {
		return (int)(-dir * width * eased);
	}
	if (to) {
		return (int)(dir * width * (1.0 - eased));
	}
	return 0;
}

#endif
