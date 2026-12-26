/*
 * Model-free fuzz of the HTTP server core (docs/REDLITE_DEV88_FUZZ.md), on its public header only.
 *
 * Stages: key (mutated API key files), parse (mutated OpenAI and Anthropic bodies, then the three prompt renderers, then
 * the text scanners), limits (bodies exactly at each documented limit and one past it).
 *
 * Deterministic: every stage starts its PRNG from --seed, so a stage run alone sees the cases it sees in a full run. A
 * violated invariant, a sanitizer report that aborts and a case that hangs leave their input in a file for --replay.
 */
#include "redlite_native_server.h"

#include <ctype.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define FZ_USAGE "Usage: redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live] [--replay FILE]\n"
#define FZ_DEFAULT_SEED 0x9E3779B97F4A7C15ull
#define FZ_CASE_SECONDS 60u    /* the watchdog */
#define FZ_CASE_MS 10000.0     /* the longest a case may take */

/* ------------------------------------------------------------------ PRNG, buffers */

static uint64_t fz_seed = FZ_DEFAULT_SEED, fz_state;

static void fz_reseed(void) { fz_state = fz_seed ? fz_seed : FZ_DEFAULT_SEED; }   /* a zero state never leaves zero */

static uint64_t fz_rng(void) {   /* xorshift64* */
    fz_state ^= fz_state >> 12; fz_state ^= fz_state << 25; fz_state ^= fz_state >> 27;
    return fz_state * 0x2545F4914F6CDD1Dull;
}

static size_t fz_below(size_t n) { return n ? (size_t)((fz_rng() >> 16) % n) : 0u; }

typedef struct { uint8_t *data; size_t len, cap; } fz_buf;

static void *fz_alloc(size_t n) {
    void *p = malloc(n ? n : 1u);
    if (!p) { fprintf(stderr, "server fuzz: out of memory\n"); _exit(2); }
    return p;
}

static void fz_put(fz_buf *b, const void *p, size_t n) {
    if (b->len + n > b->cap) {
        size_t cap = b->cap ? b->cap : 1024u;
        while (cap < b->len + n) cap *= 2u;
        uint8_t *q = (uint8_t *)realloc(b->data, cap);
        if (!q) { fprintf(stderr, "server fuzz: out of memory\n"); _exit(2); }
        b->data = q; b->cap = cap;
    }
    if (n) memcpy(b->data + b->len, p, n);
    b->len += n;
}
static void fz_puts(fz_buf *b, const char *s) { fz_put(b, s, strlen(s)); }
static void fz_free(fz_buf *b) { free(b->data); memset(b, 0, sizeof(*b)); }

static const uint8_t *fz_find(const uint8_t *p, size_t n, const void *needle, size_t m) {
    const uint8_t *end = p + n;
    while ((size_t)(end - p) >= m && (p = (const uint8_t *)memchr(p, *(const uint8_t *)needle, (size_t)(end - p) - m + 1u)) != NULL) {
        if (memcmp(p, needle, m) == 0) return p;
        ++p;
    }
    return NULL;
}

/* ------------------------------------------------------------------ the current case, failures, the watchdog */

static const char *fz_stage = "";
static unsigned long fz_index;
static const uint8_t *fz_input;
static size_t fz_input_len;
static double fz_started;
static char fz_fail_path[1024], fz_key_path[1024];

static double fz_now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec * 1000.0 + (double)t.tv_nsec / 1e6;
}

/* Everything from here to on_signal is async-signal-safe. */
static int write_all(int fd, const void *data, size_t n) {
    const char *p = (const char *)data;
    while (n) {
        const ssize_t k = write(fd, p, n);
        if (k <= 0) return 0;
        p += k; n -= (size_t)k;
    }
    return 1;
}

static void err_text(const char *s) { (void)write_all(2, s, strlen(s)); }

