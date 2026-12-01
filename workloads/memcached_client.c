/*
 * memcached_client.c - a small memcached client written on raw TCP sockets.
 *
 * Run: ./memcached_client demo|fill|run [options]
 *   demo  store one key, read it back, read a missing key, and print each
 *         request and reply
 *   fill  store -n keys with -k byte keys and -v byte values
 *   run   request random keys for -d seconds, and print the rate and the
 *         response times; use the same -n, -k, -v and -m as fill
 *
 *   -s host    server address (default 127.0.0.1)
 *   -p port    server port (default 11211)
 *   -n keys    number of keys (default 100000)
 *   -k size    key size in bytes (default 30)
 *   -v size    value size in bytes (default 200)
 *   -m mode    value compressibility: high, medium or low (default high)
 *   -r seed    random seed: the values for fill, the key order for run
 *              (default 1)
 *   -d secs    duration of run in seconds (default 10)
 *   -t threads client threads for run, one connection each (default 1)
 *   -w percent share of the requests of run that are sets (default 0)
 *   -z skew    Zipfian skew of the keys requested by run, at least 0 and
 *              below 1; 0 means that all keys are equally likely (default 0)
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <math.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define REPLY_MAX 4096
#define BATCH 100	/* sets sent before their replies are read */
#define MAX_US 10000000	/* longest response time with its own bucket (10 s) */

enum fill_mode { HIGH, MEDIUM, LOW };

struct options {
	const char *host;
	int port;
	size_t keys;
	size_t key_size;
	size_t value_size;
	enum fill_mode mode;
	uint64_t seed;
	unsigned int duration;
	unsigned int threads;
	unsigned int set_percent;
	double skew;
};

/* Open a TCP connection to host:port; return the socket, or -1. */
static int connect_to(const char *host, int port)
{
	int fd = socket(AF_INET, SOCK_STREAM, 0);
	if (fd < 0) {
		perror("socket");
		return -1;
	}

	struct sockaddr_in addr = { .sin_family = AF_INET, .sin_port = htons(port) };
	if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
		fprintf(stderr, "bad address: %s\n", host);
		close(fd);
		return -1;
	}
	if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
		perror("connect");
		close(fd);
		return -1;
	}

	/* Small requests: do not let the kernel wait to combine them (Nagle). */
	int one = 1;
	setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	return fd;
}

/* Send all len bytes: send() may accept fewer than asked. */
static int send_all(int fd, const char *buf, size_t len)
{
	while (len > 0) {
		ssize_t n = send(fd, buf, len, 0);
		if (n < 0) {
			perror("send");
			return -1;
		}
		buf += n;
		len -= n;
	}
	return 0;
}

/*
 * Read one complete reply from the server into buf, ended with a NUL byte.
 * Return its length, or -1 on error.
 */
static ssize_t read_reply(int fd, char *buf, size_t size)
{
	size_t len = 0;

	while (len + 1 < size) {
		ssize_t n = recv(fd, buf + len, size - 1 - len, 0);
		if (n <= 0)
			return -1;
		len += n;
		buf[len] = '\0';

		/* Complete at the end of a line; a value reply also needs END. */
		int is_value = strncmp(buf, "VALUE", 5) == 0;
		int ends_line = len >= 2 && !strcmp(buf + len - 2, "\r\n");
		int ends_end = len >= 5 && !strcmp(buf + len - 5, "END\r\n");
		if (ends_line && (!is_value || ends_end))
			return len;
	}
	return -1;
}

/* Read n one-line replies; succeed only if every one is STORED. */
static int read_stored(int fd, size_t n)
{
	char buf[REPLY_MAX];
	size_t have = 0;

	while (n > 0) {
		ssize_t r = recv(fd, buf + have, sizeof(buf) - 1 - have, 0);
		if (r <= 0)
			return -1;
		have += r;
		buf[have] = '\0';

		char *line = buf;
		char *end;
		while ((end = strstr(line, "\r\n")) != NULL) {
			*end = '\0';
			if (strcmp(line, "STORED") != 0) {
				fprintf(stderr, "server replied: %s\n", line);
				return -1;
			}
			n--;
			line = end + 2;
		}

		/* Keep the unfinished part of a line for the next recv(). */
		have = strlen(line);
		memmove(buf, line, have + 1);
	}
	return 0;
}

