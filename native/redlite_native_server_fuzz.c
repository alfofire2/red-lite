/*
 * Model-free fuzz of the HTTP server core (docs/REDLITE_DEV88_FUZZ.md), on its public header only.
 *
 * Stages: key (mutated API key files), parse (mutated OpenAI and Anthropic bodies, then the three prompt renderers, then
 * the text scanners), limits (bodies exactly at each documented limit and one past it), live (raw requests to the whole
 * server on a loopback port, with a backend that writes what the request's last message holds), storm (many clients at
 * once on a server with a short queue, failing loads and idle unloads).
 *
 * Deterministic (but storm, whose thread timing is not fixed by the seed): every stage starts its PRNG from --seed, so a stage run alone sees the cases it sees in a full run. A
 * violated invariant, a sanitizer report that aborts and a case that hangs leave their input in a file for --replay.
 */
#include "redlite_native_server.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define FZ_USAGE "Usage: redlite-server-fuzz [--iterations N] [--seed S] [--stage key|parse|limits|live|storm] [--replay FILE]\n"
#define FZ_DEFAULT_SEED 0x9E3779B97F4A7C15ull
#define FZ_CASE_SECONDS 60u    /* the watchdog */
#define FZ_CASE_MS 10000.0     /* the longest a case may take */

/* ------------------------------------------------------------------ PRNG, buffers */

static uint64_t fz_seed = FZ_DEFAULT_SEED, fz_state;

static void fz_reseed(void) { fz_state = fz_seed ? fz_seed : FZ_DEFAULT_SEED; }   /* a zero state never leaves zero */

static uint64_t fz_step(uint64_t *x) {   /* xorshift64* */
    *x ^= *x >> 12; *x ^= *x << 25; *x ^= *x >> 27;
    return *x * 0x2545F4914F6CDD1Dull;
}

static uint64_t fz_rng(void) { return fz_step(&fz_state); }

static size_t fz_below(size_t n) { return n ? (size_t)((fz_rng() >> 16) % n) : 0u; }

typedef struct { uint8_t *data; size_t len, cap; } fz_buf;

static FILE *fz_err;   /* standard error, also while the stage live keeps the core's log off it */

static void *fz_alloc(size_t n) {
    void *p = malloc(n ? n : 1u);
    if (!p) { fprintf(fz_err, "server fuzz: out of memory\n"); _exit(2); }
    return p;
}