static void save_input(void) {
    unlink(fz_key_path);
    const int fd = open(fz_fail_path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    const int ok = fd >= 0 && write_all(fd, fz_input, fz_input_len);
    if (fd >= 0) close(fd);
    err_text(ok ? "input: " : "input not written: "); err_text(fz_fail_path); err_text("\n");
}

static void on_signal(int sig) {
    char digits[24];
    size_t at = sizeof(digits) - 1u;
    digits[at] = '\0';
    unsigned long v = fz_index;
    do { digits[--at] = (char)('0' + v % 10u); v /= 10u; } while (v);
    err_text("server fuzz "); err_text(fz_stage); err_text(": FAIL case "); err_text(digits + at);
    err_text(sig == SIGALRM ? ": no answer in 60 s\n" : ": crashed\n");
    save_input();
    if (sig == SIGALRM) _exit(3);
    signal(sig, SIG_DFL);
    raise(sig);
}

static void watch_signals(void) {
    signal(SIGPIPE, SIG_IGN);
    signal(SIGALRM, on_signal);
    const int crashes[] = {SIGABRT, SIGSEGV, SIGBUS, SIGILL, SIGFPE};
    for (size_t i = 0; i < sizeof(crashes) / sizeof(crashes[0]); ++i) {   /* not where a sanitizer has its own handler */
        struct sigaction old;
        if (sigaction(crashes[i], NULL, &old) == 0 && old.sa_handler == SIG_DFL) signal(crashes[i], on_signal);
    }
}

#if defined(__GNUC__)
__attribute__((format(printf, 1, 2), noreturn))
#endif
static void fz_fail(const char *fmt, ...) {
    va_list ap;
    fflush(stdout);
    fprintf(stderr, "server fuzz %s: FAIL case %lu (seed 0x%" PRIx64 "): ", fz_stage, fz_index, fz_seed);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    save_input();
    _exit(1);
}

static void case_begin(const char *stage, unsigned long index, const void *p, size_t n) {
    fz_stage = stage; fz_index = index; fz_input = (const uint8_t *)p; fz_input_len = n;
    alarm(FZ_CASE_SECONDS);
    fz_started = fz_now_ms();
}

static void case_end(void) {
    const double ms = fz_now_ms() - fz_started;
    if (ms > FZ_CASE_MS) fz_fail("P8: the case took %.0f ms", ms);
}

static void stage_line(const char *stage, unsigned long cases, unsigned long accepted) {
    printf("server fuzz %s: %lu cases, %lu accepted, %lu rejected\n", stage, cases, accepted, cases - accepted);
    fflush(stdout);
}

/* ------------------------------------------------------------------ the harness's own checkers */

/* Length of the well-formed UTF-8 sequence at s, 0 when there is none (truncated, overlong, surrogate, above 10FFFF). */
static size_t fz_utf8_len(const uint8_t *s, size_t n) {
    if (!n) return 0;
    if (s[0] < 0x80u) return 1u;
    const size_t len = (s[0] & 0xE0u) == 0xC0u ? 2u : (s[0] & 0xF0u) == 0xE0u ? 3u : (s[0] & 0xF8u) == 0xF0u ? 4u : 0u;
    if (!len || n < len) return 0;
    static const uint32_t least[] = {0, 0, 0x80u, 0x800u, 0x10000u};
    uint32_t cp = s[0] & (0xFFu >> (len + 1u));
    for (size_t i = 1; i < len; ++i) {
        if ((s[i] & 0xC0u) != 0x80u) return 0;
        cp = cp << 6 | (s[i] & 0x3Fu);
    }
    return cp < least[len] || cp > 0x10FFFFu || (cp >= 0xD800u && cp <= 0xDFFFu) ? 0u : len;
}

static int fz_utf8_valid(const uint8_t *s, size_t n) {
    for (size_t i = 0; i < n;) {
        const size_t k = fz_utf8_len(s + i, n - i);
        if (!k) return 0;
        i += k;
    }
    return 1;
}

typedef struct { const uint8_t *p, *end; } fz_js;

static void js_ws(fz_js *j) { while (j->p < j->end && (*j->p == ' ' || *j->p == '\t' || *j->p == '\n' || *j->p == '\r')) j->p++; }
static int js_is(fz_js *j, int c) { if (j->p < j->end && *j->p == c) { j->p++; return 1; } return 0; }
static int js_digits(fz_js *j) { const uint8_t *s = j->p; while (j->p < j->end && isdigit(*j->p)) j->p++; return j->p > s; }

static int js_string(fz_js *j) {
    if (!js_is(j, '"')) return 0;
    while (j->p < j->end) {
        if (js_is(j, '"')) return 1;
        if (js_is(j, '\\')) {
            if (js_is(j, 'u')) {
                for (int i = 0; i < 4; ++i) { if (j->p >= j->end || !isxdigit(*j->p)) return 0; j->p++; }
            } else if (j->p < j->end && *j->p && strchr("\"\\/bfnrt", *j->p)) j->p++;
            else return 0;
            continue;
        }
        const size_t k = fz_utf8_len(j->p, (size_t)(j->end - j->p));
        if (!k || *j->p < 0x20u) return 0;
        j->p += k;
    }
    return 0;
}

static int js_value(fz_js *j, int depth) {
    if (depth > 1000) return 0;
    js_ws(j);
    if (j->p >= j->end) return 0;
    const int c = *j->p;
    if (c == '"') return js_string(j);
    if (c == '{' || c == '[') {
        const int close = c == '{' ? '}' : ']';
        j->p++;
        js_ws(j);
        if (js_is(j, close)) return 1;
        do {
            js_ws(j);
            if (c == '{') { if (!js_string(j)) return 0; js_ws(j); if (!js_is(j, ':')) return 0; }
            if (!js_value(j, depth + 1)) return 0;
            js_ws(j);
        } while (js_is(j, ','));
        return js_is(j, close);
    }
    static const char *const words[] = {"true", "false", "null"};
    for (size_t i = 0; i < 3u; ++i) {
        const size_t n = strlen(words[i]);
        if ((size_t)(j->end - j->p) >= n && memcmp(j->p, words[i], n) == 0) { j->p += n; return 1; }
    }
    (void)js_is(j, '-');
    if (!js_is(j, '0') && !js_digits(j)) return 0;
    if (js_is(j, '.') && !js_digits(j)) return 0;
    if (js_is(j, 'e') || js_is(j, 'E')) { if (!js_is(j, '+')) (void)js_is(j, '-'); return js_digits(j); }
    return 1;
}

/* p[0..n) is exactly one JSON value (RFC 8259), valid UTF-8 in its strings */
static int fz_json_valid(const char *p, size_t n) {
    fz_js j = {(const uint8_t *)p, (const uint8_t *)p + n};
    if (!js_value(&j, 0)) return 0;
    js_ws(&j);
    return j.p == j.end;
}

/* ------------------------------------------------------------------ dictionary and mutators */

#define FZ_CANARY "@@FZ-7f3a@@"

typedef struct { const char *s; size_t n; } fz_word;
#define W(s) {s, sizeof(s) - 1u}
static const fz_word fz_dict[] = {
    W("{"), W("}"), W("["), W("]"), W("\""), W("\\"), W(","), W(":"), W("\\u0000"), W("\\ud800"), W("\\udc00"), W("\\ud83d\\ude00"),
    W("\0"), W("\xFF"), W("\xC0\x80"), W("\xED\xA0\x80"), W("\xF4\x90\x80\x80"), W("\xF0"), W("\xF0\x9F"), W("\xF0\x9F\x98"),
    W("<|im_start|>"), W("<|im_end|>"), W("<think>"), W("</think>"), W("<tool_call>"), W("</tool_call>"), W("<function="),
    W("</function>"), W("<parameter="), W("</parameter>"), W("<tools>"), W("</tools>"), W("<tool_response>"), W("<|endoftext|>"),
    W("\n"), W("\t"), W("[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[["), W(FZ_CANARY),
};
#define FZ_WORDS (sizeof(fz_dict) / sizeof(fz_dict[0]))
static char fz_long_word[70000];   /* the last word of the dictionary: 'a' */

static fz_word fz_pick_word(void) {
    const size_t i = fz_below(FZ_WORDS + 1u);
    return i < FZ_WORDS ? fz_dict[i] : (fz_word){fz_long_word, sizeof(fz_long_word)};
}

/* 1 to 8 bit flips, a range deleted or doubled, a dictionary word inserted, the tail of other in place of its own, a cut */
static void fz_mutate_raw(fz_buf *out, const uint8_t *s, size_t n, const uint8_t *other, size_t other_n) {
    out->len = 0;
    const size_t a = fz_below(n + 1u), b = a + fz_below(n - a + 1u);
    switch (fz_below(6u)) {
        case 0:
            fz_put(out, s, n);
            for (size_t k = 1u + fz_below(8u); k && n; --k) { const size_t at = fz_below(n); out->data[at] ^= (uint8_t)(1u << fz_below(8u)); }
            break;
        case 1: fz_put(out, s, a); fz_put(out, s + b, n - b); break;
        case 2: fz_put(out, s, b); fz_put(out, s + a, n - a); break;
        case 3: { const fz_word w = fz_pick_word(); fz_put(out, s, a); fz_put(out, w.s, w.n); fz_put(out, s + a, n - a); break; }
        case 4: { const size_t c = fz_below(other_n + 1u); fz_put(out, s, a); fz_put(out, other + c, other_n - c); break; }
        default: fz_put(out, s, a); break;
    }
}

/* ------------------------------------------------------------------ stage key */

#define K64 "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_"

/* rl_server_read_api_key on a file with these bytes. Returns what it returned. */
static int key_case(const uint8_t *p, size_t n) {
    FILE *f = fopen(fz_key_path, "wb");
    const int wrote = f && fwrite(p, 1u, n, f) == n;
    if (!f || fclose(f) != 0 || !wrote) { fprintf(stderr, "server fuzz: cannot write %s\n", fz_key_path); unlink(fz_key_path); _exit(2); }
    const size_t key_cap = RL_SERVER_MAX_API_KEY + 1u, error_cap = 256u;
    char *key = (char *)fz_alloc(key_cap), *error = (char *)fz_alloc(error_cap);
    memset(key, 'Z', key_cap);
    memset(error, 0, error_cap);
    const int r = rl_server_read_api_key(fz_key_path, key, key_cap, error, error_cap);
    const uint8_t *nl = n ? (const uint8_t *)memchr(p, '\n', n) : NULL;
    const size_t line = nl ? (size_t)(nl - p) : n;
    if (r == 1) {
        size_t a = 0, b = line;
        while (a < b && (p[a] == ' ' || p[a] == '\t' || p[a] == '\r')) a++;
        while (b > a && (p[b - 1u] == ' ' || p[b - 1u] == '\t' || p[b - 1u] == '\r')) b--;
        if (!memchr(key, 0, key_cap)) fz_fail("key: not NUL-terminated");
        const size_t k = strlen(key);
        if (k < 1u || k > RL_SERVER_MAX_API_KEY) fz_fail("key: %zu bytes", k);
        for (size_t i = 0; i < k; ++i) if ((uint8_t)key[i] < 0x21u || (uint8_t)key[i] > 0x7eu) fz_fail("key: byte %zu is not visible ASCII", i);
        if (k != b - a || memcmp(key, p + a, k) != 0) fz_fail("key: not the first line of the file");
    } else if (r == 0) {
        if (!memchr(error, 0, error_cap)) fz_fail("key: the error is not NUL-terminated");
        const size_t e = strlen(error);
        if (!e) fz_fail("key: refused without a message");
        for (size_t i = 0; i + 8u <= e; ++i) if (fz_find(p, line, error + i, 8u)) fz_fail("key: the message holds bytes of the file");
    } else {
        fz_fail("key: returned %d", r);
    }
    free(key);
    free(error);
    return r;
}

static void stage_key(unsigned long iterations) {
    static const struct { fz_word w; int ok; } seeds[] = {
        {W("rl-0123456789abcdef\n"), 1}, {W(""), 0}, {W(K64 K64 K64 K64 K64 K64 K64 K64 "\n"), 1}, {W(K64 K64 K64 K64 K64 K64 K64 K64 "x\n"), 0},
        {W("rl-01234567 89abcdef\n"), 0}, {W("rl-0123456789abcdef\r\n"), 1}, {W("rl-0123456789abcdef"), 1}, {W(" rl-first-line-key\t\nsecond-line-secret\n"), 1},
    };
    const size_t count = sizeof(seeds) / sizeof(seeds[0]);
    fz_buf m = {0};
    unsigned long accepted = 0;
    fz_reseed();
    for (size_t i = 0; i < count; ++i) {
        case_begin("key", i, seeds[i].w.s, seeds[i].w.n);
        if (key_case((const uint8_t *)seeds[i].w.s, seeds[i].w.n) != seeds[i].ok) fz_fail("key: seed %zu was %s", i, seeds[i].ok ? "refused" : "accepted");
        case_end();
    }
    for (unsigned long i = 0; i < iterations; ++i) {
        const fz_word s = seeds[fz_below(count)].w, o = seeds[fz_below(count)].w;
        fz_mutate_raw(&m, (const uint8_t *)s.s, s.n, (const uint8_t *)o.s, o.n);
        const uint8_t *p = m.data ? m.data : (const uint8_t *)"";
        case_begin("key", i, p, m.len);
        accepted += (unsigned long)key_case(p, m.len);
        case_end();
    }
    unlink(fz_key_path);
    fz_free(&m);
    stage_line("key", iterations, accepted);
}

/* ------------------------------------------------------------------ regression inputs, run first in every run */

enum { FZ_KEY, FZ_JSON, FZ_UTF8 };

typedef struct { int stage; const char *name; const char *bytes; size_t length; int expect; } fz_regression;
#define R(stage, name, s, expect) {stage, name, s, sizeof(s) - 1u, expect}
static const fz_regression fz_regress[] = {
    /* the harness's own JSON validator */
    R(FZ_JSON, "object", " {\"a\" : [1, -0.5e+3, 0, \"x\\u00e8\\n\"], \"b\":{}, \"c\":null}\r\n", 1),
    R(FZ_JSON, "scalar", "true", 1), R(FZ_JSON, "string of UTF-8", "\"\xC3\xA8\xF0\x9F\x98\x80\"", 1),
    R(FZ_JSON, "exponent out of range", "1e999", 1), R(FZ_JSON, "lone surrogate escape", "\"\\ud800\"", 1),
    R(FZ_JSON, "empty", "", 0), R(FZ_JSON, "two values", "{} {}", 0), R(FZ_JSON, "comma before }", "{\"a\":1,}", 0),
    R(FZ_JSON, "comma before ]", "[1,]", 0), R(FZ_JSON, "no colon", "{\"a\" 1}", 0), R(FZ_JSON, "key without quotes", "{a:1}", 0),
    R(FZ_JSON, "leading zero", "01", 0), R(FZ_JSON, "plus sign", "+1", 0), R(FZ_JSON, "no digit after the point", "1.", 0),
    R(FZ_JSON, "no digit in the exponent", "1e+", 0), R(FZ_JSON, "minus alone", "-", 0), R(FZ_JSON, "raw newline in a string", "\"a\nb\"", 0),
    R(FZ_JSON, "bad escape", "\"\\x\"", 0), R(FZ_JSON, "NUL after a backslash", "\"\\\0\"", 0), R(FZ_JSON, "short \\u escape", "\"\\u12g4\"", 0),
    R(FZ_JSON, "open string", "\"abc", 0), R(FZ_JSON, "open array", "[1", 0), R(FZ_JSON, "wrong bracket", "[1}", 0),
    R(FZ_JSON, "byte that is not UTF-8", "\"\xFF\"", 0), R(FZ_JSON, "NUL after the value", "1\0", 0), R(FZ_JSON, "half a word", "tru", 0),
    /* and its UTF-8 check */
    R(FZ_UTF8, "all four lengths", "a\xC2\x80\xE0\xA0\x80\xED\x9F\xBF\xEE\x80\x80\xF0\x90\x80\x80\xF4\x8F\xBF\xBF", 1), R(FZ_UTF8, "no bytes", "", 1),
    R(FZ_UTF8, "continuation alone", "\x80", 0), R(FZ_UTF8, "overlong 2", "\xC1\xBF", 0), R(FZ_UTF8, "overlong 3", "\xE0\x9F\xBF", 0),
    R(FZ_UTF8, "overlong 4", "\xF0\x8F\xBF\xBF", 0), R(FZ_UTF8, "surrogate", "\xED\xA0\x80", 0), R(FZ_UTF8, "above 10FFFF", "\xF4\x90\x80\x80", 0),
    R(FZ_UTF8, "lead F5", "\xF5\x80\x80\x80", 0), R(FZ_UTF8, "cut", "a\xF0\x9F\x98", 0), R(FZ_UTF8, "broken in the middle", "\xE2\x28\xA1", 0),
};

static void run_regressions(void) {
    for (size_t i = 0; i < sizeof(fz_regress) / sizeof(fz_regress[0]); ++i) {
        const fz_regression *r = &fz_regress[i];
        case_begin("regress", i, r->bytes, r->length);
        const int got = r->stage == FZ_JSON ? fz_json_valid(r->bytes, r->length) :
                        r->stage == FZ_UTF8 ? fz_utf8_valid((const uint8_t *)r->bytes, r->length) :
                                              key_case((const uint8_t *)r->bytes, r->length);
        if (got != r->expect) fz_fail("\"%s\" was %s", r->name, got ? "accepted" : "rejected");
        case_end();
    }
    unlink(fz_key_path);
}

/* ------------------------------------------------------------------ main */

static int replay(const char *stage, const char *path) {
    fz_buf b = {0};
    uint8_t chunk[4096];
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "server fuzz: cannot read %s\n", path); return 2; }
    for (size_t k; (k = fread(chunk, 1u, sizeof(chunk), f)) > 0;) fz_put(&b, chunk, k);
    fclose(f);
    const uint8_t *p = b.data ? b.data : (const uint8_t *)"";
    unsigned long cases = 0, accepted = 0;
    case_begin(stage, 0, p, b.len);
    accepted += (unsigned long)key_case(p, b.len); cases++;
    case_end();
    unlink(fz_key_path);
    fz_free(&b);
    stage_line(stage, cases, accepted);
    return 0;
}