/* Print a message with the invisible \r and \n characters made visible. */
static void show(const char *label, const char *s)
{
	printf("%s ", label);
	for (; *s; s++) {
		if (*s == '\r')
			printf("\\r");
		else if (*s == '\n')
			printf("\\n");
		else
			putchar(*s);
	}
	printf("\n");
}

/* Send one request and print it with its reply. */
static int request(int fd, const char *req)
{
	char reply[REPLY_MAX];

	show("->", req);
	if (send_all(fd, req, strlen(req)) < 0)
		return -1;
	if (read_reply(fd, reply, sizeof(reply)) < 0) {
		fprintf(stderr, "no complete reply\n");
		return -1;
	}
	show("<-", reply);
	return 0;
}

/* Small deterministic random generator: the same seed gives the same bytes. */
static uint64_t xorshift64(uint64_t *state)
{
	*state ^= *state << 13;
	*state ^= *state >> 7;
	*state ^= *state << 17;
	return *state;
}

/* Key number idx, exactly key_size bytes: "key:" and zero-padded digits. */
static void make_key(char *key, size_t idx, const struct options *o)
{
	snprintf(key, o->key_size + 1, "key:%0*zu", (int)(o->key_size - 4), idx);
}

/*
 * Value for key number idx: value_size bytes, the same bytes in every run.
 *   high    repeating 16-byte pattern
 *   medium  half random, half pattern (about 2:1)
 *   low     all random (does not compress)
 */
static void make_value(char *value, size_t idx, const struct options *o)
{
	uint64_t state = (idx + o->seed) * 0x9E3779B97F4A7C15ULL + 1;
	size_t random_bytes = o->mode == LOW ? o->value_size :
			      o->mode == MEDIUM ? o->value_size / 2 : 0;

	for (size_t i = 0; i < random_bytes; i++)
		value[i] = xorshift64(&state) & 0xff;
	for (size_t i = random_bytes; i < o->value_size; i++)
		value[i] = 'A' + (i % 16);
}

/* Write the set request for key number idx to out; return its length. */
static size_t make_set(char *out, size_t idx, const struct options *o)
{
	size_t len = sprintf(out, "set ");

	make_key(out + len, idx, o);
	len += o->key_size;
	len += sprintf(out + len, " 0 0 %zu\r\n", o->value_size);
	make_value(out + len, idx, o);
	len += o->value_size;
	memcpy(out + len, "\r\n", 2);
	return len + 2;
}

/* Store keys 0 .. keys-1 on the server, BATCH sets per send. */
static int fill(const struct options *o)
{
	if (o->key_size < 16 || o->key_size > 250 ||
	    o->value_size < 1 || o->value_size > 1000000) {
		fprintf(stderr, "key size must be 16..250, value size 1..1000000\n");
		return 1;
	}

	int fd = connect_to(o->host, o->port);
	if (fd < 0)
		return 1;

	size_t per_set = o->key_size + o->value_size + 40;
	char *out = malloc(BATCH * per_set);
	if (!out) {
		perror("malloc");
		return 1;
	}

	struct timespec t0, t1;
	clock_gettime(CLOCK_MONOTONIC, &t0);

	for (size_t i = 0; i < o->keys; i += BATCH) {
		size_t n = o->keys - i < BATCH ? o->keys - i : BATCH;
		size_t len = 0;

		for (size_t j = 0; j < n; j++)
			len += make_set(out + len, i + j, o);
		if (send_all(fd, out, len) < 0 || read_stored(fd, n) < 0) {
			fprintf(stderr, "failed after %zu keys\n", i);
			return 1;
		}
	}

	clock_gettime(CLOCK_MONOTONIC, &t1);
	double secs = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9;
	printf("stored %zu keys (%zu-byte keys, %zu-byte values) in %.2f s, %.0f keys/s\n",
	       o->keys, o->key_size, o->value_size, secs, o->keys / secs);

	free(out);
	close(fd);
	return 0;
}

static uint64_t now_ns(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000000000ULL + t.tv_nsec;
}

/*
 * Read the reply to one get. The value can contain any bytes, even "END\r\n",
 * so the end is found from the length in the header, not by searching.
 * Return 1 if the key was found, 0 if it was not, -1 on error.
 */