static void fz_put(fz_buf *b, const void *p, size_t n) {
    if (b->len + n > b->cap) {
        size_t cap = b->cap ? b->cap : 1024u;
        while (cap < b->len + n) cap *= 2u;
        uint8_t *q = (uint8_t *)realloc(b->data, cap);
        if (!q) { fprintf(fz_err, "server fuzz: out of memory\n"); _exit(2); }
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

static const char *fz_stage = "", *fz_loop = "";   /* fz_loop: " of the mutants" where a stage counts its cases from 0 more than once */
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
    err_text("server fuzz "); err_text(fz_stage); err_text(": FAIL case "); err_text(digits + at); err_text(fz_loop);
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
    fprintf(fz_err, "server fuzz %s: FAIL case %lu%s (seed 0x%" PRIx64 "): ", fz_stage, fz_index, fz_loop, fz_seed);
    va_start(ap, fmt);
    vfprintf(fz_err, fmt, ap);
    va_end(ap);
    fputc('\n', fz_err);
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

#define FZ_MAX_TOKENS 512u

typedef struct { size_t from, to; int number; } fz_token;   /* a string's bytes between its quotes, or a number */

/* The string (member names too) and number tokens of a seed. */
static size_t fz_tokens(const uint8_t *s, size_t n, fz_token out[FZ_MAX_TOKENS]) {
    size_t count = 0;
    for (size_t i = 0; i < n && count < FZ_MAX_TOKENS; ++i) {
        const size_t from = i;
        if (s[i] == '"') {
            for (++i; i < n && s[i] != '"'; ++i) if (s[i] == '\\') ++i;
            out[count++] = (fz_token){from + 1u, i, 0};
        } else if (s[i] == '-' || isdigit(s[i])) {
            while (i < n && s[i] && strchr("0123456789+-.eE", s[i])) ++i;
            out[count++] = (fz_token){from, i--, 1};
        }
    }
    return count;
}

static void fz_put_escaped(fz_buf *out, const uint8_t *s, size_t n) {
    for (size_t i = 0; i < n; ++i) {
        char e[8];
        if (s[i] == '"' || s[i] == '\\') { fz_put(out, "\\", 1u); fz_put(out, &s[i], 1u); }
        else if (s[i] < 0x20u) { snprintf(e, sizeof(e), "\\u%04x", (unsigned)s[i]); fz_puts(out, e); }
        else fz_put(out, &s[i], 1u);
    }
}

/* The bytes a seed's string stands for. A \u escape stays as written: fz_put_escaped would only make it plain text. */
static void fz_unescape(fz_buf *out, const uint8_t *s, size_t n) {
    static const char from[] = "\"\\/bfnrt", to[] = "\"\\/\b\f\n\r\t";
    out->len = 0;
    for (size_t i = 0; i < n; ++i) {
        const char *e = s[i] == '\\' && i + 1u < n ? strchr(from, s[i + 1u]) : NULL;
        if (e && *e) { fz_put(out, &to[e - from], 1u); ++i; } else fz_put(out, &s[i], 1u);
    }
}

static const char *const fz_numbers[] = {"0", "-1", "1", "2147483647", "2147483648", "4294967295", "4294967296", "9223372036854775808",
                                         "1e308", "1e999", "-0", "0.5", "1e-400"};

/* One string or number of the seed replaced; the document stays valid JSON (but for bytes that are not UTF-8). */
static void fz_mutate_value(fz_buf *out, const uint8_t *s, size_t n) {
    fz_token tokens[FZ_MAX_TOKENS];
    const size_t count = fz_tokens(s, n, tokens);
    const fz_token t = tokens[fz_below(count)];   /* every seed has some */
    out->len = 0;
    fz_put(out, s, t.from);
    if (t.number) fz_puts(out, fz_numbers[fz_below(sizeof(fz_numbers) / sizeof(fz_numbers[0]))]);
    else if (fz_below(2u)) {
        const fz_word w = fz_pick_word();
        /* a \u word goes in as that escape or as its text */
        if (w.n > 1u && w.s[0] == '\\' && fz_below(2u)) fz_put(out, w.s, w.n); else fz_put_escaped(out, (const uint8_t *)w.s, w.n);
    } else {
        fz_buf old = {0}, changed = {0};
        fz_unescape(&old, s + t.from, t.to - t.from);
        fz_mutate_raw(&changed, old.data ? old.data : s, old.len, s, 0u);
        fz_put_escaped(out, changed.data, changed.len);
        fz_free(&old);
        fz_free(&changed);
    }
    fz_put(out, s + t.to, n - t.to);
    if (fz_utf8_valid(out->data, out->len) && !fz_json_valid((const char *)out->data, out->len))
        { fz_input = out->data; fz_input_len = out->len; fz_fail("the harness's own mutator broke the JSON"); }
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

/* ------------------------------------------------------------------ stage parse: the seeds
 * Real shapes of the protocol tests (tests/test_native_server*.py). Each ends in its last '}' (P2). */

#define SCHEMA "{\"type\":\"object\",\"properties\":{\"city\":{\"type\":\"string\",\"description\":\" The city \"},\"days\":{\"type\":\"integer\",\"minimum\":1," \
    "\"enum\":[1,2.5,1e5]}},\"required\":[\"city\"],\"additionalProperties\":false}"
/* dev89: a parameter behind a $ref (a chain, then a circle through anyOf), and one that is an anyOf */
#define SCHEMA_REF "{\"type\":\"object\",\"properties\":{\"at\":{\"$ref\":\"#/$defs/P\"},\"tree\":{\"$ref\":\"#/$defs/T\"}},\"$defs\":{\"P\":{\"$ref\":\"#/$defs/Q\"}," \
    "\"Q\":{\"properties\":{\"x\":{\"type\":\"integer\"}}},\"T\":{\"anyOf\":[{\"$ref\":\"#/$defs/T\"},{\"$ref\":\"#/$defs/T\"},{\"type\":\"null\"}]}}}"
#define SCHEMA_ANY "{\"properties\":{\"tags\":{\"anyOf\":[{\"type\":\"array\",\"items\":{\"type\":\"string\"}},{\"type\":\"null\"}]}," \
    "\"id\":{\"oneOf\":[{\"type\":[\"integer\",\"null\"]},{\"enum\":[\"a\",1]}]}}}"
#define TOOLS_OPENAI "{\"type\":\"function\",\"function\":{\"name\":\"place\",\"parameters\":" SCHEMA_REF "}},{\"type\":\"function\",\"function\":{\"name\":\"tag\",\"parameters\":" SCHEMA_ANY "}}"
#define TOOLS_ANTHROPIC "{\"name\":\"place\",\"input_schema\":" SCHEMA_REF "},{\"name\":\"tag\",\"input_schema\":" SCHEMA_ANY "}"

static const char *const fz_openai[] = {
    "{\"model\":\"redlite\",\"messages\":[{\"role\":\"system\",\"content\":\"Be brief.\"},{\"role\":\"user\",\"content\":\"Weather in Rome?\"}],"
    "\"max_tokens\":64,\"temperature\":0.7,\"top_p\":0.8,\"top_k\":20,\"min_p\":0.05,\"presence_penalty\":0.5,\"frequency_penalty\":-0.5,\"seed\":7}",

    "{\"messages\":[{\"role\":\"user\",\"content\":[{\"type\":\"text\",\"text\":\"What is this?\"},{\"type\":\"image_url\",\"image_url\":"
    "{\"url\":\"data:image/png;base64,AAAA\"}},{\"type\":\"input_audio\",\"input_audio\":{\"data\":\"AA\",\"format\":\"wav\"}},"
    "{\"type\":\"text\",\"text\":\"And this?\"}]}],\"max_completion_tokens\":100,\"n\":1,\"user\":\"u1\"}",

    "{\"model\":\"m\",\"messages\":[{\"role\":\"system\",\"content\":\"S\"},{\"role\":\"user\",\"content\":\"Weather?\"}],\"tools\":[{\"type\":\"function\","
    "\"function\":{\"name\":\"get_weather\",\"description\":\" Weather of a city.\\n\",\"parameters\":" SCHEMA ",\"strict\":true}},{\"type\":\"function\","
    "\"function\":{\"name\":\"search\"}}," TOOLS_OPENAI "],\"tool_choice\":\"auto\",\"stream\":false}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"Read both\"},{\"role\":\"assistant\",\"content\":null,\"reasoning_content\":\"Two files.\\n\","
    "\"tool_calls\":[{\"id\":\"c1\",\"type\":\"function\",\"function\":{\"name\":\"read\",\"arguments\":\"{\\\"path\\\": \\\"a.py\\\", \\\"limit\\\": 20}\"}},"
    "{\"id\":\"c2\",\"type\":\"function\",\"function\":{\"name\":\"bash\",\"arguments\":\"{\\\"command\\\":\\\"ls -l\\\",\\\"timeout\\\":1.50}\"}}]},"
    "{\"role\":\"tool\",\"tool_call_id\":\"c2\",\"content\":\"total 0\"},{\"role\":\"tool\",\"tool_call_id\":\"c1\",\"content\":\"print(1)\\n\"},"
    "{\"role\":\"user\",\"content\":\"Thanks\"}],\"max_tokens\":200}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"Count to ten\"}],\"stop\":\"seven\",\"stream\":true,\"stream_options\":{\"include_usage\":true}}",

    "{\"stop\":[\"\\n\\n\",\"</s>\",\"END\"],\"messages\":[{\"role\":\"user\",\"content\":\"List the planets\"}],\"presence_penalty\":0,\"frequency_penalty\":2,"
    "\"seed\":9007199254740991,\"logit_bias\":{\"50256\":-100},\"metadata\":[true,false,null,{}]}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"No tools please\"}],\"tools\":[{\"type\":\"function\",\"function\":{\"name\":\"get_weather\",\"parameters\":"
    SCHEMA "}}],\"tool_choice\":\"none\"}",

    "{\"messages\":[{\"role\":\"system\",\"content\":\"\"},{\"role\":\"user\",\"content\":\"Think\"}],\"reasoning_effort\":\"low\","
    "\"chat_template_kwargs\":{\"enable_thinking\":true,\"other\":[1]}}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"caff\\u00e8 \\ud83d\\ude00 \\\"q\\\" \\\\ \\/ \\b\\f\\n\\r\\t \\u0001 \xC3\xA8 \xE2\x82\xAC\"}],\"temperature\":0}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"Go\"},{\"role\":\"assistant\",\"content\":\" Checking. \",\"tool_calls\":[{\"id\":\"a\",\"index\":0,\"function\":"
    "{\"name\":\"f\",\"arguments\":{\"x\":1.5,\"y\":[1e5,-3,0.00001,1e22],\"z\":{\"k\":null,\"t\":true},\"s\":\"two\\nlines\"}}},{\"id\":\"b\",\"function\":"
    "{\"name\":\"g\",\"arguments\":\"not json\"}},{\"id\":null,\"function\":{\"name\":\"h\"}}]},{\"role\":\"tool\",\"content\":[{\"type\":\"text\",\"text\":\"R1\"}],"
    "\"tool_call_id\":\"a\"},{\"role\":\"tool\",\"content\":\"R2\"}],\"tools\":[{\"name\":\"bare\",\"description\":5,\"parameters\":{\"properties\":{\"p\":3}}}]}",

    "{\"messages\":[{\"role\":\"user\",\"content\":\"Go\"},{\"role\":\"assistant\",\"reasoning_content\":\"Hm.\"},"
    "{\"role\":\"tool\",\"content\":null},{\"role\":\"tool\",\"tool_call_id\":\"a\"},{\"role\":\"user\",\"content\":\"v\"}]}",

    "{\"model\":null,\"messages\":[{\"role\":\"developer\",\"content\":\"D\",\"name\":\"dev\"},{\"role\":\"user\",\"content\":\"u\"},{\"role\":\"assistant\","
    "\"content\":\"a\",\"tool_calls\":null,\"function_call\":null},{\"role\":\"user\",\"content\":\"v\"}],\"stream\":null,\"max_tokens\":null,\"temperature\":null,"
    "\"top_p\":null,\"top_k\":null,\"min_p\":null,\"seed\":null,\"n\":null,\"stop\":null,\"tools\":null,\"functions\":null,\"presence_penalty\":null}",

    " { \"chat_template_kwargs\" : { \"enable_thinking\" : false } ,\r\n\t\"messages\" : [ { \"role\" : \"user\" , \"content\" : [ ] } , { \"role\" : \"tool\" , "
    "\"content\" : \"alone\" } , { \"role\" : \"system\" , \"content\" : \"late\" } ] , \"stop\" : [ ] , \"reasoning_effort\" : \"none\" }",
};

static const char *const fz_anthropic[] = {
    "{\"model\":\"claude-x\",\"max_tokens\":4096,\"system\":\"Be brief.\",\"messages\":[{\"role\":\"user\",\"content\":\"Hi\"}]}",

    "{\"model\":\"m\",\"max_tokens\":32000,\"system\":[{\"type\":\"text\",\"text\":\"x-anthropic-billing-header: cch=1\"},{\"type\":\"text\",\"text\":\"You are an agent.\","
    "\"cache_control\":{\"type\":\"ephemeral\"}},{\"type\":\"text\",\"text\":\"Be brief.\\n\"}],\"messages\":[{\"role\":\"user\",\"content\":[{\"type\":\"text\",\"text\":\"One\"},"
    "{\"type\":\"text\",\"text\":\"Two\"}]}],\"metadata\":{\"user_id\":\"u\"},\"stream\":true}",

    "{\"max_tokens\":100,\"tools\":[{\"name\":\"get_weather\",\"description\":\"Weather.\",\"input_schema\":" SCHEMA "},{\"type\":\"web_search_20250305\",\"name\":\"web_search\"},"
    "{\"name\":\"t2\",\"input_schema\":{}}," TOOLS_ANTHROPIC "],\"tool_choice\":{\"type\":\"auto\"},\"messages\":[{\"role\":\"user\",\"content\":\"Weather in Rome?\"}]}",

    "{\"max_tokens\":50,\"messages\":[{\"role\":\"user\",\"content\":\"Weather?\"},{\"role\":\"assistant\",\"content\":[{\"type\":\"thinking\",\"thinking\":\"hm\",\"signature\":\"s\"},"
    "{\"type\":\"text\",\"text\":\"Checking\"},{\"type\":\"tool_use\",\"id\":\"t1\",\"name\":\"get_weather\",\"input\":{\"city\":\"Rome\",\"days\":2.50}}]},{\"role\":\"user\",\"content\":"
    "[{\"type\":\"tool_result\",\"tool_use_id\":\"t1\",\"content\":[{\"type\":\"text\",\"text\":\"18 C\"},{\"type\":\"image\",\"source\":{\"type\":\"base64\",\"data\":\"AA\"}},"
    "{\"type\":\"text\",\"text\":\"sunny\"}]},{\"type\":\"text\",\"text\":\"Thanks\"}]}]}",

    "{\"max_tokens\":16,\"thinking\":{\"type\":\"disabled\"},\"stop_sequences\":[\"END\",\"\\n\\nHuman:\"],\"stream\":false,\"messages\":[{\"role\":\"user\",\"content\":\"Go\"}],"
    "\"temperature\":1,\"top_p\":0.95,\"top_k\":40}",

    "{\"max_tokens\":1000,\"thinking\":{\"type\":\"enabled\",\"budget_tokens\":1024},\"output_config\":{\"effort\":\"max\"},\"messages\":[{\"role\":\"user\",\"content\":"
    "\"caff\\u00e8 \\ud83d\\ude00 \\\"q\\\" \xC3\xA8\"}]}",

    "{\"max_tokens\":10,\"messages\":[{\"role\":\"user\",\"content\":[{\"type\":\"image\",\"source\":{\"type\":\"url\",\"url\":\"http://x\"}},{\"type\":\"document\",\"title\":\"d\"},"
    "{\"type\":\"container_upload\"},{\"type\":\"text\",\"text\":\"See\"}]},{\"role\":\"system\",\"content\":[{\"type\":\"text\",\"text\":\"Reminder.\"}]},{\"role\":\"assistant\","
    "\"content\":[{\"type\":\"redacted_thinking\",\"data\":\"zz\"},{\"type\":\"text\",\"text\":\"ok\"}]},{\"role\":\"user\",\"content\":\"next\"}]}",

    "{\"max_tokens\":10,\"tools\":[{\"name\":\"a\",\"input_schema\":{\"type\":\"object\"}}],\"tool_choice\":{\"type\":\"none\"},\"messages\":[{\"role\":\"user\",\"content\":\"both\"},"
    "{\"role\":\"assistant\",\"content\":[{\"type\":\"tool_use\",\"id\":\"t1\",\"name\":\"a\",\"input\":{}},{\"type\":\"tool_use\",\"id\":\"t2\",\"name\":\"b\",\"input\":{\"l\":[1,{\"k\":\"v\"}]}}]},"
    "{\"role\":\"user\",\"content\":[{\"type\":\"tool_result\",\"tool_use_id\":\"t2\",\"content\":\"B\",\"is_error\":true},{\"type\":\"tool_result\",\"tool_use_id\":\"t1\"}]}]}",

    " {\"messages\" : [ {\"role\":\"user\",\"content\":\"a\"} , {\"role\":\"assistant\",\"content\":\"b\"},{\"role\":\"user\",\"content\":[ ]}] ,\n\"system\" : null, \"tools\":null,"
    "\"temperature\":null, \"stop_sequences\":[] }",
};

#define FZ_OPENAI (sizeof(fz_openai) / sizeof(fz_openai[0]))
#define FZ_ANTHROPIC (sizeof(fz_anthropic) / sizeof(fz_anthropic[0]))

static const char *fz_seed_body(int anthropic, size_t i) { return anthropic ? fz_anthropic[i] : fz_openai[i]; }
static size_t fz_seed_count(int anthropic) { return anthropic ? FZ_ANTHROPIC : FZ_OPENAI; }

static const int fz_formats[3] = {RL_TOOLS_JSON, RL_TOOLS_XML, RL_TOOLS_QWEN4};

static void check_request(const rl_chat_request *r) {   /* P4 */
    if (r->message_count < 1u || r->message_count > RL_SERVER_MAX_MESSAGES) fz_fail("P4: %u messages", r->message_count);
    for (uint32_t i = 0; i < r->message_count; ++i) {
        const rl_chat_message *m = &r->messages[i];
        if (!m->role || !m->content) fz_fail("P4: message %u has no role or no content", i);
        if (strcmp(m->role, "system") && strcmp(m->role, "user") && strcmp(m->role, "assistant") && strcmp(m->role, "tool"))
            fz_fail("P4: message %u has an unknown role", i);
        if (m->tool_call_count > RL_SERVER_MAX_TOOL_CALLS) fz_fail("P4: message %u has %u tool calls", i, m->tool_call_count);
        for (uint32_t k = 0; k < m->tool_call_count; ++k) if (!m->tool_calls[k].name) fz_fail("P4: call %u of message %u has no name", k, i);
    }
    if (r->stop_count > RL_SERVER_MAX_STOP) fz_fail("P4: %u stop sequences", r->stop_count);
    for (uint32_t i = 0; i < r->stop_count; ++i) {
        const size_t n = r->stop[i] ? strlen(r->stop[i]) : 0u;
        if (n < 1u || n > RL_SERVER_MAX_STOP_BYTES) fz_fail("P4: stop sequence %u has %zu bytes", i, n);
    }
    if (!memchr(r->reasoning_effort, 0, sizeof(r->reasoning_effort))) fz_fail("P4: reasoning_effort is not NUL-terminated");
}

/* P5 and P6: the three texts of an accepted request (malloc'd, into text) */
static void render_all(const rl_chat_request *r, char *text[3]) {
    for (int f = 0; f < 3; ++f) {
        rl_text_span *spans = NULL;
        uint32_t count = 0;
        text[f] = rl_server_prompt(r, fz_formats[f]);
        char *same = rl_server_prompt_spans(r, fz_formats[f], &spans, &count);
        if (!text[f] || !same || !spans) fz_fail("P5: format %d renders NULL", f);
        if (strcmp(text[f], same) != 0) fz_fail("P5: format %d: rl_server_prompt_spans gives another text", f);
        const size_t n = strlen(same);
        size_t at = 0;
        for (uint32_t i = 0; i < count; ++i) {
            if (spans[i].offset != at || spans[i].length > n - at) fz_fail("P5: format %d: span %u does not start where the one before ends", f, i);
            at += spans[i].length;
        }
        if (at != n) fz_fail("P5: format %d: the spans end at %zu of %zu", f, at, n);
        if (fz_formats[f] != RL_TOOLS_QWEN4) {
            if (count != 1u || spans[0].data) fz_fail("P5: format %d: not one control span", f);
        } else {
            const size_t m = sizeof(FZ_CANARY) - 1u;
            uint32_t i = 0;
            for (const uint8_t *s = (const uint8_t *)same, *hit = s; (hit = fz_find(hit, n - (size_t)(hit - s), FZ_CANARY, m)) != NULL; ++hit) {
                const size_t from = (size_t)(hit - s);
                while (spans[i].offset + spans[i].length <= from) ++i;
                for (uint32_t k = i; k < count && spans[k].offset < from + m; ++k)
                    if (!spans[k].data) fz_fail("P6: request text at byte %zu of the Qwen4 prompt is marked as control", from);
            }
        }
        free(same);
        free(spans);
    }
    char *chatml = rl_server_chatml(r);
    if (!chatml || strcmp(chatml, text[0]) != 0) fz_fail("P5: rl_server_chatml differs from the RL_TOOLS_JSON text");
    free(chatml);
    char why[256] = {0};
    const char *e = rl_server_qwen4_effort(r, why, sizeof(why));
    if (e ? strcmp(e, "off") && strcmp(e, "low") && strcmp(e, "high") && strcmp(e, "xhigh") : !why[0]) fz_fail("P5: effort \"%s\"", e ? e : "(refused without a message)");
}

/* One body through one parser, P3 to P8. Returns whether it was accepted. */
static int parse_case(int anthropic, const uint8_t *p, size_t n, size_t error_cap) {
    int (*parse)(const char *, size_t, rl_chat_request *, char *, size_t) = anthropic ? rl_messages_request_parse : rl_chat_request_parse;
    char *text[2][3] = {{0}};
    int accepted = 0;
    for (int round = 0; round < 1 + accepted; ++round) {   /* P7: an accepted body is parsed and rendered again */
        char *body = (char *)fz_alloc(n), *error = (char *)fz_alloc(error_cap);   /* exact sizes: the sanitizer sees one byte past them */
        rl_chat_request r;
        if (n) memcpy(body, p, n);
        memset(error, 'Z', error_cap);
        memset(&r, 0xA5, sizeof(r));
        const int ok = parse(body, n, &r, error, error_cap);
        free(body);   /* handle_connection frees it before it uses the request */
        if (ok != 0 && ok != 1) fz_fail("the parser returned %d", ok);
        if (round && !ok) fz_fail("P7: rejected the second time");
        if (ok) {
            check_request(&r);
            render_all(&r, text[round]);
            rl_chat_request_free(&r);
            accepted = 1;
        } else {   /* P3. The core's callers do nothing with a request that was not parsed */
            if (!memchr(error, 0, error_cap)) fz_fail("P3: the error is not NUL-terminated in its %zu bytes", error_cap);
            if (error_cap > 1u && !error[0]) fz_fail("P3: rejected without a message");
        }
        free(error);
    }
    for (int f = 0; f < 3; ++f) {
        if (accepted && strcmp(text[0][f], text[1][f]) != 0) fz_fail("P7: format %d: the second parse renders another text", f);
        free(text[0][f]); free(text[1][f]);
    }
    return accepted;
}

static void parse_seeds(void) {
    for (int a = 0; a < 2; ++a) {
        for (size_t i = 0; i < fz_seed_count(a); ++i) {
            const char *s = fz_seed_body(a, i);
            const size_t n = strlen(s);
            for (size_t k = 0; k <= n; ++k) {
                case_begin("parse", (unsigned long)i, s, k);
                const int ok = parse_case(a, fz_input, k, k & 1u ? 1u : 256u);
                if (k == n && !ok) fz_fail("P1: %s seed %zu was rejected", a ? "Anthropic" : "OpenAI", i);
                if (k < n && ok) fz_fail("P2: the first %zu of %zu bytes of %s seed %zu were accepted", k, n, a ? "Anthropic" : "OpenAI", i);
                case_end();
            }
            if (!fz_json_valid(s, n)) fz_fail("%s seed %zu is not JSON for the harness", a ? "Anthropic" : "OpenAI", i);
        }
    }
}

static void parse_texts(int anthropic, const uint8_t *p, size_t n, char *text[3]) {   /* the three texts of an accepted body */
    rl_chat_request r;
    char error[256];
    if (!(anthropic ? rl_messages_request_parse : rl_chat_request_parse)((const char *)p, n, &r, error, sizeof(error))) fz_fail("P7: rejected the second time");
    render_all(&r, text);
    rl_chat_request_free(&r);
}

/* After a seed's last '}': a byte that is no white space of JSON is refused, white space changes nothing. */
static void trailing_seeds(void) {
    static const struct { const char *s; int ok; } after[] = {
        {"x", 0}, {"{", 0}, {"]", 0}, {"0", 0}, {"\"", 0}, {"{}", 0}, {" ", 1}, {"\n", 1}, {"\r", 1}, {"\t", 1}, {" \r\n\t", 1},
    };
    fz_buf b = {0};
    unsigned long index = 0;
    for (int a = 0; a < 2; ++a) {
        const char *api = a ? "Anthropic" : "OpenAI";
        for (size_t i = 0; i < fz_seed_count(a); ++i) {
            const char *s = fz_seed_body(a, i);
            char *alone[3], *with[3];
            case_begin("parse", index, s, strlen(s));
            parse_texts(a, fz_input, fz_input_len, alone);
            for (size_t k = 0; k < sizeof(after) / sizeof(after[0]); ++k) {
                b.len = 0;
                fz_puts(&b, s); fz_puts(&b, after[k].s);
                case_begin("parse", index++, b.data, b.len);
                if (parse_case(a, b.data, b.len, 256u) != after[k].ok)
                    fz_fail("%s seed %zu with %s after its end was %s", api, i, after[k].ok ? "white space" : after[k].s, after[k].ok ? "rejected" : "accepted");
                if (after[k].ok) {
                    parse_texts(a, b.data, b.len, with);
                    for (int f = 0; f < 3; ++f) {
                        if (strcmp(alone[f], with[f]) != 0) fz_fail("%s seed %zu: white space after its end changes the prompt of format %d", api, i, f);
                        free(with[f]);
                    }
                }
                case_end();
            }
            for (int f = 0; f < 3; ++f) free(alone[f]);
        }
    }
    fz_free(&b);
}

/* ---- the text scanners. A case is a string of bytes: 16 choose lengths and places, the rest is the text. */

/* rl_utf8_complete_prefix by its contract: all of s but a sequence at the end that more bytes could complete */
static size_t reference_complete_prefix(const uint8_t *s, size_t n) {
    for (size_t k = 1; k <= 3u && k <= n; ++k) {
        static const uint8_t second[] = {0x80, 0x90, 0xA0};   /* one of them completes E0, F0 and every other lead byte */
        const uint8_t *tail = s + n - k;
        const size_t want = tail[0] >= 0xF0u ? 4u : tail[0] >= 0xE0u ? 3u : tail[0] >= 0xC0u ? 2u : 1u;
        for (size_t i = 0; want > k && i < sizeof(second); ++i) {
            uint8_t whole[4] = {0x80, second[i], 0x80, 0x80};
            memcpy(whole, tail, k);
            if (fz_utf8_len(whole, want) == want) return n - k;
        }
    }
    return n;
}

/* rl_stop_scan by its comment */
static int reference_stop_scan(const char *s, size_t n, char *const *stops, uint32_t count, size_t *emit) {
    for (size_t end = 1; end <= n; ++end)   /* the text grows a byte at a time */
        for (size_t at = 0; at < end; ++at)
            for (uint32_t i = 0; i < count; ++i)
                if (strlen(stops[i]) == end - at && memcmp(s + at, stops[i], end - at) == 0) { *emit = at; return 1; }
    for (size_t at = 0; at < n; ++at)   /* the longest suffix first */
        for (uint32_t i = 0; i < count; ++i)
            if (n - at < strlen(stops[i]) && memcmp(s + at, stops[i], n - at) == 0) { *emit = at; return 0; }
    *emit = n;
    return 0;
}

static void scan_case(const uint8_t *p, size_t n) {
    uint8_t h[16] = {0};
    const size_t head = n < sizeof(h) ? n : sizeof(h);
    if (head) memcpy(h, p, head);
    const size_t all = n - head, len = h[0] % 4u ? (size_t)h[1] % (all + 1u) : all;   /* a stop may lie across the end of the text */
    char *text = (char *)fz_alloc(len);
    if (len) memcpy(text, p + head, len);

    const size_t whole = rl_utf8_complete_prefix(text, len), want = reference_complete_prefix((const uint8_t *)text, len);
    if (whole != want) fz_fail("rl_utf8_complete_prefix gives %zu of %zu, not %zu", whole, len, want);

    char *stops[RL_SERVER_MAX_STOP];
    const uint32_t stop_count = h[2] % (RL_SERVER_MAX_STOP + 1u);
    for (uint32_t i = 0; i < stop_count; ++i) {   /* pieces of the text, so that whole and partial matches happen */
        const size_t from = (size_t)h[3u + i] % (all + 1u), k = 1u + h[7u + i] % 12u, m = k < all - from ? k : all - from;
        stops[i] = (char *)fz_alloc(m + 1u);
        if (m) memcpy(stops[i], p + head + from, m);
        stops[i][m] = '\0';
    }
    size_t emit = SIZE_MAX, right = SIZE_MAX;
    const int hit = rl_stop_scan(text, len, stops, stop_count, &emit), expect = reference_stop_scan(text, len, stops, stop_count, &right);
    if (hit != expect || emit != right) fz_fail("rl_stop_scan gives %d/%zu, not %d/%zu", hit, emit, expect, right);
    for (uint32_t i = 0; i < stop_count; ++i) free(stops[i]);
    free(text);

    const uint32_t held = h[11] % 6u, count = h[12] % 6u;
    uint32_t *history = (uint32_t *)fz_alloc(held * sizeof(uint32_t)), *ids = (uint32_t *)fz_alloc(count * sizeof(uint32_t));
    int prefix = held > 0u && held < count;
    for (uint32_t i = 0; i < count; ++i) ids[i] = h[13] >> i & 1u;
    for (uint32_t i = 0; i < held; ++i) history[i] = (h[13] >> i & 1u) ^ (h[14] == i ? 1u : 0u);
    for (uint32_t i = 0; prefix && i < held; ++i) prefix = history[i] == ids[i];
    const uint32_t reused = rl_prefix_reuse(history, held, ids, count);
    if (reused != (prefix ? held : 0u)) fz_fail("rl_prefix_reuse gives %u for %u held ids and %u new ones", reused, held, count);
    free(history);
    free(ids);
}

/* ---- the stage */

static void canary_seeds(void) {   /* P6 in every string of every seed: chance would reach few of them in a short run */
    fz_buf b = {0};
    fz_token tokens[FZ_MAX_TOKENS];
    for (int a = 0; a < 2; ++a) {
        for (size_t i = 0; i < fz_seed_count(a); ++i) {
            const uint8_t *s = (const uint8_t *)fz_seed_body(a, i);
            const size_t n = strlen((const char *)s), count = fz_tokens(s, n, tokens);
            for (size_t k = 0; k < count; ++k) {
                if (tokens[k].number) continue;
                b.len = 0;
                fz_put(&b, s, tokens[k].from); fz_puts(&b, FZ_CANARY); fz_put(&b, s + tokens[k].to, n - tokens[k].to);
                case_begin("parse", (unsigned long)k, b.data, b.len);
                (void)parse_case(a, b.data, b.len, 256u);
                case_end();
            }
        }
    }
    fz_free(&b);
}

static void stage_parse(unsigned long iterations) {
    fz_buf m = {0};
    unsigned long accepted[2] = {0, 0};
    fz_reseed();
    fz_loop = " of the seeds"; parse_seeds();
    fz_loop = " of the trailing bytes"; trailing_seeds();
    fz_loop = " of the marker's strings"; canary_seeds();
    fz_loop = " of the mutants";
    for (unsigned long i = 0; i < iterations; ++i) {
        for (int a = 0; a < 2; ++a) {
            const uint8_t *s = (const uint8_t *)fz_seed_body(a, fz_below(fz_seed_count(a)));
            const size_t n = strlen((const char *)s);
            case_begin("parse", i, s, n);
            if (fz_below(2u)) fz_mutate_value(&m, s, n);
            else {
                const char *other = fz_seed_body(a, fz_below(fz_seed_count(a)));
                fz_mutate_raw(&m, s, n, (const uint8_t *)other, strlen(other));
            }
            case_begin("parse", i, m.data, m.len);
            accepted[a] += (unsigned long)parse_case(a, m.data, m.len, i & 1u ? 1u : 256u);
            case_end();
        }
    }
    for (int a = 0; a < 2; ++a)
        if (iterations >= 100u && accepted[a] < iterations / 5u)
            fz_fail("only %lu of %lu %s mutants were accepted", accepted[a], iterations, a ? "Anthropic" : "OpenAI");
    fz_loop = " of the scanners";
    for (unsigned long i = 0; i < iterations; ++i) {
        m.len = 0;
        for (int k = 0; k < 2; ++k) { const uint64_t v = fz_rng(); for (int j = 0; j < 8; ++j) { const uint8_t c = (uint8_t)(v >> (8 * j)); fz_put(&m, &c, 1u); } }
        for (size_t k = fz_below(12u); k; --k) {
            const fz_word w = fz_dict[fz_below(FZ_WORDS)];
            fz_put(&m, w.s, w.n);
        }
        case_begin("parse", i, m.data, m.len);
        scan_case(m.data, m.len);
        case_end();
    }
    fz_loop = "";
    fz_free(&m);
    stage_line("parse", 2u * iterations, accepted[0] + accepted[1]);
}

/* ------------------------------------------------------------------ stage limits */

#define FZ_JSON_MAX_DEPTH 64u         /* RL_JSON_MAX_DEPTH of redlite_native_server.c */
#define FZ_JSON_MAX_VALUES 1000000u   /* RL_JSON_MAX_VALUES of redlite_native_server.c */
#define FZ_USER "{\"role\":\"user\",\"content\":\"x\"}"

static void fz_repeat(fz_buf *b, const char *s, size_t times) { while (times--) fz_puts(b, s); }

static unsigned long limit_cases, limit_accepted;

static void limit_case(const char *what, int anthropic, const fz_buf *b, int expect) {
    case_begin("limits", limit_cases++, b->data, b->len);
    const int got = parse_case(anthropic, b->data, b->len, 256u);
    if (got != expect) fz_fail("%s, %s body: %s", what, anthropic ? "Anthropic" : "OpenAI", got ? "accepted" : "rejected");
    limit_accepted += (unsigned long)got;
    case_end();
}

/* One body per parser at the limit (over 0) and one past it (over 1). */
static void stage_limits(void) {
    fz_buf b = {0};
    limit_cases = limit_accepted = 0;
    for (int a = 0; a < 2; ++a) {
        for (unsigned over = 0; over < 2u; ++over) {
            b.len = 0;
            fz_puts(&b, "{\"messages\":[" FZ_USER);
            fz_repeat(&b, "," FZ_USER, RL_SERVER_MAX_MESSAGES - 1u + over);
            fz_puts(&b, "]}");
            limit_case("RL_SERVER_MAX_MESSAGES", a, &b, !over);

            b.len = 0;
            fz_puts(&b, a ? "{\"messages\":[" FZ_USER "],\"stop_sequences\":[\"s\"" : "{\"messages\":[" FZ_USER "],\"stop\":[\"s\"");
            fz_repeat(&b, ",\"s\"", RL_SERVER_MAX_STOP - 1u + over);
            fz_puts(&b, "]}");
            limit_case("RL_SERVER_MAX_STOP", a, &b, !over);

            b.len = 0;
            fz_puts(&b, a ? "{\"messages\":[" FZ_USER "],\"stop_sequences\":[\"" : "{\"messages\":[" FZ_USER "],\"stop\":[\"");
            fz_repeat(&b, "s", RL_SERVER_MAX_STOP_BYTES + over);
            fz_puts(&b, "\"]}");
            limit_case("RL_SERVER_MAX_STOP_BYTES", a, &b, !over);

            b.len = 0;
            fz_puts(&b, a ? "{\"messages\":[" FZ_USER ",{\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"c\"}"
                          : "{\"messages\":[" FZ_USER ",{\"role\":\"assistant\",\"content\":null,\"tool_calls\":[{\"function\":{\"name\":\"f\"}}");
            fz_repeat(&b, a ? ",{\"type\":\"tool_use\",\"id\":\"t\",\"name\":\"f\",\"input\":{\"k\":1}}" : ",{\"function\":{\"name\":\"f\",\"arguments\":\"{}\"}}",
                      RL_SERVER_MAX_TOOL_CALLS - (a ? 0u : 1u) + over);
            fz_puts(&b, "]}," FZ_USER "]}");
            limit_case("RL_SERVER_MAX_TOOL_CALLS", a, &b, !over);

            /* the body's own object is level 1: 63 arrays inside it are the last accepted depth. A member the parser skips,
             * then one of a tool's schema, which it keeps and renders */
            b.len = 0;
            fz_puts(&b, "{\"x\":");
            fz_repeat(&b, "[", FZ_JSON_MAX_DEPTH - 1u + over);
            fz_repeat(&b, "]", FZ_JSON_MAX_DEPTH - 1u + over);
            fz_puts(&b, ",\"messages\":[" FZ_USER "]}");
            limit_case("RL_JSON_MAX_DEPTH", a, &b, !over);

            const unsigned around = a ? 4u : 5u;   /* {tools:[{input_schema:{ and {tools:[{function:{parameters:{ */
            b.len = 0;
            fz_puts(&b, a ? "{\"tools\":[{\"name\":\"f\",\"input_schema\":{\"x\":" : "{\"tools\":[{\"function\":{\"name\":\"f\",\"parameters\":{\"x\":");
            fz_repeat(&b, "[", FZ_JSON_MAX_DEPTH - around + over);
            fz_repeat(&b, "]", FZ_JSON_MAX_DEPTH - around + over);
            fz_puts(&b, a ? "}}],\"messages\":[" FZ_USER "]}" : "}}}],\"messages\":[" FZ_USER "]}");
            limit_case("RL_JSON_MAX_DEPTH in a tool", a, &b, !over);

            b.len = 0;   /* the body, "pad", "messages", the message, its two strings: 6 values beside the numbers */
            fz_puts(&b, "{\"pad\":[0");
            fz_repeat(&b, ",0", FZ_JSON_MAX_VALUES - 6u - 1u + over);
            fz_puts(&b, "],\"messages\":[" FZ_USER "]}");
            limit_case("RL_JSON_MAX_VALUES", a, &b, !over);
        }
        b.len = 0;
        fz_puts(&b, "{\"messages\":[{\"role\":\"user\",\"content\":\"");
        while (b.len < (4u << 20)) fz_puts(&b, "\\u00e8\\n\\ud83d\\ude00\\\"\\ud800\\\\\\u0000\\t");
        fz_puts(&b, "\"}]}");
        limit_case("4 MiB of escapes", a, &b, 1);
    }
    fz_free(&b);
    stage_line("limits", limit_cases, limit_accepted);
}

/* ------------------------------------------------------------------ stage live: the server, its backend, a client */

#define FZ_LIVE_MS 5000   /* L8: a case, and the longest silence of the server */
#define FZ_LIVE_KEY "fz-key-0123456789abcdefghijklmnop"
#define FZ_SERVER_CASES 4000u   /* cases on one port */

typedef struct { const char *name; int format, key, stall; } fz_round;
static const fz_round fz_rounds[] = {
    {"json", RL_TOOLS_JSON, 0, 0}, {"xml", RL_TOOLS_XML, 0, 0}, {"qwen4", RL_TOOLS_QWEN4, 0, 0}, {"key", RL_TOOLS_QWEN4, 1, 0}, {"stall", RL_TOOLS_QWEN4, 1, 1},
};
#define FZ_ROUNDS (sizeof(fz_rounds) / sizeof(fz_rounds[0]))

/* What the harness and the server's threads share, all under mu but stop. */
static struct {
    pthread_mutex_t mu;
    int chunking;                         /* of the next generation: 0 one piece, 1 a byte each, 2 random sizes from 1 to 16 */
    uint64_t chunk_seed;
    unsigned long generated, counted;     /* requests that reached the backend */
    fz_buf output;                        /* the last generation: the whole model output, its request's stops, whether it had tools */
    char stops[RL_SERVER_MAX_STOP][RL_SERVER_MAX_STOP_BYTES + 1u];
    uint32_t stop_count;
    int tools;
    int ended, rc;                        /* rl_server_run returned */
    volatile sig_atomic_t stop;
} live = {.mu = PTHREAD_MUTEX_INITIALIZER};

static const fz_round *live_round;
static rl_server_config live_cfg;
static rl_server_backend live_backend;
static pthread_t live_thread;
static struct sockaddr_in live_at;   /* the server's address */
static char live_error[256];

static void fz_sleep_ms(long ms) {
    struct timespec t = {ms / 1000, ms % 1000 * 1000000L};
    while (nanosleep(&t, &t) != 0 && errno == EINTR) {}
}

/* The model's output is the content of the last message. */
static int live_generate(void *ctx, const rl_chat_request *r, rl_server_emit_fn emit, void *sink, rl_server_result *result, int *status, char *error, size_t cap) {
    (void)ctx; (void)status; (void)error; (void)cap;
    pthread_mutex_lock(&live.mu);
    const int chunking = live.chunking;
    uint64_t x = live.chunk_seed;
    const char *s = r->messages[r->message_count - 1u].content;
    size_t n = strlen(s);
    live.generated++;
    live.output.len = 0;
    fz_put(&live.output, s, n);
    live.stop_count = r->stop_count;
    for (uint32_t i = 0; i < r->stop_count; ++i) snprintf(live.stops[i], sizeof(live.stops[i]), "%s", r->stop[i]);
    live.tools = r->tools != NULL;
    pthread_mutex_unlock(&live.mu);
    result->prompt_tokens = r->message_count;
    result->finish_length = 0;
    while (n) {
        size_t k = chunking == 0 ? n : chunking == 1 ? 1u : 1u + (size_t)(fz_step(&x) >> 60);
        if (k > n) k = n;
        result->completion_tokens++;
        if (!emit(sink, s, k)) break;
        s += k; n -= k;
    }
    return 1;
}

static int live_count(void *ctx, const rl_chat_request *r, uint32_t *tokens, int *status, char *error, size_t cap) {
    (void)ctx; (void)status;
    pthread_mutex_lock(&live.mu);
    live.counted++;
    pthread_mutex_unlock(&live.mu);
    char *prompt = rl_server_prompt(r, live_backend.tool_format);
    if (!prompt) { snprintf(error, cap, "out of memory"); return 0; }
    *tokens = (uint32_t)(strlen(prompt) / 4u);
    free(prompt);
    return 1;
}

static void *live_main(void *unused) {
    const int rc = rl_server_run(&live_cfg, &live_backend, &live.stop, live_error, sizeof(live_error));
    pthread_mutex_lock(&live.mu);
    live.rc = rc;
    live.ended = 1;
    pthread_mutex_unlock(&live.mu);
    return unused;
}

static int live_ended(void) {
    pthread_mutex_lock(&live.mu);
    const int ended = live.ended;
    pthread_mutex_unlock(&live.mu);
    return ended;
}

static void live_counts(unsigned long *generated, unsigned long *counted) {
    pthread_mutex_lock(&live.mu);
    *generated = live.generated;
    *counted = live.counted;
    pthread_mutex_unlock(&live.mu);
}

static int open_files(void) {
    int n = 0;
    for (int fd = 0; fd < 1024; ++fd) n += fcntl(fd, F_GETFD) != -1;
    return n;
}

static int live_files;   /* L9: open before the first server of this round takes its port; a restart does not count again */

static void server_start(const fz_round *r) {
    live_round = r;
    rl_server_config_default(&live_cfg);
    live_cfg.port = 0;
    live_cfg.write_timeout_s = 2;
    live_cfg.workers = 1;
    live_cfg.ping_ms = 0;
    live_cfg.api_key = r->key ? FZ_LIVE_KEY : NULL;
    if (r->stall) { live_cfg.header_ms = live_cfg.body_grace_ms = 250; live_cfg.drain_nokey_ms = live_cfg.drain_ms = 100; }
    live_backend = (rl_server_backend){.model_id = "fuzz", .generate = live_generate, .tool_format = r->format, .context = 32768u,
                                       .version = "fuzz", .count_tokens = live_count};
    live.stop = 0;
    live.ended = live.rc = 0;
    live_error[0] = '\0';
    socklen_t n = sizeof(live_at);
    live_cfg.listen_fd = rl_server_bind(&live_cfg, live_error, sizeof(live_error));
    if (live_cfg.listen_fd < 0 || getsockname(live_cfg.listen_fd, (struct sockaddr *)&live_at, &n) != 0) fz_fail("round %s: no port: %s", r->name, live_error);
    if (pthread_create(&live_thread, NULL, live_main, NULL) != 0) fz_fail("round %s: no thread", r->name);
}

static void live_health(void);

static void server_stop(void) {   /* the end of a round, or a restart inside it. L1: GET /health answers, the server stops within 5 s and rl_server_run returns 1 */
    live_health();
    int files = 0;   /* the server closes its side after the client saw the end: 200 ms for that */
    for (int ms = 0; ms < 200 && (files = open_files()) > live_files + 4; ms += 5) fz_sleep_ms(5);
    if (files > live_files + 4) fz_fail("L9, round %s: %d open files, %d before its first case", live_round->name, files, live_files);
    const double t0 = fz_now_ms();
    live.stop = 1;
    const int wake = socket(AF_INET, SOCK_STREAM, 0);   /* a connection ends the server's 250 ms wait for one; it may be gone already */
    if (wake >= 0) { (void)!connect(wake, (const struct sockaddr *)&live_at, sizeof(live_at)); close(wake); }
    while (!live_ended()) {
        if (fz_now_ms() - t0 > FZ_LIVE_MS) fz_fail("L1, round %s: the server does not stop", live_round->name);
        fz_sleep_ms(2);
    }
    pthread_join(live_thread, NULL);
    if (live.rc != 1) fz_fail("L1, round %s: rl_server_run returned %d: %s", live_round->name, live.rc, live_error);
}

/* The header lines of p[*at..end), as the server cuts them: at each CRLF, the name before the first colon, the value
 * without the blanks around it. *at starts at the first line, which is no header. 0 when there is none left. */
static int next_header(const uint8_t *p, size_t *at, size_t end, fz_word *name, fz_word *value) {
    const uint8_t *nl;
    while (*at < end && (nl = fz_find(p + *at, end - *at, "\r\n", 2u)) != NULL) {
        const size_t from = (size_t)(nl - p) + 2u;
        if (from >= end) break;
        nl = fz_find(p + from, end - from, "\r\n", 2u);
        size_t to = nl ? (size_t)(nl - p) : end;
        *at = from;
        const uint8_t *colon = (const uint8_t *)memchr(p + from, ':', to - from);
        if (!colon) continue;
        size_t v = (size_t)(colon - p) + 1u;
        while (v < to && (p[v] == ' ' || p[v] == '\t')) v++;
        while (to > v && (p[to - 1u] == ' ' || p[to - 1u] == '\t')) to--;
        *name = (fz_word){(const char *)p + from, (size_t)(colon - p) - from};
        *value = (fz_word){(const char *)p + v, to - v};
        return 1;
    }
    return 0;
}

static int is_name(fz_word w, const char *name) { return w.n == strlen(name) && strncasecmp(w.s, name, w.n) == 0; }

/* The bytes before the empty line that ends the header block, SIZE_MAX when there is none. */
static size_t header_block(const uint8_t *p, size_t n) {
    const uint8_t *end = fz_find(p, n, "\r\n\r\n", 4u);
    return end ? (size_t)(end - p) : SIZE_MAX;
}

/* Whether the server may wait for more of this request than it is sent: no end of the headers, or a Content-Length above the
 * bytes after them. Only then the client closes its sending side: the server drops a request whose client did that
 * (client_closed in the core), so a whole request keeps it open. A Content-Length is digits only, and two of them agree: the
 * server refuses anything else at once. */
static int request_waits(const uint8_t *p, size_t n) {
    const size_t head = header_block(p, n);
    if (head == SIZE_MAX) return 1;
    fz_word name, value;
    long long length = -1;
    for (size_t at = 0; next_header(p, &at, head, &name, &value);) {
        if (!is_name(name, "Content-Length")) continue;
        char number[64];
        if (!value.n || value.n >= sizeof(number)) return 0;   /* a longer one is out of range (the harness writes no zeros before a number) */
        for (size_t i = 0; i < value.n; ++i) if (!isdigit((unsigned char)value.s[i])) return 0;
        memcpy(number, value.s, value.n);
        number[value.n] = '\0';
        errno = 0;
        const long long v = strtoll(number, NULL, 10);
        if (errno || (length >= 0 && v != length)) return 0;
        length = v;
    }
    return length > (long long)(n - head - 4u);
}

static int live_connect(void) {
    for (int tries = 0;; ++tries) {
        const int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0) fz_fail("round %s: no socket: %s", live_round->name, strerror(errno));
        if (connect(fd, (const struct sockaddr *)&live_at, sizeof(live_at)) == 0) return fd;
        const int why = errno;
        close(fd);
        if (why == ECONNREFUSED && tries < 5000 && !live_ended()) { fz_sleep_ms(1); continue; }   /* bound, not listening yet */
        if (why != EADDRNOTAVAIL || tries == 60) fz_fail("L1, round %s: cannot connect: %s", live_round->name, strerror(why));
        alarm(FZ_CASE_SECONDS);   /* closed connections keep the client's ports for a while: not the server's time */
        fz_sleep_ms(1000);
        fz_started += 1000.0;
    }
}

/* One connection: all of p, then the answer up to the end of the stream. */
static void exchange(const uint8_t *p, size_t n, int half_close, fz_buf *answer) {
    const int fd = live_connect();
    const struct timeval tv = {FZ_LIVE_MS / 1000, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    while (n) {   /* an error: the server answered and closed before it read everything. The answer is still there */
        const ssize_t k = send(fd, p, n, 0);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) break;
        p += k; n -= (size_t)k;
    }
    if (half_close) shutdown(fd, SHUT_WR);
    answer->len = 0;
    for (;;) {
        uint8_t chunk[16384];
        const ssize_t k = recv(fd, chunk, sizeof(chunk), 0);
        if (k < 0 && errno == EINTR) continue;
        if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) fz_fail("L8, round %s: nothing for 5 s after %zu bytes of an answer", live_round->name, answer->len);
        if (k <= 0) break;
        fz_put(answer, chunk, (size_t)k);
    }
    const struct linger now = {1, 0};   /* closed with a reset: neither side keeps the ports for half a minute, which every program here shares */
    setsockopt(fd, SOL_SOCKET, SO_LINGER, &now, sizeof(now));
    close(fd);
}

typedef struct { fz_buf raw; int status; const uint8_t *body; size_t body_len; int json, sse; } fz_answer;   /* status 0: empty */

static int status_allowed(int status) {
    static const int allowed[] = {200, 400, 401, 404, 405, 408, 411, 413, 501};
    for (size_t i = 0; i < sizeof(allowed) / sizeof(allowed[0]); ++i) if (allowed[i] == status) return 1;
    return 0;
}

/* What follows "data: " in each such line of a stream. */
static int next_event(const fz_answer *a, size_t *at, fz_word *event) {
    while (*at < a->body_len) {
        const uint8_t *p = a->body + *at, *nl = (const uint8_t *)memchr(p, '\n', a->body_len - *at);
        const size_t n = nl ? (size_t)(nl - p) : a->body_len - *at;
        *at += n + 1u;
        if (n >= 6u && memcmp(p, "data: ", 6u) == 0) { *event = (fz_word){(const char *)p + 6, n - 6u}; return 1; }
    }
    return 0;
}

/* L2, L3, L4 */
static void check_answer(fz_answer *a, const uint8_t *req, size_t req_len, int waits) {
    const char *round = live_round->name;
    const uint8_t *p = a->raw.data ? a->raw.data : (const uint8_t *)"";
    size_t n = a->raw.len;
    static const char interim[] = "HTTP/1.1 100 Continue\r\n\r\n";
    const size_t head = header_block(req, req_len);
    fz_word name, value;
    for (size_t at = 0; head != SIZE_MAX && next_header(req, &at, head, &name, &value);)
        if (is_name(name, "Expect") && n >= sizeof(interim) - 1u && memcmp(p, interim, sizeof(interim) - 1u) == 0) {
            p += sizeof(interim) - 1u; n -= sizeof(interim) - 1u;
            break;
        }
    a->status = 0; a->body = p; a->body_len = 0; a->json = a->sse = 0;
    if (!n) {
        if (!waits && !live_round->stall) fz_fail("L2, round %s: no answer to a whole request", round);
        return;
    }
    if (n < 13u || memcmp(p, "HTTP/1.1 ", 9u) != 0 || !isdigit(p[9]) || !isdigit(p[10]) || !isdigit(p[11]) || p[12] != ' ')
        fz_fail("L2, round %s: the answer does not start with a status line", round);
    a->status = (p[9] - '0') * 100 + (p[10] - '0') * 10 + (p[11] - '0');
    const size_t end = header_block(p, n);
    if (end == SIZE_MAX) fz_fail("L2, round %s: status %d without an end of the headers", round, a->status);
    a->body = p + end + 4u;
    a->body_len = n - end - 4u;
    for (size_t at = 0; next_header(p, &at, end, &name, &value);) {
        if (is_name(name, "Content-Length") && strtoull(value.s, NULL, 10) != a->body_len)
            fz_fail("L2, round %s: status %d, Content-Length %.*s and %zu bytes", round, a->status, (int)value.n, value.s, a->body_len);
        if (is_name(name, "Content-Type")) {
            a->json = value.n == 16u && memcmp(value.s, "application/json", 16u) == 0;
            a->sse = value.n == 17u && memcmp(value.s, "text/event-stream", 17u) == 0;
        }
    }
    if (live_round->stall) return;
    if (!status_allowed(a->status)) fz_fail("L3, round %s: status %d", round, a->status);
    if (!a->json && !a->sse) fz_fail("L4, round %s: status %d with another Content-Type", round, a->status);
    if (a->json && !fz_json_valid((const char *)a->body, a->body_len)) fz_fail("L4, round %s: the body of status %d is not JSON", round, a->status);
    fz_word event;
    for (size_t at = 0; a->sse && next_event(a, &at, &event);)
        if (!is_name(event, "[DONE]") && !fz_json_valid(event.s, event.n)) fz_fail("L4, round %s: an event is not JSON", round);
}

/* ---- what an answer says: the text and the reasoning a client puts together, still with their JSON escapes, and the rest */

typedef struct { fz_buf text, reasoning, rest; } fz_facts;

static int is_word(fz_word w, const char *const *list) {
    for (; *list; ++list) if (w.n == strlen(*list) && memcmp(w.s, *list, w.n) == 0) return 1;
    return 0;
}

/* One JSON value. Whole (an answer that is no stream): rest is all of it without the values that differ from one request to
 * the next by design. An event of a stream: rest takes only the members named in kept, each once per event. */
static void add_facts(fz_facts *f, const char *p, size_t n, int whole) {
    static const char *const varies[] = {"id", "created", "completion_tokens", "total_tokens", "output_tokens", NULL};
    static const char *const kept[] = {"name", "arguments", "partial_json", "finish_reason", "stop_reason", "stop_sequence", "message", NULL};
    static const char *const text[] = {"content", "text", NULL}, *const reasoning[] = {"reasoning_content", "thinking", NULL};
    size_t copied = 0;
    fz_word key = {NULL, 0};
    for (size_t i = 0; i < n; ++i) {
        const size_t from = i;
        fz_word v;
        if (p[i] == '"') {
            for (++i; p[i] != '"'; ++i) if (p[i] == '\\') ++i;
            v = (fz_word){p + from + 1u, i - from - 1u};
            size_t next = i + 1u;
            while (next < n && isspace((unsigned char)p[next])) next++;
            if (!key.s && next < n && p[next] == ':') { key = v; i = next; continue; }
        } else if (p[i] == '-' || isdigit((unsigned char)p[i])) {
            while (i + 1u < n && strchr("0123456789+-.eE", p[i + 1u])) ++i;
            v = (fz_word){p + from, i - from + 1u};
        } else {
            if (!isspace((unsigned char)p[i])) key.s = NULL;   /* an object, an array or a word: no value to look at */
            continue;
        }
        if (key.s && p[from] == '"' && is_word(key, text)) fz_put(&f->text, v.s, v.n);
        if (key.s && p[from] == '"' && is_word(key, reasoning)) fz_put(&f->reasoning, v.s, v.n);
        if (key.s && whole && is_word(key, varies)) { fz_put(&f->rest, p + copied, from - copied); copied = i + 1u; }
        if (key.s && !whole && is_word(key, kept)) { fz_put(&f->rest, key.s, key.n); fz_puts(&f->rest, "="); fz_put(&f->rest, v.s, v.n); fz_puts(&f->rest, "\n"); }
        key.s = NULL;
    }
    if (whole) fz_put(&f->rest, p + copied, n - copied);
}

static void read_facts(fz_facts *f, const fz_answer *a) {
    f->text.len = f->reasoning.len = f->rest.len = 0;
    if (!a->sse) { add_facts(f, (const char *)a->body, a->body_len, 1); return; }
    fz_word event;
    for (size_t at = 0; next_event(a, &at, &event);) if (event.s[0] == '{') add_facts(f, event.s, event.n, 0);
}

static int same_bytes(const fz_buf *a, const fz_buf *b) { return a->len == b->len && (!a->len || memcmp(a->data, b->data, a->len) == 0); }

/* L6: the text of an answer is the model's output up to the stop that is complete first. For a request without tools, where output and stops
 * are UTF-8 and the output holds none of the dictionary's markers. */
static void check_stops(const fz_facts *f) {
    const uint8_t *s = live.output.data ? live.output.data : (const uint8_t *)"";   /* the worker is done with it: the answer has ended */
    size_t n = live.output.len, at = 0;
    if (live.tools || !fz_utf8_valid(s, n)) return;
    for (size_t i = 0; i < FZ_WORDS; ++i) if (fz_dict[i].s[0] == '<' && fz_find(s, n, fz_dict[i].s, fz_dict[i].n)) return;
    for (uint32_t i = 0; i < live.stop_count; ++i) if (!fz_utf8_valid((const uint8_t *)live.stops[i], strlen(live.stops[i]))) return;
    size_t stop = n, stop_end = SIZE_MAX;
    for (uint32_t i = 0; i < live.stop_count; ++i) {
        const size_t k = strlen(live.stops[i]);
        const uint8_t *hit = fz_find(s, n, live.stops[i], k);
        const size_t from = hit ? (size_t)(hit - s) : n;
        if (hit && (from + k < stop_end || (from + k == stop_end && from < stop))) { stop = from; stop_end = from + k; }
    }
    n = stop;
    for (size_t i = 0; i < f->text.len; ++i, ++at) {   /* the text of the answer, decoded on the way: the core writes \\u for control characters only */
        static const char from[] = "\"\\/bfnrt", to[] = "\"\\/\b\f\n\r\t";
        const char *t = (const char *)f->text.data + i;
        unsigned c = (uint8_t)*t;
        if (c == '\\' && t[1] == 'u') { char hex[5] = {t[2], t[3], t[4], t[5], 0}; c = (unsigned)strtoul(hex, NULL, 16); i += 5u; }
        else if (c == '\\') { c = (uint8_t)to[strchr(from, t[1]) - from]; i++; }
        if (at >= n || s[at] != c) { at = SIZE_MAX; break; }
    }
    if (at != n) fz_fail("L6, round %s: the text of the answer is not the model's output up to byte %zu", live_round->name, n);
}

/* ---- the seeds: a route, a body of the stage parse, a model output in place of the last message's content */

static fz_js js_member(fz_js j, const char *key) {   /* the value of the last member with that name; p NULL when there is none */
    fz_js found = {NULL, NULL};
    const size_t n = strlen(key);
    js_ws(&j);
    if (!js_is(&j, '{')) return found;
    do {
        js_ws(&j);
        const uint8_t *k = j.p;
        if (!js_string(&j)) break;
        const int hit = (size_t)(j.p - k) == n + 2u && memcmp(k + 1, key, n) == 0;
        js_ws(&j); (void)js_is(&j, ':'); js_ws(&j);
        const uint8_t *v = j.p;
        if (!js_value(&j, 0)) break;
        if (hit) found = (fz_js){v, j.p};
        js_ws(&j);
    } while (js_is(&j, ','));
    return found;
}

static fz_js js_last(fz_js j) {   /* the last element of an array */
    fz_js found = {NULL, NULL};
    js_ws(&j);
    if (!js_is(&j, '[')) return found;
    do {
        js_ws(&j);
        const uint8_t *v = j.p;
        if (!js_value(&j, 0)) break;
        found = (fz_js){v, j.p};
        js_ws(&j);
    } while (js_is(&j, ','));
    return found;
}

#define CALL_JSON "<tool_call>\n{\"name\": \"get_weather\", \"arguments\": {\"city\": \"Rome \xC3\xA8\", \"days\": 2}}\n</tool_call>"
#define CALL_XML "<tool_call>\n<function=get_weather>\n<parameter=city>\nRome \xC3\xA8\n</parameter>\n<parameter=days>\n2\n</parameter>\n</function>\n</tool_call>"
#define FOUR(s) s "\n" s "\n" s "\n" s "\n"

typedef struct { fz_word w; int escaped; } fz_output;   /* escaped: already the inside of a JSON string */
static const fz_output fz_outputs[] = {
    {W("Plain text, two lines.\nCaff\xC3\xA8 \xF0\x9F\x98\x80 \"q\" \\ \x01 end"), 0}, {W(""), 0}, {W(" \n"), 0},
    {W("one\n\ntwo seven </s> END three"), 0}, {W("one EN"), 0}, {W("a </"), 0},
    {W("cut \xF0\x9F\x98"), 0}, {W("not \xFF UTF-8 \xC0\x80 \xED\xA0\x80 \xE2\x82"), 0}, {W("\\ud800 a \\udc00\\ud83d \\u0000 \\ud83d\\ude00"), 1},
    {W("<think>a</think>b"), 0}, {W("\n a \n</think>\n\nb "), 0}, {W("<think>never closed \n"), 0}, {W("a </thin"), 0},
    {W(CALL_JSON), 0}, {W(CALL_XML), 0}, {W("Text.\n\n" CALL_JSON "\n" CALL_JSON "\n"), 0}, {W("hm\n</think>\n\nText.\n" CALL_XML "\n" CALL_XML), 0},
    {W(FOUR(CALL_JSON) FOUR(CALL_JSON) FOUR(CALL_JSON) FOUR(CALL_JSON) CALL_JSON), 0},
    {W(FOUR(CALL_XML) FOUR(CALL_XML) FOUR(CALL_XML) FOUR(CALL_XML) CALL_XML), 0}, {W(FOUR(CALL_XML) FOUR(CALL_XML) FOUR(CALL_XML) FOUR(CALL_XML)), 0},
    {W("<tool_call>{\"name\":\"unknown\",\"arguments\":{}}</tool_call>"), 0}, {W("<tool_call><function=unknown></function></tool_call>"), 0},
    {W("<tool_call>{\"name\":\"get_weather\",\"arguments\":{city:Rome}}</tool_call>"), 0},
    {W("<tool_call>{\"name\":\"get_weather\",\"arguments\":\"{\\\"city\\\":\\\"Rome\\\"}\"}</tool_call>"), 0},
    {W("<tool_call>{\"name\":\"get_weather\",\"arguments\":{\"l\":[{\"a\":1}}}}</tool_call>"), 0},
    {W("<tool_call>{\\\"name\\\":\\\"get_\\\\u0000w\\\",\\\"arguments\\\":{\\\"city\\\":\\\"\\\\ud800\\\"}}</tool_call>"), 1},
    {W("<tool_call>\n<function=get_weather>\n<city>Rome</city>\n<days>[1e5,{\"id\":-0.50}]</parameter>\n</function>\n</tool_call>"), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=days>\nnot a number\n</parameter>\n</function>\n</tool_call> and more"), 0},
    {W("<tool_call>\n<function=place>\n<parameter=at>\n{\"x\": 1}\n</parameter>\n<parameter=tree>\nnull\n</parameter>\n</function>\n</tool_call>\n"
       "<tool_call>\n<function=tag>\n<parameter=tags>\n[\"a\"]\n</parameter>\n<parameter=id>\n5\n</parameter>\n</function>\n</tool_call>"), 0},
    /* dev89: text or an unfinished call after a whole one, and the closing tags inside a value */
    {W(CALL_JSON "\nDone END more"), 0}, {W(CALL_XML "\nDone END more"), 0},
    {W(CALL_JSON "\n<tool_call>\n{\"name\": \"get_weather\", \"arguments\": {\"city\": "), 0},
    {W(CALL_XML "\n<tool_call>\n<function=get_weather>\n<parameter=city>\nOslo"), 0},
    {W("<tool_call>\n{\"name\": \"get_weather\", \"arguments\": {\"city\": \"a </tool_call> b\"}}\n</tool_call>"), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\na </tool_call> b\n</parameter>\n</function>\n</tool_call>"), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\na\n</parameter>\n<div>b</div>\n</parameter>\n<days>\n2\n</parameter>\n</function>\n</tool_call>"), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\na\n</tool_call>\n" CALL_XML), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\na\n</parameter>\n</tool_call>\nNow the next one.\n" CALL_XML), 0},
    /* dev89: no call of these is sent: a value cut at an example call, both closing tags lost, a marker after 17 calls */
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\nExample:\n" CALL_XML "\nThe end.\n</parameter>\n</function>\n</tool_call>"), 0},
    {W(CALL_XML "\n<tool_call>\n<function=get_weather>\n<parameter=city>\nOslo\n</parameter>\n" CALL_XML), 0},
    {W("<tool_call>\n<function=get_weather>\n<parameter=city>\nOslo\n</parameter>\nNow the next one.\n" CALL_XML), 0},
    {W(FOUR(CALL_JSON) FOUR(CALL_JSON) FOUR(CALL_JSON) FOUR(CALL_JSON) CALL_JSON "\nsee </parameter>"), 0},
    {W("The tag\n<tool_call> opens a call. It is only named here, so this is prose."), 0},   /* dev89: the marker is text */
};
#define FZ_OUTPUTS (sizeof(fz_outputs) / sizeof(fz_outputs[0]))

