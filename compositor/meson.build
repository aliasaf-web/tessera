project(
	'tessera',
	'c',
	version: files('../VERSION'),
	license: 'MIT',
	meson_version: '>=0.60.0',
	# Optimised with debug information: this is the build the installer makes
	# and the one CI checks, so the two agree. It matters for more than speed -
	# -D_FORTIFY_SOURCE does nothing without optimisation, and a compositor
	# built at -O0 is a compositor that drops frames it did not have to.
	default_options: ['c_std=c11', 'warning_level=2', 'werror=false',
		'buildtype=debugoptimized'],
)

add_project_arguments(
	'-DWLR_USE_UNSTABLE',
	'-Wno-unused-parameter',
	'-Wno-missing-field-initializers',
	language: 'c',
)

# What a compiler can harden without being asked twice. The stack protector and
# the read-only, immediately-bound relocation tables cost nothing at run time
# and turn a buffer overflow from "runs the attacker's code" into "the program
# stops". FORTIFY only means anything with optimisation on - glibc says so with
# a #warning, which -Dwerror=true would turn into a failed build - so it is
# asked for only where it applies. A debug build (plain `meson setup` with
# -Dbuildtype=debug) therefore goes without it, and still gets the rest.
add_project_arguments(
	['-fstack-protector-strong', '-Wformat', '-Wformat-security'],
	language: 'c',
)
if get_option('optimization') != '0'
	add_project_arguments('-D_FORTIFY_SOURCE=2', language: 'c')
endif
add_project_link_arguments('-Wl,-z,relro,-z,now', language: 'c')

cc = meson.get_compiler('c')

wlroots = dependency('wlroots-0.18', version: ['>=0.18.0', '<0.19.0'])
wayland_server = dependency('wayland-server')
wayland_protos = dependency('wayland-protocols', version: '>=1.32')
wayland_scanner = dependency('wayland-scanner', native: true)
xkbcommon = dependency('xkbcommon')
libinput = dependency('libinput')
pixman = dependency('pixman-1')
cairo = dependency('cairo')
pangocairo = dependency('pangocairo')
libdrm = dependency('libdrm').partial_dependency(compile_args: true, includes: true)
libsystemd = dependency('libsystemd')
pam = cc.find_library('pam')
math = cc.find_library('m')

have_xwayland = wlroots.get_variable(pkgconfig: 'have_xwayland', default_value: 'false') == 'true'
xcb = dependency('xcb', required: have_xwayland)
add_project_arguments('-DTESSERA_XWAYLAND=@0@'.format(have_xwayland ? 1 : 0), language: 'c')
add_project_arguments('-DTESSERA_VERSION="@0@"'.format(meson.project_version()), language: 'c')

scanner = find_program(wayland_scanner.get_variable(pkgconfig: 'wayland_scanner'), native: true)
protocols_dir = wayland_protos.get_variable(pkgconfig: 'pkgdatadir')

protocols = [
	protocols_dir / 'stable/xdg-shell/xdg-shell.xml',
	protocols_dir / 'staging/cursor-shape/cursor-shape-v1.xml',
	protocols_dir / 'unstable/tablet/tablet-unstable-v2.xml',
	protocols_dir / 'unstable/pointer-constraints/pointer-constraints-unstable-v1.xml',
	'protocols/wlr-layer-shell-unstable-v1.xml',
	'protocols/wlr-output-management-unstable-v1.xml',
]

protocol_headers = []
foreach xml : protocols
	protocol_headers += custom_target(
		xml.underscorify() + '_h',
		input: xml,
		output: '@BASENAME@-protocol.h',
		command: [scanner, 'server-header', '@INPUT@', '@OUTPUT@'],
	)
endforeach

sources = files(
	'src/config.c',
	'src/config_file.c',
	'src/deco.c',
	'src/idle.c',
	'src/input.c',
	'src/ipc.c',
	'src/ipc_line.c',
	'src/json.c',
	'src/layer.c',
	'src/layout.c',
	'src/lock.c',
	'src/logind.c',
	'src/main.c',
	'src/nightlight.c',
	'src/output.c',
	'src/proc.c',
	'src/switcher.c',
	'src/view.c',
	'src/wallpaper.c',
)
if have_xwayland
	sources += files('src/xwayland.c')
endif

executable(
	'tessera',
	sources + protocol_headers,
	dependencies: [wlroots, wayland_server, xkbcommon, libinput, pixman, cairo,
		pangocairo, libdrm, libsystemd, pam, math, xcb],
	install: true,
)