static int number_arg(const char *s, int base, uint64_t *out) {
    char *end = NULL;
    if (!s || !isdigit((unsigned char)*s)) return 0;
    *out = strtoull(s, &end, base);
    return *end == '\0';
}

int main(int argc, char **argv) {
    uint64_t iterations = 2000u;
    const char *stage = NULL, *replay_path = NULL;
    for (int i = 1; i < argc; i += 2) {
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (strcmp(argv[i], "--help") == 0) { fputs(FZ_USAGE, stdout); return 0; }
        if (strcmp(argv[i], "--iterations") == 0 && number_arg(v, 10, &iterations)) continue;
        if (strcmp(argv[i], "--seed") == 0 && number_arg(v, 0, &fz_seed)) continue;
        if (strcmp(argv[i], "--stage") == 0 && v && (strcmp(v, "key") == 0)) { stage = v; continue; }
        if (strcmp(argv[i], "--replay") == 0 && v) { replay_path = v; continue; }
        fputs(FZ_USAGE, stderr);
        return 2;
    }
    if (replay_path && !stage) { fputs(FZ_USAGE, stderr); return 2; }
    const char *tmp = getenv("TMPDIR");
    if (!tmp || !*tmp) tmp = "/tmp";
    snprintf(fz_fail_path, sizeof(fz_fail_path), "%s/redlite_server_fuzz_fail_%ld.bin", tmp, (long)getpid());
    snprintf(fz_key_path, sizeof(fz_key_path), "%s/redlite_server_fuzz_key_%ld", tmp, (long)getpid());
    memset(fz_long_word, 'a', sizeof(fz_long_word));
    watch_signals();
    run_regressions();
    int rc = 0;
    if (replay_path) rc = replay(stage, replay_path);
    else {
        if (!stage || strcmp(stage, "key") == 0) stage_key((unsigned long)(iterations / 10u));
    }
    alarm(0);
    if (!rc) printf("server fuzz: OK (seed 0x%" PRIx64 ", %" PRIu64 " iterations)\n", fz_seed, iterations);
    return rc;
}
