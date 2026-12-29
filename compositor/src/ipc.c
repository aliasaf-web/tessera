#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <wlr/util/log.h>
#include "buf.h"
#include "server.h"

/* A tiny line-based protocol on $XDG_RUNTIME_DIR/tessera-$WAYLAND_DISPLAY.sock
 * Requests are plain words ("workspace 2", "lock"); replies and events are
 * one JSON object per line. */

/* The socket lives in the user's private runtime folder. XDG_RUNTIME_DIR is
 * set by logind for a normal session; when it is missing (a session started
 * by hand, or one logind did not take up) the folder logind would have made
 * is used instead, so the desktop still hangs together. With neither, there
 * is no safe place for the socket, so it is not used at all.
 * The shell works the path out the same way (shell/tessera_shell/ipc.py). */
static bool socket_path(char *buf, size_t size, const char *display) {
	const char *runtime = getenv("XDG_RUNTIME_DIR");
	char fallback[64];
	if (runtime == NULL || runtime[0] != '/') {
		snprintf(fallback, sizeof(fallback), "/run/user/%lu", (unsigned long)getuid());
		struct stat st;
		if (stat(fallback, &st) != 0 || !S_ISDIR(st.st_mode) || st.st_uid != getuid()) {
			return false;
		}
		runtime = fallback;
	}
	int n = snprintf(buf, size, "%s/tessera-%s.sock", runtime,
		display ? display : "wayland-0");
	return n > 0 && (size_t)n < size;
}

/* A client that stops reading is disconnected rather than queued forever. */
#define IPC_QUEUE_MAX (4 * 1024 * 1024)

/* Sends as much of the queue as the socket takes now; the rest goes when
 * it becomes writable again, so lines always arrive whole. */
static void client_flush(struct ts_ipc_client *client) {
	size_t done = 0;
	while (done < client->out_len) {
		ssize_t n = send(client->fd, client->out + done, client->out_len - done, MSG_NOSIGNAL);
		if (n < 0) {
			if (errno == EINTR) {
				continue;
			}
			if (errno != EAGAIN) {
				done = client->out_len; /* gone: the hang-up is handled on read */
			}
			break;
		}
		done += (size_t)n;
	}
	memmove(client->out, client->out + done, client->out_len - done);
	client->out_len -= done;
	bool waiting = client->out_len > 0;
	if (waiting != client->waiting_to_write) {
		client->waiting_to_write = waiting;
		wl_event_source_fd_update(client->source,
			WL_EVENT_READABLE | (waiting ? WL_EVENT_WRITABLE : 0));
	}
}

static void client_write(struct ts_ipc_client *client, const char *line) {
	if (client->closing) {
		return;
	}
	size_t len = strlen(line) + 1; /* with its newline */
	size_t need = client->out_len + len;
	if (need > IPC_QUEUE_MAX) {
		wlr_log(WLR_INFO, "Disconnecting a control client that stopped reading");
		client->closing = true;
		client->out_len = 0;
		shutdown(client->fd, SHUT_RDWR);
		return;
	}
	if (need > client->out_cap) {
		size_t cap = client->out_cap ? client->out_cap : 4096;
		while (cap < need) {
			cap *= 2;
		}
		char *out = realloc(client->out, cap);
		if (out == NULL) {
			wlr_log(WLR_ERROR, "Out of memory");
			return;
		}
		client->out = out;
		client->out_cap = cap;
	}
	memcpy(client->out + client->out_len, line, len - 1);
	client->out[client->out_len + len - 1] = '\n';
	client->out_len = need;
	client_flush(client);
}

static void client_destroy(struct ts_ipc_client *client) {
	wl_event_source_remove(client->source);
	close(client->fd);
	wl_list_remove(&client->link);
	free(client->out);
	free(client);
}

void ipc_broadcast(struct ts_server *server, const char *json_line) {
	struct ts_ipc_client *client, *tmp;
	wl_list_for_each_safe(client, tmp, &server->ipc_clients, link) {
		if (client->subscribed) {
			client_write(client, json_line);
		}
	}
}

/* One screen's workspaces with windows, and those with a window that needs
 * attention, as JSON number lists ("1,3"). Four bytes per workspace is the
 * most a number and its comma can be, so these always fit whole. */
#define WS_LIST_LEN (TS_WORKSPACES * 4 + 1)

struct workspace_lists {
	char occupied[WS_LIST_LEN];
	char urgent[WS_LIST_LEN];
};