static int read_get(int fd, char *buf, size_t size, size_t value_size)
{
	size_t len = 0;
	size_t need = 0;	/* full reply length, 0 until the header is read */

	while (len + 1 < size) {
		ssize_t n = recv(fd, buf + len, size - 1 - len, 0);
		if (n <= 0) {
			fprintf(stderr, "connection lost\n");
			return -1;
		}
		len += n;
		buf[len] = '\0';

		if (need == 0) {
			char *eol = strstr(buf, "\r\n");
			size_t bytes;

			if (!eol)
				continue;
			if (!strcmp(buf, "END\r\n"))
				return 0;
			if (sscanf(buf, "VALUE %*s %*u %zu", &bytes) != 1) {
				*eol = '\0';
				fprintf(stderr, "server replied: %s\n", buf);
				return -1;
			}
			if (bytes != value_size) {
				fprintf(stderr, "value has %zu bytes, expected %zu: use the same -v as fill\n",
					bytes, value_size);
				return -1;
			}
			need = (eol + 2 - buf) + bytes + strlen("\r\nEND\r\n");
		}
		if (len >= need) {
			if (len == need && !memcmp(buf + need - 7, "\r\nEND\r\n", 7))
				return 1;
			break;
		}
	}
	fprintf(stderr, "unexpected reply to get\n");
	return -1;
}

/*
 * Zipfian ranks 0 .. n-1: rank r is requested with a probability proportional
 * to 1 / (r + 1)^skew. This is the method of Gray et al. (SIGMOD 1994), also
 * used by YCSB. Ranks 0 and 1 are exact, the others are a close approximation.
 */
struct zipf {
	double n, skew, zetan, alpha, eta;
};

static void zipf_init(struct zipf *z, size_t n, double skew)
{
	z->n = n;
	z->skew = skew;
	z->zetan = 0;
	for (size_t i = 1; i <= n; i++)
		z->zetan += pow(1.0 / i, skew);
	z->alpha = 1 / (1 - skew);
	z->eta = (1 - pow(2.0 / n, 1 - skew)) /
		 (1 - (1 + pow(0.5, skew)) / z->zetan);
}

static size_t zipf_rank(const struct zipf *z, uint64_t *state)
{
	double u = (xorshift64(state) >> 11) * 0x1p-53;	/* in [0, 1) */
	double uz = u * z->zetan;

	if (uz < 1)
		return 0;
	if (uz < 1 + pow(0.5, z->skew))
		return 1;

	size_t rank = z->n * pow(z->eta * u - z->eta + 1, z->alpha);
	return rank < z->n ? rank : z->n - 1;
}

/* Response times of one kind of request. */
struct latency {
	uint32_t *hist;	/* hist[us]: responses that took us microseconds, rounded up */
	uint64_t count;
	uint64_t max_us;
};

static int latency_init(struct latency *l)
{
	l->count = 0;
	l->max_us = 0;
	l->hist = calloc(MAX_US + 1, sizeof(*l->hist));
	return l->hist ? 0 : -1;
}

static void latency_add(struct latency *l, uint64_t ns)
{
	uint64_t us = (ns + 999) / 1000;

	l->hist[us < MAX_US ? us : MAX_US]++;
	l->count++;
	if (us > l->max_us)
		l->max_us = us;
}

static void latency_merge(struct latency *to, const struct latency *from)
{
	for (size_t us = 0; us <= from->max_us && us <= MAX_US; us++)
		to->hist[us] += from->hist[us];
	to->count += from->count;
	if (from->max_us > to->max_us)
		to->max_us = from->max_us;
}

/* Smallest time in us that at least pct percent of the responses fit in. */
static uint64_t percentile(const struct latency *l, unsigned int pct)
{
	uint64_t target = (l->count * pct + 99) / 100;
	uint64_t seen = 0;

	for (size_t us = 0; us < MAX_US; us++) {
		seen += l->hist[us];
		if (seen >= target)
			return us;
	}
	return l->max_us;
}

static void latency_print(const char *name, const struct latency *l)
{
	if (l->count == 0)
		return;
	printf("%s response time in us: p50 %lu, p95 %lu, p99 %lu, max %lu\n", name,
	       (unsigned long)percentile(l, 50), (unsigned long)percentile(l, 95),
	       (unsigned long)percentile(l, 99), (unsigned long)l->max_us);
}