# A window for the desktop's own tests to look at, and a listing of what the
# compositor offers whoever asks. The tests in tests/test_compositor.py run it:
# without something inside the desktop, the parts that only show up when a client
# is looking - tiling a window, taking an interface away while the screen is
# locked, closing a window from the socket - can be read but not checked. Built
# beside the window manager, and installed nowhere.
wayland_client = dependency('wayland-client')
xdg_shell_xml = protocols_dir / 'stable/xdg-shell/xdg-shell.xml'

xdg_shell_client_header = custom_target(
	'xdg-shell client header',
	input: xdg_shell_xml,
	output: 'xdg-shell-client-protocol.h',
	command: [scanner, 'client-header', '@INPUT@', '@OUTPUT@'],
)

# The scanner's own output is written to be compiled, not to be warned about, and
# it is nobody's business to fix it here. It goes in a library of its own with
# warnings not fatal, because `-Dwerror=true` would otherwise make a red build of
# a file no one wrote - the way it did the first time this target was built. The
# client above keeps the strict build, since that file is ours.
xdg_shell_client_code = static_library(
	'xdg-shell client code',
	[
		custom_target(
			'xdg-shell client protocol code',
			input: xdg_shell_xml,
			output: 'xdg-shell-protocol.c',
			command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'],
		),
		xdg_shell_client_header,
	],
	dependencies: [wayland_client],
	override_options: ['werror=false'],
)

executable(
	'tessera-test-window',
	['tests/window_client.c', xdg_shell_client_header],
	dependencies: [wayland_client],
	link_with: xdg_shell_client_code,
	build_by_default: true,
	install: false,
)

test('idle timing', executable('idle_test', 'tests/idle_test.c', build_by_default: false))
test('reading settings', executable('config_test', 'tests/config_test.c', 'src/config_file.c',
	dependencies: math, build_by_default: false),
	args: [files('../tests/config-sample'), files('tests/config-limits-sample')])
test('who asked', executable('proc_test', 'tests/proc_test.c', 'src/proc.c',
	build_by_default: false))
test('JSON text', executable('json_test', 'tests/json_test.c', 'src/json.c',
	build_by_default: false))
test('text buffers', executable('buf_test', 'tests/buf_test.c', build_by_default: false))
test('socket lines', executable('ipc_line_test', 'tests/ipc_line_test.c', 'src/ipc_line.c',
	include_directories: include_directories('src'), build_by_default: false))
test('shortcut commands', executable('command_test', 'tests/command_test.c',
	build_by_default: false))
test('tiling', executable('tile_test', 'tests/tile_test.c',
	dependencies: wlroots.partial_dependency(compile_args: true, includes: true),
	build_by_default: false))
test('night light', executable('nightlight_test', 'tests/nightlight_test.c',
	dependencies: math, build_by_default: false))

# The fuzzers: junk in, looking for a crash in the code anyone at the keyboard
# can reach by writing a config file or naming a window. Clang only, and off by
# default, because libFuzzer's runtime is a build dependency of its own;
# CONTRIBUTING.md has the command that turns them on and the way they are run.
# `tests/test_fuzz.py` builds the same three files without libFuzzer and runs
# them over a fixed pile of junk, so they cannot rot unnoticed.
if get_option('fuzz')
	fuzz_include = include_directories('src')
	# The sanitizer flags belong to these targets, not to the command line.
	# Passed as -Dc_link_args, they are used for meson's own compiler check too,
	# which links a program with no LLVMFuzzerTestOneInput in it and fails with
	# "clang cannot compile programs" - a message about the harness, not the
	# compiler. Here the compiler is checked with ordinary flags and only these
	# three programs get fuzzing.
	fuzz_args = ['-fsanitize=fuzzer-no-link,address']
	fuzz_link_args = ['-fsanitize=fuzzer,address']
	executable(
		'fuzz-config',
		files('fuzz/fuzz_config.c', 'src/config_file.c'),
		include_directories: fuzz_include,
		dependencies: math,
		c_args: fuzz_args,
		link_args: fuzz_link_args,
		install: false,
	)
	executable(
		'fuzz-json',
		files('fuzz/fuzz_json.c', 'src/json.c'),
		include_directories: fuzz_include,
		c_args: fuzz_args,
		link_args: fuzz_link_args,
		install: false,
	)
	executable(
		'fuzz-buf',
		files('fuzz/fuzz_buf.c'),
		include_directories: fuzz_include,
		c_args: fuzz_args,
		link_args: fuzz_link_args,
		install: false,
	)
	executable(
		'fuzz-ipc',
		files('fuzz/fuzz_ipc.c', 'src/ipc_line.c'),
		include_directories: fuzz_include,
		c_args: fuzz_args,
		link_args: fuzz_link_args,
		install: false,
	)
endif
