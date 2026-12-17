/* Claude Monitor: Claude Code plan usage on Flipper Zero, over USB only.
 * Adapted from Codex Monitor by Dr. Mosfet (MIT, see LICENSE-CodexMonitor), itself
 * adapted from cobanov/kota (MIT, see LICENSE-Kota). Bluetooth removed: the PC
 * companion (kota_usb.py) talks to the "claude_meter" CLI command over USB serial.
 *
 * Protocol, one CLI line per call:
 *   claude_meter poll                 -> "METER READY" or "METER R" (OK was pressed)
 *   claude_meter Q1 s% s_reset s_mins w% w_reset w_mins   -> "METER OK"
 *   claude_meter E1                   -> "METER OK" (host could not read usage)
 */
#include <furi.h>
#include <gui/gui.h>
#include <cli/cli.h>
#include <notification/notification_messages.h>
#include <stdlib.h>
#include <string.h>

#define STALE_S 330 /* host pushes every 120 s; allow two misses */

typedef struct {
    bool has_data;
    int16_t session_pct;
    int16_t week_pct;
    uint32_t session_reset_s;
    uint32_t week_reset_s;
    uint32_t received_tick;
    uint32_t session_mins;
    uint32_t week_mins;
} Usage;

typedef struct {
    Gui* gui;
    NotificationApp* notifications;
    ViewPort* view_port;
    FuriMessageQueue* input_queue;
    FuriMutex* mutex;
    CliRegistry* cli;
    uint32_t started_tick;
    volatile uint32_t last_poll_tick;
    volatile bool polled;
    volatile bool failed;
    volatile bool remaining;
    volatile bool refreshing;
    uint32_t refresh_tick;
    Usage usage;
} Meter;

static uint32_t clamp_u32(long v, long max) {
    if(v < 0) return 0;
    if(v > max) return (uint32_t)max;
    return (uint32_t)v;
}

static bool meter_parse_line(Meter* app, const char* line) {
    if(strcmp(line, "E1") == 0) {
        app->failed = true;
        app->refreshing = false;
        return true;
    }
    if(strncmp(line, "Q1 ", 3) != 0) return false;
    const char* p = line + 3;
    long v[6];
    for(int i = 0; i < 6; i++) {
        char* end;
        v[i] = strtol(p, &end, 10);
        if(end == p) return false;
        p = end;
    }
    while(*p == ' ' || *p == '\r') p++;
    if(*p) return false;
    if(v[0] < -1 || v[0] > 100 || v[3] < -1 || v[3] > 100) return false;
    furi_mutex_acquire(app->mutex, FuriWaitForever);
    app->usage.session_pct = v[0];
    app->usage.session_reset_s = clamp_u32(v[1], 2592000);
    app->usage.session_mins = clamp_u32(v[2], 43200);
    app->usage.week_pct = v[3];
    app->usage.week_reset_s = clamp_u32(v[4], 2592000);
    app->usage.week_mins = clamp_u32(v[5], 43200);
    app->usage.received_tick = furi_get_tick();
    app->usage.has_data = true;
    furi_mutex_release(app->mutex);
    app->failed = false;
    app->refreshing = false;
    return true;
}

static void meter_cli(PipeSide* pipe, FuriString* args, void* context) {
    UNUSED(pipe);
    Meter* app = context;
    const char* line = furi_string_get_cstr(args);
    app->last_poll_tick = furi_get_tick();
    app->polled = true;
    if(strcmp(line, "poll") == 0) {
        printf("\r\nMETER %s\r\n", app->refreshing ? "R" : "READY");
    } else if(meter_parse_line(app, line)) {
        printf("\r\nMETER OK\r\n");
    } else {
        printf("\r\nMETER BAD\r\n");
    }
}

/* ── drawing ──────────────────────────────────────────────── */

static void format_duration(char* out, size_t size, uint32_t s) {
    uint32_t m = s / 60;
    if(m >= 24 * 60) {
        snprintf(out, size, "%lud %luh", (unsigned long)(m / 1440), (unsigned long)((m % 1440) / 60));
    } else if(m >= 60) {
        snprintf(out, size, "%luh %02lum", (unsigned long)(m / 60), (unsigned long)(m % 60));
    } else if(m > 0) {
        snprintf(out, size, "%lum", (unsigned long)m);
    } else {
        snprintf(out, size, "now");
    }
}

static const char* window_label(uint32_t minutes, const char* fallback) {
    if(minutes == 300) return "Session";
    if(minutes == 10080) return "Week";
    return fallback;
}

static void draw_meter(Canvas* c, int y, const char* label, int pct, uint32_t reset,
                       bool remaining, bool expired) {
    char text[24];
    canvas_set_font(c, FontSecondary);
    canvas_draw_str(c, 3, y, label);
    if(pct < 0) {
        canvas_draw_str_aligned(c, 124, y, AlignRight, AlignBottom, "not available");
        canvas_draw_rframe(c, 3, y + 3, 121, 7, 2);
        return;
    }
    format_duration(text, sizeof(text), reset);
    if(expired) snprintf(text, sizeof(text), "sync needed");
    canvas_draw_str_aligned(c, 89, y, AlignRight, AlignBottom, text);
    int value = remaining ? 100 - pct : pct;
    snprintf(text, sizeof(text), "%d%%", value);
    canvas_set_font(c, FontPrimary);
    canvas_draw_str_aligned(c, 125, y + 1, AlignRight, AlignBottom, text);
    canvas_draw_rframe(c, 3, y + 3, 121, 7, 2);
    int fill = (117 * value) / 100;
    if(fill) canvas_draw_box(c, 5, y + 5, fill, 3);
    canvas_set_color(c, ColorWhite);
    for(int i = 1; i < 4; i++) canvas_draw_line(c, 3 + 121 * i / 4, y + 5, 3 + 121 * i / 4, y + 7);
    canvas_set_color(c, ColorBlack);
}