enum { FZ_STREAM = 1, FZ_TOOLS = 2, FZ_STOP = 4 };   /* members added at the end of a body (a second one replaces the first) */

static void live_body(fz_buf *out, int anthropic, size_t seed, const uint8_t *output, size_t n, int escaped, int extra) {
    const uint8_t *s = (const uint8_t *)fz_seed_body(anthropic, seed), *end = s + strlen((const char *)s) - 1u;   /* its last '}' */
    const fz_js content = js_member(js_last(js_member((fz_js){s, end + 1}, "messages")), "content");
    if (!content.p) fz_fail("the harness finds no content in the last message of seed %zu", seed);
    out->len = 0;
    fz_put(out, s, (size_t)(content.p - s));
    fz_puts(out, "\"");
    if (escaped) fz_put(out, output, n); else fz_put_escaped(out, output, n);
    fz_puts(out, "\"");
    fz_put(out, content.end, (size_t)(end - content.end));
    if (extra & FZ_STREAM) fz_puts(out, ",\"stream\":true");
    if (extra & FZ_STOP) fz_puts(out, anthropic ? ",\"stop_sequences\":[\"END\",\"</s>\",\"\\n\\n\"]" : ",\"stop\":[\"END\",\"</s>\",\"\\n\\n\"]");
    if (extra & FZ_TOOLS) fz_puts(out, anthropic ? ",\"tools\":[{\"name\":\"get_weather\",\"input_schema\":" SCHEMA "}," TOOLS_ANTHROPIC "]"
                                                 : ",\"tools\":[{\"type\":\"function\",\"function\":{\"name\":\"get_weather\",\"parameters\":" SCHEMA "}}," TOOLS_OPENAI "]");
    fz_puts(out, "}");
}