static void workspace_lists(struct ts_server *server, struct ts_output *output,
		struct workspace_lists *lists) {
	int current = output ? output->workspace : 1;
	bool occupied[TS_WORKSPACES + 1] = {0};
	bool urgent[TS_WORKSPACES + 1] = {0};
	struct ts_view *view;
	wl_list_for_each(view, &server->views, link) {
		if (view->mapped && view->output == output) {
			occupied[view->workspace] = true;
			if (view->urgent && view->workspace != current) {
				urgent[view->workspace] = true;
			}
		}
	}
	size_t o = 0, u = 0;
	lists->occupied[0] = lists->urgent[0] = '\0';
	for (int i = 1; i <= TS_WORKSPACES; i++) {
		if (occupied[i]) {
			o = buf_append(lists->occupied, sizeof(lists->occupied), o, "%s%d",
				o ? "," : "", i);
		}
		if (urgent[i]) {
			u = buf_append(lists->urgent, sizeof(lists->urgent), u, "%s%d",
				u ? "," : "", i);
		}
	}
}

/* The state of the screen in use, plus each screen's own workspaces (for the
 * bar on that screen). Built as long as it needs to be, like outputs_json:
 * a long window title or a fourth screen can then never cut the line in
 * half, which would leave the bar with text it cannot read. The caller frees
 * the result (NULL if there is no memory for it). */
static char *state_text(struct ts_server *server) {
	struct ts_output *focused = output_focused(server);
	struct workspace_lists lists;
	workspace_lists(server, focused, &lists);

	char *text = NULL;
	size_t size = 0;
	FILE *f = open_memstream(&text, &size);
	if (f == NULL) {
		return NULL;
	}
	fprintf(f, "{\"event\":\"state\",\"workspace\":%d,\"workspaces\":%d,\"occupied\":[%s],"
		"\"urgent\":[%s],\"outputs\":[",
		focused ? focused->workspace : 1, TS_WORKSPACES, lists.occupied, lists.urgent);
	bool first = true;
	struct ts_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct workspace_lists own;
		workspace_lists(server, output, &own);
		char name[64];
		json_escape(name, sizeof(name), output->wlr_output->name);
		fprintf(f, "%s{\"name\":\"%s\",\"workspace\":%d,\"occupied\":[%s],\"urgent\":[%s]}",
			first ? "" : ",", name, output->workspace, own.occupied, own.urgent);
		first = false;
	}

	char title[512] = "", app[256] = "";
	/* A locked screen does not say what is behind it. */
	if (server->focused_view && !server->locked) {
		json_escape(title, sizeof(title), view_title(server->focused_view));
		json_escape(app, sizeof(app), view_app_id(server->focused_view));
	}
	fprintf(f, "],\"title\":\"%s\",\"app_id\":\"%s\",\"locked\":%s,"
		"\"theme\":\"%s\",\"night_light\":%s,\"keep_awake\":%s,\"compact\":%s}",
		title, app, server->locked ? "true" : "false",
		server->theme.dark ? "dark" : "light", server->night_active ? "true" : "false",
		server->keep_awake ? "true" : "false",
		focused && output_is_compact(focused) ? "true" : "false");
	fclose(f);
	return text;
}

/* FNV-1a: tells whether a client already has this exact state. */
static uint64_t text_hash(const char *text) {
	uint64_t hash = 1469598103934665603ULL;
	for (; *text; text++) {
		hash ^= (unsigned char)*text;
		hash *= 1099511628211ULL;
	}
	return hash;
}

/* Many changes leave the state as it was (a window that isn't focused gets
 * a new title, the same window is focused again); only real changes are
 * sent. */
void ipc_send_state(struct ts_server *server) {
	if (wl_list_empty(&server->ipc_clients)) {
		return;
	}
	char *text = state_text(server);
	if (text == NULL) {
		return;
	}
	uint64_t hash = text_hash(text);
	struct ts_ipc_client *client, *tmp;
	wl_list_for_each_safe(client, tmp, &server->ipc_clients, link) {
		if (client->subscribed && client->state_hash != hash) {
			client->state_hash = hash;
			client_write(client, text);
		}
	}
	free(text);
}

void config_reload(struct ts_server *server) {
	config_load(server);
	theme_from_config(server);
	deco_forget_corners(server);
	keyboard_apply_config(server);
	pointers_apply_config(server);
	outputs_apply_config(server);
	struct ts_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		float bg[4] = { server->theme.background.r, server->theme.background.g,
			server->theme.background.b, 1.0f };
		if (output->background) {
			wlr_scene_rect_set_color(output->background, bg);
		}
	}
	wallpaper_update(server);
	views_redraw_frames(server);
	arrange_all(server);
	lock_arrange(server);
	night_light_update(server, true);
	idle_reset(server);
	ipc_broadcast(server, "{\"event\":\"reload\"}");
	ipc_send_state(server);
}