static void meter_draw(Canvas* c, void* context) {
    Meter* app = context;
    uint32_t hz = furi_kernel_get_tick_frequency();
    canvas_clear(c);
    if(furi_get_tick() - app->started_tick < 2 * hz) {
        canvas_set_font(c, FontPrimary);
        canvas_draw_str_aligned(c, 64, 30, AlignCenter, AlignBottom, "CLAUDE MONITOR");
        canvas_draw_line(c, 34, 36, 94, 36);
        canvas_set_font(c, FontSecondary);
        canvas_draw_str_aligned(c, 64, 50, AlignCenter, AlignBottom, "USB");
        return;
    }
    furi_mutex_acquire(app->mutex, FuriWaitForever);
    Usage u = app->usage;
    furi_mutex_release(app->mutex);
    uint32_t age = u.has_data ? (furi_get_tick() - u.received_tick) / hz : 0;
    bool linked = app->polled && furi_get_tick() - app->last_poll_tick < 10 * hz;

    canvas_draw_rbox(c, 0, 0, 128, 13, 2);
    canvas_set_color(c, ColorWhite);
    canvas_set_font(c, FontPrimary);
    canvas_draw_str(c, 4, 10, "CLAUDE");
    canvas_set_font(c, FontSecondary);
    const char* status = app->failed ? "API ERROR" : app->refreshing ? "SYNC..." :
        !linked ? "OFFLINE" : !u.has_data ? "LINKED" : age > STALE_S ? "STALE" : "LIVE";
    canvas_draw_str_aligned(c, 123, 10, AlignRight, AlignBottom, status);
    canvas_set_color(c, ColorBlack);

    if(!u.has_data) {
        canvas_set_font(c, FontPrimary);
        canvas_draw_str_aligned(c, 64, 30, AlignCenter, AlignCenter,
                                app->failed ? "Check Claude login" : "Waiting for PC");
        canvas_set_font(c, FontSecondary);
        canvas_draw_str_aligned(c, 64, 43, AlignCenter, AlignCenter, "Run Start Kota USB.cmd");
    } else {
        uint32_t sr = u.session_reset_s > age ? u.session_reset_s - age : 0;
        uint32_t wr = u.week_reset_s > age ? u.week_reset_s - age : 0;
        draw_meter(c, 25, window_label(u.session_mins, "Limit 1"), u.session_pct, sr, app->remaining, sr == 0);
        draw_meter(c, 46, window_label(u.week_mins, "Limit 2"), u.week_pct, wr, app->remaining, wr == 0);
    }
    canvas_set_font(c, FontSecondary);
    canvas_draw_str(c, 3, 63, "OK sync");
    canvas_draw_str_aligned(c, 125, 63, AlignRight, AlignBottom, app->remaining ? "<> LEFT" : "<> USED");
}

static void meter_input(InputEvent* event, void* context) {
    Meter* app = context;
    furi_message_queue_put(app->input_queue, event, 0);
}

/* ── entry ────────────────────────────────────────────────── */

int32_t claude_meter_app(void* p) {
    UNUSED(p);
    Meter* app = malloc(sizeof(Meter));
    memset(app, 0, sizeof(Meter));
    app->started_tick = furi_get_tick();
    app->remaining = true;
    app->notifications = furi_record_open(RECORD_NOTIFICATION);
    notification_message_block(app->notifications, &sequence_display_backlight_enforce_on);
    notification_message(app->notifications, &sequence_display_backlight_on);
    app->mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    app->input_queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    app->view_port = view_port_alloc();
    view_port_draw_callback_set(app->view_port, meter_draw, app);
    view_port_input_callback_set(app->view_port, meter_input, app);
    app->gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(app->gui, app->view_port, GuiLayerFullscreen);

    app->cli = furi_record_open(RECORD_CLI);
    cli_registry_add_command(app->cli, "claude_meter", CliCommandFlagParallelSafe, meter_cli, app);

    InputEvent event;
    while(true) {
        if(furi_message_queue_get(app->input_queue, &event, 1000) == FuriStatusOk) {
            if(event.key == InputKeyBack && event.type == InputTypeShort) break;
            if((event.key == InputKeyLeft || event.key == InputKeyRight) && event.type == InputTypeShort)
                app->remaining = !app->remaining;
            if(event.key == InputKeyOk && event.type == InputTypeShort && app->polled) {
                app->refreshing = true; /* host sees "METER R" on its next poll */
                app->refresh_tick = furi_get_tick();
            }
        }
        if(app->refreshing &&
           furi_get_tick() - app->refresh_tick > 15 * furi_kernel_get_tick_frequency()) {
            app->refreshing = false;
        }
        view_port_update(app->view_port); /* tick the countdowns */
    }

    cli_registry_delete_command(app->cli, "claude_meter");
    furi_record_close(RECORD_CLI);
    gui_remove_view_port(app->gui, app->view_port);
    furi_record_close(RECORD_GUI);
    view_port_free(app->view_port);
    furi_message_queue_free(app->input_queue);
    furi_mutex_free(app->mutex);
    notification_message_block(app->notifications, &sequence_display_backlight_enforce_auto);
    notification_message_block(app->notifications, &sequence_display_backlight_on);
    furi_record_close(RECORD_NOTIFICATION);
    free(app);
    return 0;
}