typedef struct { const char *method, *path; int body; } fz_route;   /* body: 0 none, 1 OpenAI, 2 Anthropic */
static const fz_route fz_routes[] = {
    {"POST", "/v1/chat/completions", 1}, {"POST", "/v1/messages", 2}, {"POST", "/v1/messages/count_tokens", 2},
    {"GET", "/health", 0}, {"GET", "/v1/models", 0}, {"POST", "/v1/unknown", 1}, {"DELETE", "/health", 0},
};
static const int fz_route_status[] = {200, 200, 200, 200, 200, 404, 405};
#define FZ_ROUTES (sizeof(fz_routes) / sizeof(fz_routes[0]))

#define PICK(list) (list)[fz_below(sizeof(list) / sizeof((list)[0]))]

/* The mutations of a request's head; FZ_HEAD_AS_IS is none. */
enum { FZ_HEAD_AS_IS, H_METHOD, H_PATH, H_VERSION, H_NAME, H_VALUE, H_LENGTH, H_TWO_LENGTHS, H_CHUNKED, H_EXPECT, H_BARE_LF, H_LONG_LINE, H_NUL, H_FOLDED,
       H_MANY_LINES, H_RAW, FZ_HEADS };

static void put_header(fz_buf *out, const char *name, const char *value) {
    fz_puts(out, name); fz_puts(out, ": "); fz_puts(out, value); fz_puts(out, "\r\n");
}