static void handle_command(struct ts_ipc_client *client, char *line) {
	struct ts_server *server = client->server;
	char *arg = strchr(line, ' ');
	if (arg) {
		*arg++ = '\0';
		while (*arg == ' ') {
			arg++;
		}
	}
	const char *ok = "{\"ok\":true}";
	struct ts_view *focused = server->focused_view;

	/* While the screen is locked this socket can be reached by any program
	 * of yours that is still running, so it may only be watched, not used to
	 * start something, move windows around, or end the session. */
	if (server->locked && strcmp(line, "subscribe") != 0 && strcmp(line, "state") != 0 &&
			strcmp(line, "outputs") != 0 && strcmp(line, "version") != 0) {
		client_write(client, "{\"ok\":false,\"error\":\"the screen is locked\"}");
		return;
	}

	if (strcmp(line, "subscribe") == 0) {
		client->subscribed = true;
		char *text = state_text(server);
		if (text != NULL) {
			client->state_hash = text_hash(text);
			client_write(client, text);
			free(text);
		}
		return;
	} else if (strcmp(line, "outputs") == 0) {
		char *json = outputs_json(server);
		client_write(client, json ? json : "{\"outputs\":[]}");
		free(json);
		return;
	} else if (strcmp(line, "state") == 0) {
		char *text = state_text(server);
		if (text != NULL) {
			client_write(client, text);
			free(text);
		}
		return;
	} else if (strcmp(line, "workspace") == 0 && arg) {
		/* A second word names the screen (the bar on that screen sends it);
		 * without it, the screen in use. */
		char *screen = strchr(arg, ' ');
		if (screen) {
			*screen++ = '\0';
			while (*screen == ' ') {
				screen++;
			}
		}
		struct ts_output *output = screen && *screen ? output_by_name(server, screen)
			: output_focused(server);
		if (output == NULL) {
			client_write(client, "{\"ok\":false,\"error\":\"no such screen\"}");
			return;
		}
		if (strcmp(arg, "next") == 0) {
			workspace_step_output(output, 1);
		} else if (strcmp(arg, "prev") == 0 || strcmp(arg, "previous") == 0) {
			workspace_step_output(output, -1);
		} else {
			workspace_switch_output(output, atoi(arg));
		}
	} else if (strcmp(line, "focus") == 0 && arg) {
		uint32_t id = (uint32_t)strtoul(arg, NULL, 10);
		if (server->switcher_active) {
			for (int i = 0; i < server->switcher_count; i++) {
				if (server->switcher_ids[i] == id) {
					server->switcher_sel = i;
				}
			}
			switcher_finish(server, true);
		} else {
			view_focus_id(server, id);
		}
	} else if (strcmp(line, "night-light") == 0 && arg) {
		night_light_set(server, strcmp(arg, "toggle") == 0 ? !server->night_active
			: strcmp(arg, "on") == 0);
	} else if (strcmp(line, "keep-awake") == 0 && arg) {
		idle_set_keep_awake(server, strcmp(arg, "toggle") == 0 ? !server->keep_awake
			: strcmp(arg, "on") == 0);
		ipc_send_state(server);
	} else if (strcmp(line, "help") == 0) {
		ipc_broadcast(server, "{\"event\":\"key\",\"action\":\"help\"}");
	} else if (strcmp(line, "move-to-workspace") == 0 && arg) {
		if (focused) {
			view_move_to_workspace(focused, atoi(arg));
		}
	} else if (strcmp(line, "exec") == 0) {
		/* Removed in 1.8.0. It started any program, as the logged-in user, at
		 * the request of any program running as that user - including one the
		 * person had confined with a sandbox. Nothing in the desktop used it:
		 * the terminal, files and browser keys run the commands in
		 * tessera.conf. A refusal that says so is worth more than "unknown
		 * command", which would read as a typo. */
		wlr_log(WLR_INFO, "Refused a removed exec request: %s", arg ? arg : "");
		client_write(client,
				"{\"ok\":false,\"error\":\"exec was removed in 1.8.0: it let any "
				"program of yours run any command. Run the command in a terminal; "
				"the terminal, files and browser keys run what tessera.conf "
				"names\"}");
		return;
	} else if (strcmp(line, "close") == 0) {
		view_close(focused);
	} else if (strcmp(line, "fullscreen") == 0) {
		if (focused) {
			view_set_fullscreen(focused, !focused->fullscreen);
		}
	} else if (strcmp(line, "float") == 0) {
		if (focused) {
			view_set_floating(focused, !focused->floating);
		}
	} else if (strcmp(line, "lock") == 0) {
		lock_engage(server);
	} else if (strcmp(line, "reload") == 0) {
		config_reload(server);
	} else if (strcmp(line, "exit") == 0 || strcmp(line, "logout") == 0) {
		client_write(client, ok);
		wl_display_terminate(server->display);
		return;
	} else if (strcmp(line, "dpms") == 0 && arg) {
		output_set_dpms(server, strcmp(arg, "off") != 0);
	} else if (strcmp(line, "version") == 0) {
		client_write(client, "{\"version\":\"" TESSERA_VERSION "\"}");
		return;
	} else {
		client_write(client, "{\"ok\":false,\"error\":\"unknown command\"}");
		return;
	}
	client_write(client, ok);
}

