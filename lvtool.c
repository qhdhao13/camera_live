/* lvtool: enable live view, trigger autofocus, save before/after preview frames. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <gphoto2/gphoto2-camera.h>
#include <gphoto2/gphoto2-context.h>
#include <gphoto2/gphoto2-file.h>

static void quiet(GPContext *ctx, const char *msg, void *data) {
    (void)ctx; (void)data;
    if (strstr(msg, "failed")) fprintf(stderr, "[lib] %s", msg);
}

static int save_preview(Camera *cam, GPContext *ctx, const char *path) {
    CameraFile *f;
    gp_file_new(&f);
    int r = gp_camera_capture_preview(cam, f, ctx);
    if (r == GP_OK) gp_file_save(f, path);
    gp_file_free(f);
    return r;
}

static void trigger(Camera *cam, GPContext *ctx, const char *name, const char *sval) {
    CameraWidget *root = NULL, *w = NULL;
    if (gp_camera_get_config(cam, &root, ctx) != GP_OK) return;
    if (gp_widget_get_child_by_name(root, name, &w) == GP_OK) {
        int rc;
        CameraWidgetType wt = GP_WIDGET_TEXT;
        gp_widget_get_type(w, &wt);
        if (wt == GP_WIDGET_TOGGLE) {
            int one = 1;
            gp_widget_set_value(w, &one);
            rc = gp_camera_set_single_config(cam, name, w, ctx);
        } else {
            gp_widget_set_value(w, sval);
            rc = gp_camera_set_single_config(cam, name, w, ctx);
        }
        printf("set %s=%s -> %d\n", name, sval, rc);
    } else {
        printf("widget %s not found\n", name);
    }
    gp_widget_free(root);
}

int main(int argc, char **argv) {
    const char *prefix = argc > 1 ? argv[1] : "/tmp/af";
    const char *afmode = argc > 2 ? argv[2] : "autofocusdrive";

    GPContext *ctx = gp_context_new();
    gp_context_set_error_func(ctx, quiet, NULL);
    gp_context_set_message_func(ctx, quiet, NULL);
    Camera *cam;
    gp_camera_new(&cam);
    if (gp_camera_init(cam, ctx) != GP_OK) { fprintf(stderr, "init failed\n"); return 1; }

    trigger(cam, ctx, "viewfinder", "1");
    usleep(300000);
    for (int i = 0; i < 3; i++) { save_preview(cam, ctx, "/tmp/af_warm.jpg"); usleep(120000); }

    char p1[512], p2[512];
    snprintf(p1, sizeof(p1), "%s_before.jpg", prefix);
    snprintf(p2, sizeof(p2), "%s_after.jpg", prefix);
    int r = save_preview(cam, ctx, p1);
    printf("before frame -> %d\n", r);

    if (strcmp(afmode, "half") == 0) {
        trigger(cam, ctx, "eosremoterelease", "Press Half");
        usleep(1200000);
        trigger(cam, ctx, "eosremoterelease", "Release Half");
    } else {
        trigger(cam, ctx, afmode, "1");
    }
    usleep(1500000);
    for (int i = 0; i < 2; i++) { save_preview(cam, ctx, "/tmp/af_warm2.jpg"); usleep(150000); }
    r = save_preview(cam, ctx, p2);
    printf("after frame -> %d\n", r);

    gp_camera_exit(cam, ctx);
    gp_camera_free(cam);
    gp_context_unref(ctx);
    return 0;
}