/* The key's header lines: one case in four the right one, else one of fourteen changes of it (three of them still carry the key). */
static void put_key(fz_buf *out) {
    static const char key[] = FZ_LIVE_KEY;
    const size_t n = sizeof(key) - 1u, at = fz_below(n);
    uint8_t changed[sizeof(key)];
    memcpy(changed, key, sizeof(key));
    changed[at] ^= (uint8_t)(1u << fz_below(7u));
    const uint8_t after = (uint8_t)(fz_rng() >> 56);
    switch (fz_below(4u) ? fz_below(14u) : 14u) {
        case 0: break;
        case 1: fz_puts(out, "aUTHORIZATION:bEARER \t " FZ_LIVE_KEY " \t\r\n"); break;
        case 2: fz_puts(out, "Authorization: Bearer "); fz_put(out, key, at); fz_puts(out, "\r\n"); break;
        case 3: fz_puts(out, "Authorization: Bearer " FZ_LIVE_KEY); fz_put(out, &after, 1u); fz_puts(out, "\r\n"); break;
        case 4: fz_puts(out, "Authorization: Bearer "); fz_put(out, changed, n); fz_puts(out, "\r\n"); break;
        case 5: fz_puts(out, "x-api-key: "); fz_put(out, changed, n); fz_puts(out, "\r\n"); break;
        case 6: put_header(out, "X-Api-Key", FZ_LIVE_KEY); break;
        case 7: put_header(out, "Proxy-Authorization", "Bearer " FZ_LIVE_KEY); break;
        case 8: put_header(out, "Authorization", "Bearer " FZ_LIVE_KEY); put_header(out, "Authorization", "Bearer " FZ_LIVE_KEY); break;
        case 9: put_header(out, "Authorization", "Bearer x"); put_header(out, "Authorization", "Bearer " FZ_LIVE_KEY); break;
        case 10: put_header(out, "Authorization", "Basic " FZ_LIVE_KEY); break;
        case 11: put_header(out, "Authorization", FZ_LIVE_KEY); break;
        case 12: put_header(out, "Authorization", "Bearer" FZ_LIVE_KEY); break;
        case 13: put_header(out, "Authorization ", "Bearer " FZ_LIVE_KEY); break;
        default: put_header(out, "Authorization", "Bearer " FZ_LIVE_KEY); break;
    }
}