static int client_readable(int fd, uint32_t mask, void *data) {
	struct ts_ipc_client *client = data;
	if (mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR)) {
		client_destroy(client);
		return 0;
	}
	if (mask & WL_EVENT_WRITABLE) {
		client_flush(client);
	}
	if (!(mask & WL_EVENT_READABLE)) {
		return 0;
	}
	ssize_t n = read(fd, client->buf + client->len, sizeof(client->buf) - client->len - 1);
	if (n <= 0) {
		if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
			return 0;
		}
		client_destroy(client);
		return 0;
	}
	client->len += n;
	client->buf[client->len] = '\0';
	/* Where each request ends is decided by ipc_line.c, which is fuzzed; what
	 * to do with a request is decided here. */
	char line[TS_IPC_LINE_MAX];
	for (;;) {
		size_t consumed = 0;
		enum ipc_line_result result = ipc_line_next(client->buf, client->len,
				&client->split, line, sizeof(line), &consumed);
		if (consumed == 0) {
			break;
		}
		memmove(client->buf, client->buf + consumed, client->len - consumed);
		client->len -= consumed;
		if (result == IPC_LINE_READY) {
			handle_command(client, line);
		} else if (result == IPC_LINE_TOO_LONG) {
			client_write(client, "{\"ok\":false,\"error\":\"request too long\"}");
		}
	}
	if (client->len >= sizeof(client->buf) - 1) {
		/* The request does not fit: refuse it and skip the rest of it. */
		if (!client->split.discarding) {
			client_write(client, "{\"ok\":false,\"error\":\"request too long\"}");
		}
		client->split.discarding = true;
		client->len = 0;
	}
	return 0;
}

static int server_readable(int fd, uint32_t mask, void *data) {
	struct ts_server *server = data;
	int cfd = accept(fd, NULL, NULL);
	if (cfd < 0) {
		return 0;
	}
	fcntl(cfd, F_SETFD, FD_CLOEXEC);
	fcntl(cfd, F_SETFL, O_NONBLOCK);
	struct ts_ipc_client *client = calloc(1, sizeof(*client));
	if (client == NULL) {
		wlr_log(WLR_ERROR, "Out of memory");
		close(cfd);
		return 0;
	}
	client->server = server;
	client->fd = cfd;
	client->source = wl_event_loop_add_fd(server->loop, cfd, WL_EVENT_READABLE,
		client_readable, client);
	wl_list_insert(&server->ipc_clients, &client->link);
	return 0;
}

void ipc_init(struct ts_server *server) {
	wl_list_init(&server->ipc_clients);
	if (!socket_path(server->ipc_path, sizeof(server->ipc_path), server->socket_name)) {
		wlr_log(WLR_ERROR, "XDG_RUNTIME_DIR is not set; the control socket is turned off");
		return;
	}
	unlink(server->ipc_path);

	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (fd < 0) {
		wlr_log_errno(WLR_ERROR, "Could not create the control socket");
		return;
	}
	struct sockaddr_un addr = { .sun_family = AF_UNIX };
	snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", server->ipc_path);
	/* Only this user may connect: the socket can start programs. */
	mode_t old_mask = umask(0177);
	int bound = bind(fd, (struct sockaddr *)&addr, sizeof(addr));
	umask(old_mask);
	if (bound < 0 || listen(fd, 8) < 0) {
		wlr_log_errno(WLR_ERROR, "Could not listen on %s", server->ipc_path);
		close(fd);
		return;
	}
	server->ipc_fd = fd;
	server->ipc_source = wl_event_loop_add_fd(server->loop, fd, WL_EVENT_READABLE,
		server_readable, server);
	setenv("TESSERA_SOCK", server->ipc_path, true);
}

