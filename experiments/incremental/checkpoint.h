/* In Situ TeX standalone TeXpresso adapter. Each suspended parent holds the
 * entire interpreter, including unfinished paragraphs, floats and DVI buffers.
 * The controller may resume only from an unchanged input prefix. */
#include <errno.h>
#include <sys/wait.h>

#define PT_LIMIT 64
static struct {
    char *name;
    FILE *stream;
    long consumed;
    bool read;
} pt_sources[PT_LIMIT];
static struct {
    FILE *stream;
    long position;
} pt_outputs[PT_LIMIT];

static int pt_channel = -1, pt_count, pt_depth, pt_last_page = -2;
static long pt_begin;
static bool pt_active;

static void pt_init(void)
{
    if (!getenv("PAGETEX_FD") || !getenv("PAGETEX_BEGIN") ||
        !getenv("PAGETEX_FILES")) return;
    pt_channel = atoi(getenv("PAGETEX_FD"));
    pt_begin = atol(getenv("PAGETEX_BEGIN"));
    char *s = getenv("PAGETEX_FILES");
    while (s && pt_count < PT_LIMIT)
        pt_sources[pt_count++].name = strsep(&s, "\n");
}

static void pt_open_input(FILE *f, const char *path)
{
    if (!f || pt_channel < 0) return;
    if (!strncmp(path, "./", 2)) path += 2;
    for (int i=0; i<pt_count; i++) {
        if (strcmp(path, pt_sources[i].name)) continue;
        if (pt_sources[i].stream) _exit(81);
        pt_sources[i].stream = f;
        return;
    }
}

static void pt_close_input(FILE *f)
{
    for (int i=0; i<pt_count; i++) {
        if (f != pt_sources[i].stream) continue;
        if (pt_sources[i].read) pt_sources[i].consumed = -1;
        pt_sources[i].stream = NULL;
    }
}

static FILE *pt_open_output(FILE *f)
{
    if (!f || pt_channel < 0) return f;
    for (int i=0; i<PT_LIMIT; i++) {
        if (!pt_outputs[i].stream) {
            pt_outputs[i].stream = f;
            return f;
        }
    }
    _exit(82);
}

static void pt_close_output(FILE *f)
{
    for (int i=0; i<PT_LIMIT; i++)
        if (pt_outputs[i].stream == f) pt_outputs[i].stream = NULL;
}

static void pt_restore(void)
{
    /* Stdio read-ahead can include text that the user just changed.
     * Reopen active inputs instead of seeking inside the stale buffer. */
    for (int i=0; i<pt_count; i++) {
        FILE *f = pt_sources[i].stream;
        if (f && (freopen(pt_sources[i].name, "rb", f) != f ||
                  fseek(f, pt_sources[i].consumed, SEEK_SET))) _exit(83);
    }
    for (int i=0; i<PT_LIMIT; i++) {
        FILE *f = pt_outputs[i].stream;
        long pos = pt_outputs[i].position;
        if (f && (ftruncate(fileno(f), pos) || fseek(f, pos, SEEK_SET))) _exit(84);
    }
}

void pt_line(FILE *current, int pages)
{
    if (pt_channel < 0) return;
    int index = 0;
    while (index < pt_count && current != pt_sources[index].stream) index++;
    if (index == pt_count) return;
    bool first_line = !pt_sources[index].read;
    pt_sources[index].read = true;
    if (pt_depth >= 18) return;
    if (!index && ftell(current) >= pt_begin) pt_active = true;
    if (!pt_active || (!first_line && pages < pt_last_page+2)) return;
    pt_last_page = pages;
    if (fflush(NULL)) _exit(85);
    dprintf(pt_channel, "P %d", pages);
    for (int i=0; i<pt_count; i++) {
        if (pt_sources[i].stream) {
            if (pt_sources[i].consumed < 0) _exit(86);
            pt_sources[i].consumed = ftell(pt_sources[i].stream);
            if (pt_sources[i].consumed < 0) _exit(86);
        }
        dprintf(pt_channel, " %ld", pt_sources[i].consumed);
    }
    dprintf(pt_channel, "\n");
    for (int i=0; i<PT_LIMIT; i++) {
        FILE *f = pt_outputs[i].stream;
        if (f && (pt_outputs[i].position = ftell(f)) < 0) _exit(87);
    }
    pt_depth++;
    for (;;) {
        pid_t pid = fork();
        if (pid < 0) _exit(88);
        if (!pid) return;
        int status;
        while (waitpid(pid, &status, 0) < 0)
            if (errno != EINTR) _exit(89);
        if (!WIFEXITED(status) || WEXITSTATUS(status)) _exit(90);
        char cmd;
        if (read(pt_channel, &cmd, 1) != 1 || cmd != 'R') _exit(0);
        pt_restore();
    }
}

static void pt_done(int ok, int pages)
{
    if (pt_channel < 0) return;
    if (fflush(NULL)) _exit(91);
    unsigned long long seen = 0;
    for (int i=0; i<pt_count; i++)
        if (pt_sources[i].read) seen |= 1ULL << i;
    dprintf(pt_channel, "D %d %d %llu\n", ok, pages, seen);
    _exit(0);
}