/* L7: the harness's own strict reading of "this request carries the key". */
static int carries_key(const uint8_t *p, size_t n) {
    static const char key[] = FZ_LIVE_KEY;
    const size_t head = header_block(p, n), k = sizeof(key) - 1u;
    fz_word name, v;
    for (size_t at = 0; head != SIZE_MAX && next_header(p, &at, head, &name, &v);) {
        if (is_name(name, "Authorization") && v.n > 7u && strncasecmp(v.s, "Bearer", 6u) == 0 && (v.s[6] == ' ' || v.s[6] == '\t')) {
            size_t from = 7u;
            while (from < v.n && (v.s[from] == ' ' || v.s[from] == '\t')) from++;
            if (v.n - from == k && memcmp(v.s + from, key, k) == 0) return 1;
        }
        if (is_name(name, "x-api-key") && v.n == k && memcmp(v.s, key, k) == 0) return 1;   /* Anthropic's header (redlite_native_server.h) */
    }
    return 0;
}

static int asks_health(const uint8_t *p, size_t n) {   /* the one request that needs no key */
    static const char *const start[] = {"GET /health", "GET /v1/health"};
    for (size_t i = 0; i < 2u; ++i) {
        const size_t k = strlen(start[i]);
        if (n > k && memcmp(p, start[i], k) == 0 && (p[k] == ' ' || p[k] == '?')) return 1;
    }
    return 0;
}

/* The whole request into out; body_len is what Content-Length says. */
static void live_request(fz_buf *out, const fz_route *r, const fz_buf *body, size_t body_len, int right_key, int change) {
    static const fz_word methods[] = {W(""), W("GET"), W("PUT"), W("HEAD"), W("OPTIONS"), W("post"), W("POST "), W("POSTPOSTPOSTPOSTPOST")};
    static const fz_word paths[] = {W(""), W("/"), W("*"), W("/health?x=1"), W("/v1/health"), W("//health"), W("/health/"), W("/v1/models/fuzz"), W("/v1/models/"),
        W("/v1/models/\xF0\x9F\x98"), W("/v1/modelsx"), W("/v1/chat/completions?a=b"), W("/v1/chat/completions/"), W("/v1/messages#x"), W("/v1/messages%20"),
        W("http://127.0.0.1/health"), W("/" K64 K64 K64 K64)};
    static const fz_word versions[] = {W(""), W("HTTP/1.0"), W("HTTP/1."), W("HTTP/2"), W("http/1.1"), W("HTTP/1.1 "), W("HTTP/1.1 HTTP/1.1")};
    static const fz_word names[] = {W("Content-Length"), W("Content-Type"), W("Authorization"), W("anthropic-version"), W("Transfer-Encoding"), W("Expect"), W("x-api-key")};
    static const fz_word lengths[] = {W("-1"), W("+5"), W("0x10"), W("99999999999999999999"), W(" 5"), W("5 "), W("5, 5"), W(""), W("0"), W("40000000"), W("70000000")};
    fz_word method = {r->method, strlen(r->method)}, path = {r->path, strlen(r->path)}, version = W("HTTP/1.1");
    char length[32];
    snprintf(length, sizeof(length), "%zu", body_len);
    const char *second = NULL, *first = length;
    const int dictionary = fz_below(3u) == 0;
    if (change == H_METHOD) method = dictionary ? fz_pick_word() : PICK(methods);
    if (change == H_PATH) path = dictionary ? fz_pick_word() : PICK(paths);
    if (change == H_VERSION) version = dictionary ? fz_pick_word() : PICK(versions);
    if (change == H_LENGTH) first = PICK(lengths).s;
    if (change == H_TWO_LENGTHS) second = dictionary ? length : PICK(lengths).s;
    out->len = 0;
    fz_put(out, method.s, method.n); fz_puts(out, " ");
    fz_put(out, path.s, path.n); fz_puts(out, " ");
    fz_put(out, version.s, version.n); fz_puts(out, "\r\n");
    put_header(out, "Host", "127.0.0.1");
    if (live_round->key && right_key) put_header(out, "Authorization", "Bearer " FZ_LIVE_KEY); else if (live_round->key) put_key(out);
    if (r->body == 2) put_header(out, "anthropic-version", "2023-06-01");
    if (change == H_NAME || change == H_VALUE) {   /* a word in one of the two, a known header half of the time */
        const fz_word word = fz_pick_word(), known = PICK(names);
        const fz_word name = change == H_NAME ? word : known;
        fz_put(out, name.s, name.n); fz_puts(out, ": ");
        if (change == H_VALUE) fz_put(out, word.s, word.n); else fz_puts(out, "5");
        fz_puts(out, "\r\n");
    }
    if (change == H_CHUNKED) put_header(out, "Transfer-Encoding", "chunked");
    if (change == H_EXPECT) put_header(out, "Expect", "100-continue");
    if (change == H_FOLDED) put_header(out, "X-Folded", "a\r\n\tContent-Length: 3");
    if (change == H_LONG_LINE) { fz_puts(out, "X-Long: "); fz_put(out, fz_long_word, sizeof(fz_long_word)); fz_puts(out, "\r\n"); }
    if (change == H_MANY_LINES) for (int i = 0; i < 200; ++i) put_header(out, "X-Many", "a: b");
    if (r->body) {
        put_header(out, "Content-Type", "application/json");
        put_header(out, "Content-Length", first);
        if (second) put_header(out, "Content-Length", second);
    }
    if (change == H_BARE_LF) {   /* one of its line ends */
        size_t at = fz_below(out->len);
        while (out->data[at] != '\r') at = at ? at - 1u : out->len - 1u;
        memmove(out->data + at, out->data + at + 1u, out->len - at - 1u);
        out->len--;
    }
    if (change == H_NUL) out->data[fz_below(out->len)] = 0;
    fz_puts(out, "\r\n");
    if (change == H_RAW) {
        fz_buf m = {0};
        fz_mutate_raw(&m, out->data, out->len, out->data, out->len);
        fz_free(out);
        *out = m;
    }
    if (r->body && body->len) fz_put(out, body->data, body->len);
}

/* A request of the random part: in 16 cases 8 change the model's output, 4 the body, 3 the head, 1 is cut. */
static fz_buf lm_output, lm_body, lm_changed;   /* freed at the end of the stage */

static void live_mutant(fz_buf *req) {
    const size_t kind = fz_below(16u), pick = fz_below(9u);
    const fz_route *r = kind >= 12u ? &fz_routes[fz_below(FZ_ROUTES)] : &fz_routes[pick / 4u];
    const int anthropic = r->body == 2;
    const fz_output *o = &PICK(fz_outputs);
    int escaped = o->escaped, extra = 0;
    lm_output.len = 0;
    fz_put(&lm_output, o->w.s, o->w.n);
    if (kind < 8u && fz_below(8u)) {   /* an escaped one becomes text: its backslashes are escaped again */
        const fz_output *other = &PICK(fz_outputs);
        fz_mutate_raw(&lm_output, (const uint8_t *)o->w.s, o->w.n, (const uint8_t *)other->w.s, other->w.n);
        escaped = 0;
    }
    if (fz_below(2u)) extra |= FZ_STREAM;
    if (fz_below(4u) == 0) extra |= FZ_STOP;
    if (fz_below(2u)) extra |= FZ_TOOLS;
    live_body(&lm_body, anthropic, fz_below(fz_seed_count(anthropic)), lm_output.data ? lm_output.data : (const uint8_t *)"", lm_output.len, escaped, extra);
    const fz_buf *sent = &lm_body;
    size_t length = lm_body.len;
    if (kind >= 8u && kind < 12u) {
        if (fz_below(2u)) fz_mutate_value(&lm_changed, lm_body.data, lm_body.len);
        else {
            const char *other = fz_seed_body(anthropic, fz_below(fz_seed_count(anthropic)));
            fz_mutate_raw(&lm_changed, lm_body.data, lm_body.len, (const uint8_t *)other, strlen(other));
        }
        sent = &lm_changed;
        if (fz_below(2u)) length = lm_changed.len;
    }
    live_request(req, r, sent, length, 0, kind >= 12u && kind < 15u ? 1 + (int)fz_below(FZ_HEADS - 1u) : FZ_HEAD_AS_IS);
    if (kind == 15u || live_round->stall) req->len = fz_below(req->len);   /* the stall round: the server always waits */
}

/* ---- the cases */

typedef struct { unsigned long cases, reached, refused, open; } fz_tally;   /* open: cases that carry the key, where one is needed */

/* The same request with another chunking of the model's output. */
static void live_exchange(const uint8_t *p, size_t n, int waits, int chunking, fz_answer *a) {
    pthread_mutex_lock(&live.mu);
    live.chunking = chunking;
    live.chunk_seed = (fz_index + 1u) * FZ_DEFAULT_SEED;
    pthread_mutex_unlock(&live.mu);
    exchange(p, n, waits && !live_round->stall, &a->raw);
    check_answer(a, p, n, waits);
    if (live_ended()) fz_fail("L1, round %s: the server ended", live_round->name);
}

static fz_answer live_answer;
static fz_facts live_facts[2];

/* One request, and twice more when it reached generate (L5). Returns the status of the answer, 0 when it is empty. */
static int live_case(unsigned long index, const uint8_t *p, size_t n, fz_tally *t) {
    fz_answer *a = &live_answer;
    const int waits = request_waits(p, n);
    unsigned long generated, counted, g, c;
    live_counts(&generated, &counted);
    case_begin("live", index, p, n);
    live_exchange(p, n, waits, 0, a);
    const int status = a->status, sse = a->sse, key = !live_round->key || carries_key(p, n);
    live_counts(&g, &c);
    if (!key && status >= 200 && status < 300 && !asks_health(p, n)) fz_fail("L7, round %s: status %d without the key", live_round->name, status);
    if (g > generated && !live_round->stall) {
        read_facts(&live_facts[0], a);
        if (live_round->format == RL_TOOLS_JSON) check_stops(&live_facts[0]);
        for (int chunking = 1; chunking < 3; ++chunking) {
            live_exchange(p, n, waits, chunking, a);
            read_facts(&live_facts[1], a);
            const char *what = a->status != status || a->sse != sse ? "status" : !same_bytes(&live_facts[0].text, &live_facts[1].text) ? "text" :
                               !same_bytes(&live_facts[0].reasoning, &live_facts[1].reasoning) ? "reasoning" :
                               !same_bytes(&live_facts[0].rest, &live_facts[1].rest) ? "tool calls, the finish reason or another member" : NULL;
            if (what) fz_fail("L5, round %s: with the output in %s the answer has another %s", live_round->name, chunking == 1 ? "single bytes" : "random pieces", what);
        }
    }
    const double ms = fz_now_ms() - fz_started;
    if (ms > FZ_LIVE_MS) fz_fail("L8, round %s: the case took %.0f ms", live_round->name, ms);
    t->cases++;
    t->reached += g + c > generated + counted;
    t->refused += status >= 400;
    t->open += (unsigned long)key;
    return status;
}

static void seed_case(const fz_route *r, int anthropic, size_t seed, const uint8_t *output, size_t n, int escaped, int extra, int status, fz_tally *t) {
    fz_buf body = {0}, req = {0};
    live_body(&body, anthropic, seed, output, n, escaped, extra);
    live_request(&req, r, &body, body.len, 1, FZ_HEAD_AS_IS);
    const int got = live_case(t->cases, req.data, req.len, t);
    fz_free(&body);
    if (got != status) fz_fail("round %s: a seed of %s %s got %d, not %d", live_round->name, r->method, r->path, got, status);
    fz_free(&req);
}

/* Defects this stage was for: stops that overlap each other or the opening of a tool call. What the client got depended on how
 * the model's output was cut into pieces. */
#define CALL_SHORT "<tool_call>{\"name\":\"get_weather\"}</tool_call>"
static const struct { const char *stops, *output; } fz_overlaps[] = {
    {"\"abc\",\"b\"", "xabcd"}, {"\"abc\",\"ab\"", "xabcd"}, {"\"<tool\"", "Go x" CALL_SHORT}, {"\"x<tool_call>{\"", "Go x" CALL_SHORT},
    {"\"x<tool_call>\"", "Go x" CALL_SHORT}, {"\"_call>\"", "Go x" CALL_SHORT},
};

static void live_overlaps(fz_tally *t) {
    fz_buf body = {0}, req = {0};
    for (size_t i = 0; i < 4u * (sizeof(fz_overlaps) / sizeof(fz_overlaps[0])); ++i) {   /* both APIs, with and without a stream */
        const int a = (int)(i & 1u);
        const char *output = fz_overlaps[i / 4u].output;
        live_body(&body, a, 0, (const uint8_t *)output, strlen(output), 0, FZ_TOOLS | (i & 2u ? FZ_STREAM : 0));
        body.len--;   /* the last '}' */
        fz_puts(&body, a ? ",\"stop_sequences\":[" : ",\"stop\":["); fz_puts(&body, fz_overlaps[i / 4u].stops); fz_puts(&body, "]}");
        live_request(&req, &fz_routes[a], &body, body.len, 1, FZ_HEAD_AS_IS);
        if (live_case(t->cases, req.data, req.len, t) != 200) fz_fail("round %s: overlapping stops %zu refused", live_round->name, i / 4u);
    }
    fz_free(&body);
    fz_free(&req);
}

static void live_signed_length(fz_tally *t) {   /* Content-Length "+N" was read as N */
    static const char field[] = "Content-Length: ";
    const uint64_t state = fz_state;   /* live_request draws: the random cases stay those of the recorded runs */
    for (size_t i = 0; i < 2u; ++i) {
        fz_buf body = {0}, req = {0}, sent = {0};
        live_body(&body, (int)i, 0, (const uint8_t *)"x", 1u, 0, 0);
        live_request(&req, &fz_routes[i], &body, body.len, 1, FZ_HEAD_AS_IS);
        const size_t at = (size_t)(fz_find(req.data, req.len, field, sizeof(field) - 1u) - req.data) + sizeof(field) - 1u;
        fz_put(&sent, req.data, at); fz_puts(&sent, "+"); fz_put(&sent, req.data + at, req.len - at);
        const int got = live_case(t->cases, sent.data, sent.len, t);
        if (got != 400) fz_fail("round %s: %s with a sign before its Content-Length got %d, not 400", live_round->name, fz_routes[i].path, got);
        fz_free(&body); fz_free(&req); fz_free(&sent);
    }
    fz_state = state;
}