void ipc_finish(struct ts_server *server) {
	struct ts_ipc_client *client, *tmp;
	wl_list_for_each_safe(client, tmp, &server->ipc_clients, link) {
		client_destroy(client);
	}
	if (server->ipc_source) {
		wl_event_source_remove(server->ipc_source);
	}
	if (server->ipc_fd >= 0) {
		close(server->ipc_fd);
		unlink(server->ipc_path);
	}
}

/* `tessera msg ...` */
int ipc_client_main(int argc, char **argv) {
	if (argc < 1) {
		fprintf(stderr, "Usage: tessera msg COMMAND [ARGUMENT]\n"
			"Commands: workspace N|next|prev [SCREEN], move-to-workspace N, focus ID,\n"
			"          close, fullscreen, float, lock, reload, logout, exit, state, outputs,\n"
			"          subscribe, version, dpms on|off, night-light on|off|toggle,\n"
			"          keep-awake on|off|toggle, help,\n"
			"          exec\n"
			"\n"
			"exec was removed in 1.8.0. It ran any command as you at the request of\n"
			"anything running as you, which is how a confined program left its\n"
			"confinement. Run the command in a terminal instead; the terminal, files\n"
			"and browser keys run the commands named in tessera.conf.\n");
		return 1;
	}
	/* The request is one line: the words separated by spaces. */
	char line[TS_IPC_LINE_MAX];
	size_t o = 0;
	for (int i = 0; i < argc; i++) {
		int n = snprintf(line + o, sizeof(line) - o, "%s%s", i ? " " : "", argv[i]);
		if (n < 0 || (size_t)n >= sizeof(line) - o - 1) {
			fprintf(stderr, "The command is too long\n");
			return 1;
		}
		o += (size_t)n;
	}
	line[o++] = '\n';

	/* Where to find the desktop. The runtime folder is the truth about where its
	 * socket is, so it is looked at first. Otherwise any program of
	 * yours could set TESSERA_SOCK and point `tessera msg` - and the bar - at a
	 * desktop of its own, whose answers about what is open, or whether the screen
	 * is locked, would look exactly like the real ones. The variable is still
	 * honoured when the folder has no socket in it, which is how the window
	 * manager tells the programs it starts where it put its own, and how a test
	 * aims at a desktop of its own. */
	char path[108];
	char in_folder[108];
	const char *env = getenv("TESSERA_SOCK");
	bool derived = socket_path(in_folder, sizeof(in_folder), getenv("WAYLAND_DISPLAY"));
	if (derived && access(in_folder, F_OK) == 0) {
		snprintf(path, sizeof(path), "%s", in_folder);
	} else if (env && env[0]) {
		/* Checked, not silently cut short: a truncated path connects
		 * nowhere and would be reported as "not running", which sends
		 * the reader to restart a desktop that is perfectly well. */
		int pn = snprintf(path, sizeof(path), "%s", env);
		if (pn < 0 || (size_t)pn >= sizeof(path)) {
			fprintf(stderr, "The socket path in TESSERA_SOCK is too long\n");
			return 1;
		}
	} else if (derived) {
		fprintf(stderr, "Tessera does not seem to be running (%s)\n", in_folder);
		return 1;
	} else {
		fprintf(stderr, "XDG_RUNTIME_DIR is not set, so Tessera can't be reached\n");
		return 1;
	}
	struct sockaddr_un addr = { .sun_family = AF_UNIX };
	snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path);
	int fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0 || connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
		fprintf(stderr, "Tessera does not seem to be running (%s)\n", path);
		if (fd >= 0) {
			close(fd);
		}
		return 1;
	}
	if (write(fd, line, o) < 0) {
		close(fd);
		return 1;
	}
	bool follow = strcmp(argv[0], "subscribe") == 0;
	char buf[4096];
	ssize_t n;
	int status = 0;
	while ((n = read(fd, buf, sizeof(buf) - 1)) > 0) {
		buf[n] = '\0';
		fputs(buf, stdout);
		fflush(stdout);
		if (strstr(buf, "\"ok\":false")) {
			status = 1;
		}
		if (!follow && strchr(buf, '\n')) {
			break;
		}
	}
	close(fd);
	return status;
}
