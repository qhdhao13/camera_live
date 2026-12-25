/* Stream Canon EOS live view preview frames as MJPEG to stdout.
 * Cleanly releases the PTP session on SIGTERM/SIGINT or when the player exits. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <errno.h>
#include <stdint.h>
#include <gphoto2/gphoto2-camera.h>
#include <gphoto2/gphoto2-context.h>
#include <gphoto2/gphoto2-file.h>

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static uint64_t now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)ts.tv_nsec / 1000ULL;
}

static int g_framed = 0;

static double t_start;
static volatile sig_atomic_t g_stop = 0;
static void on_sig(int sig) { (void)sig; g_stop = 1; }

static void logmsg(const char *m) {
    fprintf(stderr, "[%7.2f] %s", now() - t_start, m);
}

static void quiet_err(GPContext *ctx, const char *msg, void *data) {
    (void)ctx; (void)data;
    if (strstr(msg, "Camera Not Ready") || strstr(msg, "failed")) {
        fprintf(stderr, "[%7.2f] ERR %s", now() - t_start, msg);
    }
}

static int enable_liveview(Camera *cam, GPContext *ctx) {
    CameraWidget *root = NULL, *sec = NULL, *w = NULL;
    if (gp_camera_get_config(cam, &root, ctx) != GP_OK) return -1;
    int rc = -1;
    if (gp_widget_get_child_by_name(root, "actions", &sec) == GP_OK &&
        gp_widget_get_child_by_name(sec, "viewfinder", &w) == GP_OK) {
        int one = 1;
        gp_widget_set_value(w, &one);
        rc = gp_camera_set_single_config(cam, "viewfinder", w, ctx);
    }
    gp_widget_free(root);
    return rc;
}

int main(void) {
    t_start = now();
    signal(SIGPIPE, SIG_IGN);
    const char *fr = getenv("LV_FRAMED");
    if (fr && fr[0] && fr[0] != '0') g_framed = 1;
    signal(SIGTERM, on_sig);
    signal(SIGINT, on_sig);

    GPContext *ctx = gp_context_new();
    gp_context_set_error_func(ctx, quiet_err, NULL);
    gp_context_set_message_func(ctx, quiet_err, NULL);

    Camera *cam;
    gp_camera_new(&cam);
    int r = gp_camera_init(cam, ctx);
    if (r < GP_OK) {
        logmsg("camera init failed\n");
        gp_camera_free(cam);
        gp_context_unref(ctx);
        return 1;
    }
    r = enable_liveview(cam, ctx);
    logmsg(r == GP_OK ? "live view enabled\n" : "live view enable failed\n");

    long ok = 0, fail = 0, ok_win = 0;
    double t_last = now();
    while (!g_stop) {
        CameraFile *f;
        gp_file_new(&f);
        r = gp_camera_capture_preview(cam, f, ctx);
        if (r == GP_OK) {
            const char *data;
            unsigned long size;
            if (gp_file_get_data_and_size(f, &data, &size) == GP_OK && size > 0) {
                int wr = 0;
                if (g_framed) {
                    uint32_t sz = (uint32_t)size;
                    uint64_t ts = now_us();
                    if (fwrite(&sz, 1, 4, stdout) != 4 ||
                        fwrite(&ts, 1, 8, stdout) != 8) wr = -1;
                }
                if (wr == 0 && (fwrite(data, 1, size, stdout) != size || fflush(stdout) != 0))
                    wr = -1;
                if (wr != 0) {
                    gp_file_free(f);
                    break; /* player went away */
                }
                ok++; ok_win++;
            }
        } else {
            fail++;
            if (fail % 20 == 1) {
                enable_liveview(cam, ctx);
                usleep(200000);
            }
        }
        gp_file_free(f);

        double t = now();
        if (t - t_last >= 5.0) {
            fprintf(stderr, "[%7.2f] fps=%.1f ok=%ld fail=%ld\n",
                    t - t_start, ok_win / (t - t_last), ok, fail);
            ok_win = 0;
            t_last = t;
        }
    }
    logmsg("shutting down\n");
    gp_camera_exit(cam, ctx);
    gp_camera_free(cam);
    gp_context_unref(ctx);
    return 0;
}