/* dev89: a forced call whose value quotes its closing tags and goes on is no call, on the format that forces. */
static void live_forced(fz_tally *t) {
    static const char cut[] = "<parameter=p>\nx </parameter>\n</function>\n</tool_call>\ny\n</parameter>\n</function>\n</tool_call>";
    const uint64_t state = fz_state;   /* as live_signed_length: the random cases stay those of the recorded runs */
    for (int i = 0; i < 4 && live_round->format == RL_TOOLS_QWEN4; ++i) {   /* both APIs, with and without a stream */
        const int a = i & 1;
        fz_buf body = {0}, req = {0};
        live_body(&body, a, 0, (const uint8_t *)cut, sizeof(cut) - 1u, 0, FZ_TOOLS | (i & 2 ? FZ_STREAM : 0));
        body.len--;   /* the last '}' */
        fz_puts(&body, a ? ",\"tool_choice\":{\"type\":\"tool\",\"name\":\"get_weather\"}}"
                         : ",\"tool_choice\":{\"type\":\"function\",\"function\":{\"name\":\"get_weather\"}}}");
        live_request(&req, &fz_routes[a], &body, body.len, 1, FZ_HEAD_AS_IS);
        if (live_case(t->cases, req.data, req.len, t) != 200) fz_fail("round %s: a forced request refused", live_round->name);
        const fz_buf *got = &live_answer.raw;   /* of the last chunking */
        if (fz_find(got->data, got->len, "\"tool_use\"", 10u) || fz_find(got->data, got->len, "\"tool_calls\":[", 14u))
            fz_fail("round %s: a forced call cut at a quoted closing tag was sent", live_round->name);
        fz_free(&body);
        fz_free(&req);
    }
    fz_state = state;
}

/* Every route, every body and every output once, then a call cut at every third byte, then what was a defect. */
static void live_seeds(void) {
    fz_tally t = {0, 0, 0, 0};
    for (size_t i = 0; i < FZ_ROUTES; ++i)
        seed_case(&fz_routes[i], fz_routes[i].body == 2, 0, (const uint8_t *)"x", 1u, 0, 0, fz_route_status[i], &t);
    for (int a = 0; a < 2; ++a) {
        for (size_t i = 0; i < fz_seed_count(a); ++i)
            for (int stream = 0; stream < 2; ++stream) seed_case(&fz_routes[a], a, i, (const uint8_t *)"Hello.", 6u, 0, stream * FZ_STREAM, 200, &t);
        for (size_t i = 0; i < FZ_OUTPUTS; ++i)
            for (int tools = 0; tools < 2; ++tools) {
                const fz_output *o = &fz_outputs[i];
                seed_case(&fz_routes[a], a, 0, (const uint8_t *)o->w.s, o->w.n, o->escaped, (tools ? FZ_TOOLS : FZ_STOP) | (tools == a ? FZ_STREAM : 0), 200, &t);
            }
    }
    const fz_word call = live_round->format == RL_TOOLS_JSON ? (fz_word)W(CALL_JSON) : (fz_word)W(CALL_XML);
    for (size_t k = 0; k < call.n; k += 3u)
        seed_case(&fz_routes[k / 3u & 1u], (int)(k / 3u & 1u), 0, (const uint8_t *)call.s, k, 0, FZ_TOOLS | (k / 6u & 1u ? FZ_STREAM : 0), 200, &t);
    live_overlaps(&t);
    live_signed_length(&t);
    live_forced(&t);
}

static void live_health(void) {   /* L1, at the end of a round */
    static const char req[] = "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n";
    fz_buf answer = {0};
    exchange((const uint8_t *)req, sizeof(req) - 1u, 0, &answer);
    if (answer.len < 13u || memcmp(answer.data, "HTTP/1.1 200 ", 13u) != 0 || !fz_find(answer.data, answer.len, "\"status\":\"ok\"", 13u))
        fz_fail("L1, round %s: GET /health does not answer ok", live_round->name);
    fz_free(&answer);
}

/* The core writes a line per request and the port it listens on: kept off the terminal but in a replay. A sanitizer report goes
 * to descriptor 2 and stays. (Where stdout and stderr cannot be assigned the lines stay too: the fuzz's own start with
 * "server fuzz".) */
static void live_quiet(int on) {
#if defined(__APPLE__) || defined(__GLIBC__)
    static FILE *out, *null;
    if (on) {
        if (!(null = fopen("/dev/null", "w"))) fz_fail("cannot open /dev/null");
        fflush(stdout);
        out = stdout;
        stdout = stderr = null;
    } else {
        stdout = out;
        stderr = fz_err;
        fclose(null);
    }
#else
    (void)on;
#endif
}

static void live_free(void) {
    fz_free(&live.output); fz_free(&live_answer.raw);
    fz_free(&lm_output); fz_free(&lm_body); fz_free(&lm_changed);
    for (int i = 0; i < 2; ++i) { fz_free(&live_facts[i].text); fz_free(&live_facts[i].reasoning); fz_free(&live_facts[i].rest); }
}

static void stage_live(unsigned long iterations) {
    fz_tally t = {0, 0, 0, 0};
    fz_buf req = {0};
    fz_reseed();
    live_quiet(1);
    for (size_t r = 0; r < FZ_ROUNDS; ++r) {
        const int stall = fz_rounds[r].stall;
        const unsigned long cases = iterations / (stall ? 400u : 8u);
        fz_tally round = {0, 0, 0, 0};
        live_files = open_files();
        server_start(&fz_rounds[r]);
        if (!stall) live_seeds();
        for (unsigned long i = 0; i < cases; ++i) {
            if (i && i % FZ_SERVER_CASES == 0) { server_stop(); server_start(&fz_rounds[r]); }
            live_mutant(&req);
            (void)live_case(i, req.data, req.len, &round);
        }
        server_stop();
        if (!stall && round.open >= 60u && round.reached * 10u < round.open * 3u)
            fz_fail("only %lu of %lu cases of round %s reached the backend", round.reached, round.open, fz_rounds[r].name);
        t.cases += round.cases; t.reached += round.reached; t.refused += round.refused;
    }
    live_quiet(0);
    fz_free(&req);
    live_free();
    printf("server fuzz live: %lu cases, %lu reached the backend, %lu refused\n", t.cases, t.reached, t.refused);
    fflush(stdout);
}

/* ------------------------------------------------------------------ stage storm: many clients, a full queue, loads and unloads */

/* The seed fixes what each client thread does, not when: a failure names the stage, the round and the seed, and there is no
 * input to replay. Invariants: T1 rl_server_run returns 1 within 5 s of the stop flag, and no reader is left behind; T2 a
 * client that stayed got one whole answer or one error in its API's shape; T3 generate, load and unload never overlap, and
 * generate never runs unloaded; T4 no descriptors pile up. */
#define FZ_STORM_CLIENTS 12u
#define FZ_STORM_PAUSE_MS 1200.0   /* all clients quiet at once: longer than --idle-unload 1 */

static struct {
    pthread_mutex_t mu;
    uint64_t x;                       /* the backend's PRNG */
    int loaded, changing, generating, counting;
    double t0, pause_at, resume_at, after_ms;   /* the pause begins at t0 + pause_at; resume_at: 0 until all are parked */
    unsigned parked;
    unsigned long requests, unloads, failed_loads, full_queue, resets;
    atomic_int stopping;
} storm = {.mu = PTHREAD_MUTEX_INITIALIZER};

static uint64_t storm_draw(uint64_t n) {   /* of the backend's PRNG */
    pthread_mutex_lock(&storm.mu);
    const uint64_t v = (fz_step(&storm.x) >> 16) % n;
    pthread_mutex_unlock(&storm.mu);
    return v;
}

static int storm_generate(void *ctx, const rl_chat_request *r, rl_server_emit_fn emit, void *sink, rl_server_result *result,
                          int *status, char *error, size_t cap) {
    (void)ctx; (void)r; (void)status;
    pthread_mutex_lock(&storm.mu);
    if (!storm.loaded || storm.changing || storm.generating)
        fz_fail("T3: generate with loaded=%d, a load or unload running=%d, another generate=%d", storm.loaded, storm.changing, storm.generating);
    storm.generating = 1;
    pthread_mutex_unlock(&storm.mu);
    const uint64_t pieces = storm_draw(41u);
    const int failing = storm_draw(16u) == 0;
    result->prompt_tokens = 1;
    for (uint64_t i = 0; i < pieces; ++i) {
        fz_sleep_ms((long)storm_draw(6u));
        result->completion_tokens++;
        if (!emit(sink, "tk ", 3u)) break;
    }
    pthread_mutex_lock(&storm.mu);
    storm.generating = 0;
    pthread_mutex_unlock(&storm.mu);
    if (failing) snprintf(error, cap, "the storm's backend failed");
    return !failing;
}

static int storm_count(void *ctx, const rl_chat_request *r, uint32_t *tokens, int *status, char *error, size_t cap) {
    (void)ctx; (void)r; (void)status; (void)error; (void)cap;
    pthread_mutex_lock(&storm.mu);
    storm.counting++;
    pthread_mutex_unlock(&storm.mu);
    fz_sleep_ms((long)storm_draw(31u));   /* a reader is in here when the stop flag is set */
    pthread_mutex_lock(&storm.mu);
    storm.counting--;
    pthread_mutex_unlock(&storm.mu);
    *tokens = 1;
    return 1;
}

static void storm_change(int load) {   /* T3: the start of a load or an unload */
    pthread_mutex_lock(&storm.mu);
    if (storm.changing || storm.generating || storm.loaded == load)
        fz_fail("T3: %s with loaded=%d, a load or unload running=%d, a generate running=%d", load ? "load" : "unload",
                storm.loaded, storm.changing, storm.generating);
    storm.changing = 1;
    storm.loaded = 0;
    pthread_mutex_unlock(&storm.mu);
}

static int storm_load(void *ctx, char *error, size_t cap) {
    (void)ctx;
    storm_change(1);
    fz_sleep_ms(50 + (long)storm_draw(101u));
    const int ok = storm_draw(8u) != 0;
    pthread_mutex_lock(&storm.mu);
    storm.changing = 0;
    storm.loaded = ok;
    storm.failed_loads += !ok;
    pthread_mutex_unlock(&storm.mu);
    if (!ok) snprintf(error, cap, "the storm's load failed");
    return ok;
}

static void storm_unload(void *ctx) {
    (void)ctx;
    storm_change(0);
    fz_sleep_ms((long)storm_draw(21u));
    pthread_mutex_lock(&storm.mu);
    storm.changing = 0;
    storm.unloads++;
    pthread_mutex_unlock(&storm.mu);
}

static void *storm_main(void *unused) {
    const int rc = rl_server_run(&live_cfg, &live_backend, &live.stop, live_error, sizeof(live_error));
    pthread_mutex_lock(&storm.mu);
    if (storm.counting || storm.generating || storm.changing)
        fz_fail("T1: rl_server_run returned with count_tokens=%d, generate=%d, a load or unload=%d still running",
                storm.counting, storm.generating, storm.changing);
    pthread_mutex_unlock(&storm.mu);
    pthread_mutex_lock(&live.mu);
    live.rc = rc;
    live.ended = 1;
    pthread_mutex_unlock(&live.mu);
    return unused;
}

/* One connection of a client thread. A send or a receive that the server reset sets *reset. */
static int storm_connect(void) {
    for (int tries = 0; tries < 200; ++tries) {
        const int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0) break;
        if (connect(fd, (const struct sockaddr *)&live_at, sizeof(live_at)) == 0) {
            const struct timeval tv = {2 * FZ_LIVE_MS / 1000, 0};
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
            return fd;
        }
        close(fd);
        if (atomic_load(&storm.stopping)) break;
        fz_sleep_ms(2);
    }
    if (!atomic_load(&storm.stopping)) fz_fail("T2: cannot connect before the stop flag");
    return -1;
}

static void storm_close(int fd) {
    const struct linger now = {1, 0};   /* as exchange(): the ports are not kept */
    setsockopt(fd, SOL_SOCKET, SO_LINGER, &now, sizeof(now));
    close(fd);
}

static int storm_send(int fd, const char *p, size_t n) {
    while (n) {
        const ssize_t k = send(fd, p, n, 0);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        p += k; n -= (size_t)k;
    }
    return 1;
}

/* Reads to the end of the stream, or until needle has arrived. 0 when the connection was reset. */
static int storm_recv(int fd, fz_buf *answer, const char *needle) {
    for (;;) {
        char chunk[4096];
        const ssize_t k = recv(fd, chunk, sizeof(chunk), 0);
        if (k < 0 && errno == EINTR) continue;
        if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) fz_fail("T2: nothing for 10 s after %zu bytes of an answer", answer->len);
        if (k <= 0) return k == 0;
        fz_put(answer, chunk, (size_t)k);
        if (needle && fz_find(answer->data, answer->len, needle, strlen(needle))) return 1;
    }
}

static size_t storm_times(const uint8_t *p, size_t n, const char *needle) {
    size_t times = 0;
    const size_t m = strlen(needle);
    for (const uint8_t *at; (at = fz_find(p, n, needle, m)) != NULL; n -= (size_t)(at - p) + m, p = at + m) ++times;
    return times;
}

enum { FZ_STORM_JSON, FZ_STORM_STREAM, FZ_STORM_COUNT, FZ_STORM_HEALTH };

/* T2. An answer that began is whole, stop flag or not. */
static void storm_check(const fz_buf *a, int what, int anthropic) {
    const uint8_t *p = a->data;
    const size_t head = header_block(p, a->len);
    if (a->len < 13u || head == SIZE_MAX || memcmp(p, "HTTP/1.1 ", 9u) != 0)
        fz_fail("T2: %zu bytes that are no answer: %.*s", a->len, (int)(a->len < 200u ? a->len : 200u), (const char *)p);
    const int status = (p[9] - '0') * 100 + (p[10] - '0') * 10 + (p[11] - '0');
    const uint8_t *body = p + head + 4u;
    const size_t n = a->len - head - 4u;
    if (storm_times(p, a->len, "HTTP/1.1 ") != 1u) fz_fail("T2: two answers on one connection");
    int sse = 0;
    long long length = -1;
    fz_word name, value;
    for (size_t at = 0; next_header(p, &at, head, &name, &value);) {
        if (is_name(name, "Content-Length")) length = (long long)strtoull(value.s, NULL, 10);
        if (is_name(name, "Content-Type")) sse = value.n == 17u && memcmp(value.s, "text/event-stream", 17u) == 0;
    }
    if (status != 200 && status != 408 && status != 500 && status != 503) fz_fail("T2: status %d: %.*s", status, (int)n, (const char *)body);
    if (sse) {
        if (what != FZ_STORM_STREAM || status != 200) fz_fail("T2: a stream that was not asked for");
        const size_t done = storm_times(body, n, anthropic ? "event: message_stop\n" : "data: [DONE]\n");
        const size_t failed = storm_times(body, n, anthropic ? "event: error\n" : "data: {\"error\":{");
        if (done + failed != 1u || n < 2u || memcmp(body + n - 2u, "\n\n", 2u) != 0)
            fz_fail("T2: a stream with %zu ends and %zu errors: %.*s", done, failed, (int)(n < 600u ? n : 600u), (const char *)body + (n < 600u ? 0 : n - 600u));
        const fz_answer events = {.body = body, .body_len = n};
        fz_word event;
        for (size_t at = 0; next_event(&events, &at, &event);)
            if (!is_name(event, "[DONE]") && !fz_json_valid(event.s, event.n)) fz_fail("T2: an event is not JSON");
        return;
    }
    if (length != (long long)n) fz_fail("T2: status %d, Content-Length %lld and %zu bytes", status, length, n);
    if (!fz_json_valid((const char *)body, n)) fz_fail("T2: the body of status %d is not JSON", status);
    /* the fixed 503 of a connection no reader took is not read, so it cannot know its API; neither can a 408 */
    const int unread = status == 408 || (status == 503 && storm_times(body, n, "too many requests are being read"));
    if (status != 200) {
        const int a_shape = n > 16u && memcmp(body, "{\"type\":\"error\",", 16u) == 0;
        if (!storm_times(body, n, "\"error\":{") || (!unread && what != FZ_STORM_HEALTH && a_shape != anthropic))
            fz_fail("T2: an error of the wrong shape: %.*s", (int)n, (const char *)body);
    } else {
        const char *want = what == FZ_STORM_COUNT ? "{\"input_tokens\":" : what == FZ_STORM_HEALTH ? "\"status\":\"ok\"" :
                           anthropic ? "\"type\":\"message\"" : "\"object\":\"chat.completion\"";
        if (what == FZ_STORM_STREAM || !storm_times(body, n, want)) fz_fail("T2: status 200 without %s: %.*s", want, (int)n, (const char *)body);
    }
    if (status == 503 && storm_times(body, n, "requests already waiting")) {
        pthread_mutex_lock(&storm.mu);
        storm.full_queue++;
        pthread_mutex_unlock(&storm.mu);
    }
}

