/*
 * dev88: model-free test of the checkpoint store (redlite_native_statecache.c, --state-dir of both native servers and of
 * redlite-generate): when a file under a checkpoint's name counts as stored, a checkpoint above the size limit, and the
 * temporary files of writers that were killed. The engine is a stub whose state is 1 KiB per token.
 */
#define _DARWIN_C_SOURCE 1

#include "redlite_native_statecache.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

/* ---- the stub engine ---- */
enum { CHUNK = 16, VOCAB = 4, KIB = 1024, HEADER = 48 };   /* HEADER: the file's header; the ids follow it */
static const rl_engine_info stub_info = {.vocab = VOCAB};
const rl_engine_info *rl_engine_info_get(const rl_engine *e) { (void)e; return &stub_info; }
uint64_t rl_engine_model_tag(const rl_engine *e) { (void)e; return 7u; }
uint32_t rl_engine_prefill_batch(const rl_engine *e) { (void)e; return CHUNK; }
uint64_t rl_engine_state_bytes(const rl_engine *e, uint32_t n) { (void)e; return (uint64_t)n * KIB; }
int rl_engine_reset(rl_engine *e, rl_engine_backend b, char *error, size_t cap) { (void)e; (void)b; (void)error; (void)cap; return 1; }
static uint32_t position;
int rl_engine_prefill(rl_engine *e, rl_engine_backend b, const uint32_t *t, uint32_t n, float *logits, rl_engine_step_stats *s, char *error, size_t cap) {
    (void)e; (void)b; (void)t; (void)s; (void)error; (void)cap;
    memset(logits, 0, VOCAB * sizeof(float));
    position += n;
    return 1;
}
static int put(FILE *f, uint64_t n) { while (n && fputc(1, f) != EOF) --n; return n == 0; }
int rl_engine_state_write(rl_engine *e, rl_engine_backend b, FILE *f, char *error, size_t cap) { (void)e; (void)b; (void)error; (void)cap; return put(f, (uint64_t)position * KIB); }
int rl_engine_state_read(rl_engine *e, rl_engine_backend b, FILE *f, uint32_t n, char *error, size_t cap) { (void)e; (void)b; (void)f; (void)error; (void)cap; position = n; return 1; }

/* ---- helpers ---- */
#define CHECK(cond, ...) do { if (!(cond)) { fprintf(stderr, "statecache offline test failed: line %d: ", __LINE__); fprintf(stderr, __VA_ARGS__); fprintf(stderr, "\n"); return 1; } } while (0)

static uint64_t key_bytes(void *ctx, uint32_t n) { (void)ctx; return (uint64_t)n * KIB; }
static rl_statekey key(void) {
    rl_statekey k = {.model_tag = 9u, .chunk = 512u, .vocab = VOCAB, .extra = 0u, .bytes = key_bytes, .ctx = NULL};
    memcpy(k.magic, "RLTESTV1", 8);
    return k;
}

static int count(const char *dir, const char *part) {
    int n = 0;
    DIR *d = opendir(dir);
    for (struct dirent *de; d && (de = readdir(d)) != NULL;) n += strstr(de->d_name, part) != NULL;
    if (d) closedir(d);
    return n;
}

static void empty(const char *dir) {
    DIR *d = opendir(dir);
    for (struct dirent *de; d && (de = readdir(d)) != NULL;) {
        char p[4096];
        snprintf(p, sizeof(p), "%s/%s", dir, de->d_name);
        if (de->d_name[0] != '.') unlink(p);
    }
    if (d) closedir(d);
}

/* as q4_state_store: 1 when a file was written, 0 when the checkpoint is there already, -1 on a failure */
static int store(const rl_statecache *c, const rl_statekey *k, const uint32_t *ids, uint32_t n) {
    char path[4096], tmp[4200];
    if (rl_statecache_has(c, k, ids, n, 0u)) return 0;
    FILE *f = rl_statecache_create(c, k, ids, n, 0u, tmp, sizeof(tmp), path, sizeof(path));
    return f && rl_statecache_commit(c, f, tmp, path, put(f, k->bytes(k->ctx, n))) ? 1 : -1;
}

static int patch(const char *path, off_t at) {   /* flips the byte at `at` */
    FILE *f = fopen(path, "r+b");
    int c = EOF;
    const int ok = f && fseeko(f, at, SEEK_SET) == 0 && (c = fgetc(f)) != EOF && fseeko(f, at, SEEK_SET) == 0 && fputc(c ^ 1, f) != EOF;
    return f && fclose(f) == 0 && ok;
}