struct worker {
	pthread_t thread;
	const struct options *o;
	const struct zipf *zipf;
	const uint32_t *order;	/* key number of each rank, NULL without skew */
	int fd;
	int failed;
	uint64_t state;		/* random generator */
	uint64_t deadline;
	uint64_t end;
	uint64_t misses;
	struct latency gets, sets;
};

/* Send requests one at a time until the deadline. */
static void *work(void *arg)
{
	struct worker *w = arg;
	const struct options *o = w->o;
	size_t size = o->key_size + o->value_size + 64;
	char *req = malloc(size);
	char *reply = malloc(size);

	w->failed = 1;
	if (!req || !reply) {
		perror("malloc");
		goto out;
	}

	while (w->end < w->deadline) {
		size_t idx = w->order ? w->order[zipf_rank(w->zipf, &w->state)] :
			     xorshift64(&w->state) % o->keys;
		int is_set = xorshift64(&w->state) % 100 < o->set_percent;
		size_t len;
		int found = 1;

		if (is_set) {
			len = make_set(req, idx, o);
		} else {
			len = sprintf(req, "get ");
			make_key(req + len, idx, o);
			len += o->key_size;
			len += sprintf(req + len, "\r\n");
		}

		uint64_t sent = now_ns();
		if (send_all(w->fd, req, len) < 0)
			goto out;
		if (is_set) {
			if (read_stored(w->fd, 1) < 0)
				goto out;
		} else {
			found = read_get(w->fd, reply, size, o->value_size);
			if (found < 0)
				goto out;
		}
		w->end = now_ns();

		if (found)
			latency_add(is_set ? &w->sets : &w->gets, w->end - sent);
		else
			w->misses++;
	}
	w->failed = 0;
out:
	free(req);
	free(reply);
	return NULL;
}

/*
 * Key number of each rank, shuffled. fill stores the keys in order, so without
 * this the most requested keys would all be next to each other in memory. The
 * order does not depend on the seed: the same keys are popular in every run.
 */
static uint32_t *shuffled_keys(size_t n)
{
	uint32_t *order = malloc(n * sizeof(*order));
	uint64_t state = 0x9E3779B97F4A7C15ULL;

	if (!order)
		return NULL;
	for (size_t i = 0; i < n; i++)
		order[i] = i;
	for (size_t i = n - 1; i > 0; i--) {
		size_t j = xorshift64(&state) % (i + 1);
		uint32_t tmp = order[i];

		order[i] = order[j];
		order[j] = tmp;
	}
	return order;
}

/* Request random keys for duration seconds and print the results. */
static int run(const struct options *o)
{
	if (o->key_size < 16 || o->key_size > 250 ||
	    o->value_size < 1 || o->value_size > 1000000 ||
	    o->keys < 1 || o->keys > UINT32_MAX || o->duration < 1 ||
	    o->threads < 1 || o->threads > 1000 || o->set_percent > 100 ||
	    !(o->skew >= 0 && o->skew < 1)) {
		fprintf(stderr, "bad option value, see the top of memcached_client.c\n");
		return 1;
	}

	struct zipf zipf;
	uint32_t *order = NULL;
	struct latency gets, sets;
	struct worker *workers = calloc(o->threads, sizeof(*workers));

	if (o->skew > 0) {
		zipf_init(&zipf, o->keys, o->skew);
		order = shuffled_keys(o->keys);
	}
	if (!workers || (o->skew > 0 && !order) ||
	    latency_init(&gets) < 0 || latency_init(&sets) < 0) {
		perror("malloc");
		return 1;
	}

	for (unsigned int i = 0; i < o->threads; i++) {
		struct worker *w = &workers[i];

		w->o = o;
		w->zipf = &zipf;
		w->order = order;
		w->state = (o->seed * 1000 + i) * 0x9E3779B97F4A7C15ULL + 1;
		if (latency_init(&w->gets) < 0 || latency_init(&w->sets) < 0) {
			perror("malloc");
			return 1;
		}
		w->fd = connect_to(o->host, o->port);
		if (w->fd < 0)
			return 1;
	}

	uint64_t start = now_ns();
	for (unsigned int i = 0; i < o->threads; i++) {
		workers[i].end = start;
		workers[i].deadline = start + o->duration * 1000000000ULL;
		if (pthread_create(&workers[i].thread, NULL, work, &workers[i])) {
			fprintf(stderr, "cannot create thread\n");
			return 1;
		}
	}

	uint64_t end = start, misses = 0;
	int failed = 0;
	for (unsigned int i = 0; i < o->threads; i++) {
		struct worker *w = &workers[i];

		pthread_join(w->thread, NULL);
		latency_merge(&gets, &w->gets);
		latency_merge(&sets, &w->sets);
		misses += w->misses;
		failed |= w->failed;
		if (w->end > end)
			end = w->end;
		close(w->fd);
		free(w->gets.hist);
		free(w->sets.hist);
	}
	if (failed) {
		fprintf(stderr, "a client thread failed, no results\n");
		return 1;
	}

	/* Misses are only counted: they are not part of the rate or the times. */
	double secs = (end - start) / 1e9;
	printf("%lu hits, %lu misses, %lu sets in %.2f s\n",
	       (unsigned long)gets.count, (unsigned long)misses,
	       (unsigned long)sets.count, secs);
	printf("%.0f requests/s (hits and sets)\n", (gets.count + sets.count) / secs);
	latency_print("get", &gets);
	latency_print("set", &sets);

	free(gets.hist);
	free(sets.hist);
	free(order);
	free(workers);
	return 0;
}