static size_t storm_request(char *out, size_t cap, int what, int anthropic, int stream) {
    if (what == FZ_STORM_HEALTH) return (size_t)snprintf(out, cap, "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n");
    char body[192];
    const int n = snprintf(body, sizeof(body), "{%s\"stream\":%s,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}",
                           anthropic ? "\"max_tokens\":64," : "", stream ? "true" : "false");
    return (size_t)snprintf(out, cap, "POST %s HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s",
                            what == FZ_STORM_COUNT ? "/v1/messages/count_tokens" : anthropic ? "/v1/messages" : "/v1/chat/completions", n, body);
}

/* A request sent in the given way by a client that stays for its answer. */
static void storm_stay(uint64_t *x, int what, int anthropic, int in_pieces) {
    char req[512];
    const size_t n = storm_request(req, sizeof(req), what, anthropic, what == FZ_STORM_STREAM);
    const int after = atomic_load(&storm.stopping);
    const int fd = storm_connect();
    if (fd < 0) return;
    int sent = 1;
    const double began = fz_now_ms();
    if (in_pieces) {   /* at most 5 pauses of 20 ms: inside the header and body deadlines */
        const size_t piece = n / 6u + 1u;
        for (size_t at = 0; sent && at < n; at += piece) {
            if (at) fz_sleep_ms(1 + (long)((fz_step(x) >> 16) % 20u));
            sent = storm_send(fd, req + at, n - at < piece ? n - at : piece);
        }
    } else sent = storm_send(fd, req, n);
    fz_buf answer = {0};
    const int whole = storm_recv(fd, &answer, NULL);
    storm_close(fd);
    /* what may end without an answer: a request the server did not read when the stop flag was set, and a reset (a full
     * backlog turns a connection away without reading it) */
    if (answer.len && whole) storm_check(&answer, what, anthropic);
    else if (whole && sent && !after && !atomic_load(&storm.stopping))
        fz_fail("T2: closed without an answer (what=%d anthropic=%d pieces=%d, %.0f ms after the connect)", what, anthropic, in_pieces, fz_now_ms() - began);
    else if (!whole && answer.len && !atomic_load(&storm.stopping)) {   /* reset after an answer the server gave before it had the request */
        const int early = fz_find(answer.data, answer.len, "too many requests are being read", 32u) != NULL ||
                          (in_pieces && fz_find(answer.data, answer.len, "request timed out", 17u) != NULL);
        if (!early) fz_fail("T2: reset after %zu bytes of an answer: %.*s", answer.len, (int)(answer.len < 600u ? answer.len : 600u), (const char *)answer.data);
    }
    pthread_mutex_lock(&storm.mu);
    storm.requests++;
    storm.resets += !whole || !sent;
    pthread_mutex_unlock(&storm.mu);
    fz_free(&answer);
}

/* A client that leaves: at once, while queued, or when the first piece of its answer has arrived. */
static void storm_leave(uint64_t *x, int anthropic, int after_first) {
    char req[512];
    const size_t n = storm_request(req, sizeof(req), FZ_STORM_JSON, anthropic, after_first || (fz_step(x) >> 63));
    const int fd = storm_connect();
    if (fd < 0) return;
    (void)storm_send(fd, req, n);
    fz_buf answer = {0};
    if (after_first) (void)storm_recv(fd, &answer, "tk ");
    else fz_sleep_ms((long)((fz_step(x) >> 16) % 101u));
    if (fz_step(x) >> 63) storm_close(fd); else close(fd);
    fz_free(&answer);
}

static void storm_half(uint64_t *x) {
    char req[512];
    const size_t n = storm_request(req, sizeof(req), FZ_STORM_JSON, 0, 0);
    const int fd = storm_connect();
    if (fd < 0) return;
    (void)storm_send(fd, req, (size_t)((fz_step(x) >> 16) % n));
    close(fd);
}

/* The pause all clients take together: each waits here until the last has arrived and FZ_STORM_PAUSE_MS have passed. */
static int storm_pausing(void) {
    pthread_mutex_lock(&storm.mu);
    const double now = fz_now_ms();
    const int due = now >= storm.t0 + storm.pause_at && (storm.resume_at == 0.0 || now < storm.resume_at);
    pthread_mutex_unlock(&storm.mu);
    return due;
}

static void storm_park(void) {
    pthread_mutex_lock(&storm.mu);
    if (++storm.parked == FZ_STORM_CLIENTS) storm.resume_at = fz_now_ms() + FZ_STORM_PAUSE_MS;
    pthread_mutex_unlock(&storm.mu);
    while (!atomic_load(&storm.stopping) && storm_pausing()) fz_sleep_ms(2);
}

static void *storm_client(void *user) {
    uint64_t x = *(const uint64_t *)user;
    int parked = 0;
    while (!atomic_load(&storm.stopping)) {
        if (!parked && storm_pausing()) { storm_park(); parked = 1; continue; }
        const uint64_t what = (fz_step(&x) >> 16) % 9u;
        const int anthropic = (int)(fz_step(&x) >> 63);
        switch (what) {
        case 0: storm_stay(&x, FZ_STORM_STREAM, anthropic, 0); break;
        case 1: storm_stay(&x, FZ_STORM_JSON, anthropic, 0); break;
        case 2: storm_leave(&x, anthropic, 0); break;
        case 3: storm_leave(&x, anthropic, 1); break;
        case 4: storm_half(&x); break;
        case 5: storm_stay(&x, fz_step(&x) >> 63 ? FZ_STORM_STREAM : FZ_STORM_JSON, anthropic, 1); break;
        case 6: storm_stay(&x, FZ_STORM_COUNT, 1, 0); break;
        case 7: storm_stay(&x, FZ_STORM_HEALTH, anthropic, 0); break;
        default: {
            const double until = fz_now_ms() + (double)((fz_step(&x) >> 16) % 1201u);
            while (!atomic_load(&storm.stopping) && fz_now_ms() < until && (parked || !storm_pausing())) fz_sleep_ms(2);
        }
        }
    }
    return NULL;
}

/* One server, twelve clients: they storm, all pause (the model unloads), they storm again, the stop flag is set. In a
 * quarter of the rounds it is set during the pause. */
static void storm_round(unsigned long round, int files) {
    char how[128];
    const int how_len = snprintf(how, sizeof(how), "storm round %lu, seed 0x%" PRIx64 ": no input, run --stage storm with this --seed and --iterations\n", round, fz_seed);
    case_begin("storm", round, how, (size_t)how_len);
    uint64_t seeds[FZ_STORM_CLIENTS];
    for (unsigned i = 0; i < FZ_STORM_CLIENTS; ++i) seeds[i] = fz_rng() | 1u;
    storm.x = fz_rng() | 1u;
    storm.loaded = 1;
    storm.changing = storm.generating = storm.counting = 0;
    storm.parked = 0;
    storm.pause_at = 100.0 + (double)fz_below(301u);
    storm.resume_at = 0.0;
    const int in_pause = fz_below(4u) == 0;
    storm.after_ms = in_pause ? -(double)fz_below((size_t)FZ_STORM_PAUSE_MS) : (double)(100u + fz_below(401u));
    atomic_store(&storm.stopping, 0);

    rl_server_config_default(&live_cfg);
    live_cfg.port = 0;
    live_cfg.write_timeout_s = 2;
    live_cfg.queue_max = 2;
    live_cfg.readers = 3;
    live_cfg.ping_ms = 20;
    live_cfg.idle_unload_s = 1;
    live_cfg.reader_wait_ms = 100;
    live_cfg.header_ms = live_cfg.body_grace_ms = 250;
    live_cfg.drain_nokey_ms = live_cfg.drain_ms = 100;
    live_backend = (rl_server_backend){.model_id = "fuzz", .generate = storm_generate, .tool_format = RL_TOOLS_QWEN4, .context = 32768u,
                                       .version = "fuzz", .count_tokens = storm_count, .load = storm_load, .unload = storm_unload};
    live.stop = 0;
    live.ended = live.rc = 0;
    live_error[0] = '\0';
    socklen_t len = sizeof(live_at);
    live_cfg.listen_fd = rl_server_bind(&live_cfg, live_error, sizeof(live_error));
    if (live_cfg.listen_fd < 0 || getsockname(live_cfg.listen_fd, (struct sockaddr *)&live_at, &len) != 0) fz_fail("no port: %s", live_error);
    if (pthread_create(&live_thread, NULL, storm_main, NULL) != 0) fz_fail("no thread");
    static const char health[] = "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n";
    const int first = live_connect();   /* waits for the listen: a client may not be refused before the stop flag */
    (void)storm_send(first, health, sizeof(health) - 1u);
    storm_close(first);

    storm.t0 = fz_now_ms();
    pthread_t clients[FZ_STORM_CLIENTS];
    for (unsigned i = 0; i < FZ_STORM_CLIENTS; ++i)
        if (pthread_create(&clients[i], NULL, storm_client, &seeds[i]) != 0) fz_fail("no thread");
    for (;;) {
        pthread_mutex_lock(&storm.mu);
        const double at = storm.resume_at;
        pthread_mutex_unlock(&storm.mu);
        if (at != 0.0 && fz_now_ms() >= at + storm.after_ms) break;
        fz_sleep_ms(2);
    }
    atomic_store(&storm.stopping, 1);   /* before the server's flag: a client that sees an end after it sees this */
    live.stop = 1;
    const double t0 = fz_now_ms();
    while (!live_ended()) {
        if (fz_now_ms() - t0 > FZ_LIVE_MS) fz_fail("T1: the server does not stop");
        fz_sleep_ms(2);
    }
    pthread_join(live_thread, NULL);
    if (live.rc != 1) fz_fail("T1: rl_server_run returned %d: %s", live.rc, live_error);
    for (unsigned i = 0; i < FZ_STORM_CLIENTS; ++i) pthread_join(clients[i], NULL);
    int open = 0;
    for (int ms = 0; ms < 200 && (open = open_files()) > files + 4; ms += 5) fz_sleep_ms(5);
    if (open > files + 4) fz_fail("T4: %d open files, %d before the first round", open, files);
    alarm(FZ_CASE_SECONDS);
}

static void stage_storm(unsigned long iterations) {
    const unsigned long rounds = iterations / 500u > 3u ? iterations / 500u : 3u;
    fz_reseed();
    live_quiet(1);
    const int files = open_files();
    for (unsigned long r = 0; r < rounds; ++r) storm_round(r, files);
    live_quiet(0);
    printf("server fuzz storm: %lu rounds, %lu requests, %lu resets, %lu unloads, %lu failed loads, %lu full-queue answers\n", rounds,
           storm.requests, storm.resets, storm.unloads, storm.failed_loads, storm.full_queue);
    fflush(stdout);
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
    const int unread = ferror(f);   /* a directory opens and cannot be read */
    fclose(f);
    if (unread) { fprintf(stderr, "server fuzz: cannot read %s\n", path); fz_free(&b); return 2; }
    const uint8_t *p = b.data ? b.data : (const uint8_t *)"";
    unsigned long cases = 0, accepted = 0;
    if (strcmp(stage, "live") == 0) {   /* the file names no round: all of them, with a hundred chunkings of the output each */
        fz_tally t = {0, 0, 0, 0};
        for (size_t r = 0; r < FZ_ROUNDS; ++r) {
            live_files = open_files();
            server_start(&fz_rounds[r]);
            for (unsigned long i = 0; i < (fz_rounds[r].stall ? 1u : 100u); ++i) printf("round %s: status %d\n", fz_rounds[r].name, live_case(i, p, b.len, &t));
            server_stop();
        }
        live_free();
        fz_free(&b);
        printf("server fuzz live: %lu cases, %lu reached the backend, %lu refused\n", t.cases, t.reached, t.refused);
        return 0;
    }
    case_begin(stage, 0, p, b.len);
    if (strcmp(stage, "key") == 0) { accepted += (unsigned long)key_case(p, b.len); cases++; }
    else {   /* the file does not say which parser it was for, nor whether it was a text for the scanners */
        for (int a = 0; a < 2; ++a) {
            (void)parse_case(a, p, b.len, 1u);
            accepted += (unsigned long)parse_case(a, p, b.len, 256u); cases++;
        }
        scan_case(p, b.len);
    }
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
    fz_err = stderr;
    for (int i = 1; i < argc; i += 2) {
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (strcmp(argv[i], "--help") == 0) { fputs(FZ_USAGE, stdout); return 0; }
        if (strcmp(argv[i], "--iterations") == 0 && number_arg(v, 10, &iterations)) continue;
        if (strcmp(argv[i], "--seed") == 0 && number_arg(v, 0, &fz_seed)) continue;
        if (strcmp(argv[i], "--stage") == 0 && v && (strcmp(v, "key") == 0 || strcmp(v, "parse") == 0 || strcmp(v, "limits") == 0 || strcmp(v, "live") == 0 || strcmp(v, "storm") == 0)) { stage = v; continue; }
        if (strcmp(argv[i], "--replay") == 0 && v) { replay_path = v; continue; }
        fputs(FZ_USAGE, stderr);
        return 2;
    }
    if (replay_path && !stage) { fputs(FZ_USAGE, stderr); return 2; }
    if (replay_path && strcmp(stage, "storm") == 0) { fputs("storm cannot be replayed: thread timing is not part of a case\n", stderr); return 2; }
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
        if (!stage || strcmp(stage, "parse") == 0) stage_parse((unsigned long)iterations);
        if (!stage || strcmp(stage, "limits") == 0) stage_limits();
        if (!stage || strcmp(stage, "live") == 0) stage_live((unsigned long)iterations);
        if (!stage || strcmp(stage, "storm") == 0) stage_storm((unsigned long)iterations);
    }
    alarm(0);
    if (!rc) printf("server fuzz: OK (seed 0x%" PRIx64 ", %" PRIu64 " iterations)\n", fz_seed, iterations);
    return rc;
}