/* ---- a file under a checkpoint's name that is not this checkpoint is replaced; one that is, is not written again ---- */
static int replaced_test(const char *dir) {
    static const char *const what[] = {"another extra word (--mtp)", "another chunk (--batch)", "another build", "a damaged id list", "a file cut short",
                                       "an empty file", "a dangling link"};
    const rl_statecache c = {dir, 0u};
    uint32_t ids[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    int bad = 0;
    for (int i = 0; i < 7; ++i) {
        empty(dir);
        rl_statekey k = key();
        char path[4096], best[4096];
        rl_statecache_path(&c, &k, ids, 8u, path, sizeof(path));
        CHECK(store(&c, &k, ids, 8u) == 1, "first store");
        if (i == 0) k.extra = 64u;
        else if (i == 1) k.chunk = 1024u;
        else if (i == 2) CHECK(patch(path, 16), "patch");   /* the build tag follows the magic and the model tag */
        else if (i == 3) CHECK(patch(path, HEADER + 4), "patch");
        else if (i == 4) CHECK(truncate(path, HEADER + 32 + 100) == 0, "truncate");
        else if (i == 5) CHECK(truncate(path, 0) == 0, "truncate");
        else CHECK(unlink(path) == 0 && symlink("/nonexistent/x", path) == 0, "symlink");
        const int wrote = store(&c, &k, ids, 8u);
        const uint32_t found = rl_statecache_find(&c, &k, ids, 8u, best, sizeof(best));
        FILE *f = rl_statecache_open(path, &k, 8u, 0u);
        if (wrote != 1 || found != 8u || !f || count(dir, ".rlst") != 1) {
            fprintf(stderr, "statecache offline test failed: line %d: %s: store %d (1 expected), find %u (8 expected), %s\n", __LINE__, what[i], wrote, found, f ? "opens" : "does not open");
            bad = 1;
        }
        if (f) fclose(f);
        struct stat a, b;
        CHECK(bad || (stat(path, &a) == 0 && store(&c, &k, ids, 8u) == 0 && stat(path, &b) == 0 && a.st_ino == b.st_ino), "a valid checkpoint was written again");
    }
    return bad;
}

/* ---- a checkpoint above the limit is not written and removes nothing ---- */
static int limit_test(const char *dir) {
    empty(dir);
    const uint64_t one = HEADER + CHUNK * 4u + VOCAB * 4u + CHUNK * KIB;   /* header, ids, logits, state */
    rl_statecache c = {dir, 3u * one};
    rl_engine *e = (rl_engine *)(void *)&c;   /* the stub never looks at it */
    uint32_t ids[4 * CHUNK] = {0}, loaded, saved;
    float logits[VOCAB];
    char error[256], log[4096], out[4096] = "";
    for (uint32_t i = 1; i <= 3u; ++i) {
        ids[0] = i; position = 0;
        CHECK(rl_statecache_prefill(e, RL_BACKEND_GPU, &c, ids, CHUNK, logits, NULL, &loaded, &saved, error, sizeof(error)) && saved == CHUNK, "small checkpoint %u", i);
    }
    CHECK(count(dir, ".rlst") == 3, "three checkpoints of exactly the limit together: %d files", count(dir, ".rlst"));
    snprintf(log, sizeof(log), "%s/log", dir);
    const int keep = dup(2), fd = open(log, O_RDWR | O_CREAT | O_TRUNC, 0600);
    CHECK(keep >= 0 && fd >= 0 && dup2(fd, 2) == 2, "stderr");
    int ran = 1;
    uint32_t saved_any = 0;
    for (uint32_t i = 4; i <= 5u; ++i) {   /* two requests: one line */
        ids[0] = i; position = 0;
        ran = ran && rl_statecache_prefill(e, RL_BACKEND_GPU, &c, ids, 4u * CHUNK, logits, NULL, &loaded, &saved, error, sizeof(error));
        saved_any |= saved;
    }
    fflush(stderr);
    dup2(keep, 2);
    close(keep);
    const ssize_t got = pread(fd, out, sizeof(out) - 1u, 0);
    close(fd);
    CHECK(ran && got >= 0, "prefill with an oversized checkpoint");
    CHECK(count(dir, ".rlst") == 3 && saved_any == 0, "an oversized checkpoint: %d files (3 expected), saved %u (0 expected)", count(dir, ".rlst"), saved_any);
    const char *first = strstr(out, "not stored");
    CHECK(first && !strstr(first + 1, "not stored"), "the reason must be logged once: %s", out);

    /* the edge with the logits, which sit between the ids and the state of a Qwen3 checkpoint */
    empty(dir);
    for (uint32_t room = 0; room < 2u; ++room) {
        c.max_bytes = one - room;
        ids[0] = 10u + room; position = 0;
        const int done = rl_statecache_prefill(e, RL_BACKEND_GPU, &c, ids, CHUNK, logits, NULL, &loaded, &saved, error, sizeof(error));
        ids[0] = 10u;   /* the first one must be there both times */
        rl_statekey ek = key();   /* the engine's */
        memcpy(ek.magic, "RLSTATE1", 8);
        ek.model_tag = 7u; ek.chunk = CHUNK;
        CHECK(done && saved == (room ? 0u : CHUNK) && count(dir, ".rlst") == 1 && rl_statecache_has(&c, &ek, ids, CHUNK, VOCAB * 4u),
              "an engine checkpoint with %u bytes too little room: saved %u, %d files", room, saved, count(dir, ".rlst"));
    }

    /* the edge, on the interface the Qwen4 server uses: a file of the limit's size is stored, one byte less room and it is not */
    const rl_statekey k = key();
    char path[4096], tmp[4200];
    empty(dir);
    c.max_bytes = HEADER + 8u * 4u + 8u * KIB;
    CHECK(store(&c, &k, ids, 8u) == 1 && count(dir, ".rlst") == 1, "a checkpoint of exactly the limit");
    c.max_bytes--;
    ids[0]++;
    errno = 0;
    CHECK(!rl_statecache_create(&c, &k, ids, 8u, 0u, tmp, sizeof(tmp), path, sizeof(path)) && errno == EFBIG, "one byte above the limit: errno %d", errno);
    CHECK(count(dir, ".rlst") == 1, "a refused checkpoint must leave no file and delete none");
    return 0;
}

/* ---- the temporary file of a dead writer goes at the next trim, every other one stays; in a folder others can write, all stay ---- */
static int leftover_test(const char *dir) {
    const pid_t child = fork();
    if (child == 0) _exit(0);
    CHECK(child > 0 && waitpid(child, NULL, 0) == child, "fork");
    char dead[64], live[64];
    snprintf(dead, sizeof(dead), "0011223344556677-8899aabbccddeeff.rlst.%d.tmp", (int)child);
    snprintf(live, sizeof(live), "0011223344556677-8899aabbccddeeff.rlst.%d.tmp", (int)getpid());
    const char *const names[] = {live, "a.rlst.x.tmp", "a.rlst..tmp", "a.rlst.-5.tmp", "a.rlst.0.tmp", "a.rlst.12x.tmp", "a.rlst.99999999999999999999.tmp", "notes.tmp", "a.rlst", dead};
    enum { N = sizeof(names) / sizeof(names[0]) };
    int bad = 0;
    static const uint64_t limits[] = {0u, 1u << 20, 1u};
    for (int k = 0; k < 3; ++k) {
        const int shared = k == 2;   /* a.rlst alone is above this limit */
        const rl_statecache c = {dir, limits[k]};
        empty(dir);
        for (int i = 0; i < N; ++i) {
            char p[4096];
            snprintf(p, sizeof(p), "%s/%s", dir, names[i]);
            FILE *f = fopen(p, "wb");
            CHECK(f && put(f, 2u) && fclose(f) == 0, "cannot write %s", p);
        }
        CHECK(!shared || chmod(dir, 0770) == 0, "chmod");
        rl_statecache_trim(&c);
        CHECK(!shared || chmod(dir, 0700) == 0, "chmod");
        for (int i = 0; i < N; ++i) {
            char p[4096];
            snprintf(p, sizeof(p), "%s/%s", dir, names[i]);
            const int there = access(p, F_OK) == 0, want = shared || names[i] != dead;
            if (there != want) { fprintf(stderr, "statecache offline test failed: line %d: limit %d%s: %s is %s\n", __LINE__, (int)limits[k], shared ? ", folder 0770" : "", names[i], there ? "still there" : "gone"); bad = 1; }
        }
    }
    return bad;
}

int main(void) {
    char dir[1024];
    const char *t = getenv("TMPDIR");
    snprintf(dir, sizeof(dir), "%s/redlite-statecache.XXXXXX", t && *t ? t : "/tmp");
    if (!mkdtemp(dir)) { perror("mkdtemp"); return 1; }
    const int bad = replaced_test(dir) + limit_test(dir) + leftover_test(dir);
    empty(dir);
    rmdir(dir);
    if (!bad) printf("redlite-statecache offline test: OK (files replaced under a checkpoint's name, the size limit, leftovers of killed writers)\n");
    return bad != 0;
}