static int demo(const struct options *o)
{
	int fd = connect_to(o->host, o->port);
	if (fd < 0)
		return 1;

	request(fd, "set demo 0 0 5\r\nhello\r\n");
	request(fd, "get demo\r\n");
	request(fd, "get missing\r\n");

	close(fd);
	return 0;
}

static int parse_mode(const char *s, enum fill_mode *mode)
{
	if (!strcmp(s, "high"))
		*mode = HIGH;
	else if (!strcmp(s, "medium"))
		*mode = MEDIUM;
	else if (!strcmp(s, "low"))
		*mode = LOW;
	else
		return -1;
	return 0;
}

static int usage(const char *prog)
{
	fprintf(stderr,
		"usage: %s demo|fill|run [-s host] [-p port] [-n keys] [-k key_size]\n"
		"       [-v value_size] [-m high|medium|low] [-r seed] [-d seconds]\n"
		"       [-t threads] [-w set_percent] [-z skew]\n", prog);
	return 1;
}

int main(int argc, char **argv)
{
	struct options o = {
		.host = "127.0.0.1", .port = 11211, .keys = 100000,
		.key_size = 30, .value_size = 200, .mode = HIGH, .seed = 1,
		.duration = 10, .threads = 1, .set_percent = 0, .skew = 0,
	};
	int c;

	while ((c = getopt(argc, argv, "s:p:n:k:v:m:r:d:t:w:z:")) != -1) {
		switch (c) {
		case 's':
			o.host = optarg;
			break;
		case 'p':
			o.port = atoi(optarg);
			break;
		case 'n':
			o.keys = strtoul(optarg, NULL, 0);
			break;
		case 'k':
			o.key_size = strtoul(optarg, NULL, 0);
			break;
		case 'v':
			o.value_size = strtoul(optarg, NULL, 0);
			break;
		case 'm':
			if (parse_mode(optarg, &o.mode) < 0)
				return usage(argv[0]);
			break;
		case 'r':
			o.seed = strtoul(optarg, NULL, 0);
			break;
		case 'd':
			o.duration = strtoul(optarg, NULL, 0);
			break;
		case 't':
			o.threads = strtoul(optarg, NULL, 0);
			break;
		case 'w':
			o.set_percent = strtoul(optarg, NULL, 0);
			break;
		case 'z':
			o.skew = strtod(optarg, NULL);
			break;
		default:
			return usage(argv[0]);
		}
	}

	const char *cmd = optind < argc ? argv[optind] : "";
	if (!strcmp(cmd, "demo"))
		return demo(&o);
	if (!strcmp(cmd, "fill"))
		return fill(&o);
	if (!strcmp(cmd, "run"))
		return run(&o);
	return usage(argv[0]);
}
