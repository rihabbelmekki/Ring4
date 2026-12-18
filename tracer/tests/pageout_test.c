/*
 * pageout_test.c - makes the kernel compress, then decompress, a known number
 * of pages, to validate the tracer.
 *
 * Run: ./pageout_test [pages] [high|medium|low] [hold]
 *   pages  default 25600 (100 MiB)
 *   mode   data compressibility, default high
 *   hold   do not page out; wait for another process to reclaim the pages
 */
#define _GNU_SOURCE            /* for MADV_PAGEOUT in <sys/mman.h> */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

enum fill_mode { HIGH, MEDIUM, LOW };

static size_t page_size;
static enum fill_mode fill_mode;

/* Deterministic generator: the same seed always gives the same bytes. */
static uint64_t xorshift64(uint64_t *state)
{
	*state ^= *state << 13;
	*state ^= *state >> 7;
	*state ^= *state << 17;
	return *state;
}

/*
 * Never fill a page with zeros: the kernel does not send zero pages to zswap.
 *   high    repeating 16-byte pattern
 *   medium  half random, half pattern (about 2:1)
 *   low     all random (does not compress)
 */
static void fill_page(unsigned char *page, size_t page_index)
{
	uint64_t state = page_index * 0x9E3779B97F4A7C15ULL + 1;
	size_t random_bytes = fill_mode == LOW ? page_size :
			      fill_mode == MEDIUM ? page_size / 2 : 0;

	for (size_t i = 0; i < random_bytes; i++)
		page[i] = xorshift64(&state) & 0xff;
	for (size_t i = random_bytes; i < page_size; i++)
		page[i] = 'A' + (i % 16);
}

int main(int argc, char **argv)
{
	size_t n = argc > 1 ? strtoul(argv[1], NULL, 0) : 25600;
	const char *name = argc > 2 ? argv[2] : "high";
	int hold = argc > 3 && !strcmp(argv[3], "hold");

	if (!strcmp(name, "high"))
		fill_mode = HIGH;
	else if (!strcmp(name, "medium"))
		fill_mode = MEDIUM;
	else if (!strcmp(name, "low"))
		fill_mode = LOW;
	else {
		fprintf(stderr, "usage: %s [pages] [high|medium|low] [hold]\n", argv[0]);
		return 1;
	}

	page_size = sysconf(_SC_PAGESIZE);
	size_t len = n * page_size;

	unsigned char *buf = mmap(NULL, len, PROT_READ | PROT_WRITE,
				  MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (buf == MAP_FAILED) {
		perror("mmap");
		return 1;
	}

	/* zswap handles huge pages differently; keep 4 KiB pages. */
	madvise(buf, len, MADV_NOHUGEPAGE);

	for (size_t i = 0; i < n; i++)
		fill_page(buf + i * page_size, i);

	/* Swap the pages out now (zswap compresses them), unless another
	 * process is going to reclaim them. */
	if (hold) {
		printf("%zu pages (%s) resident. Reclaim them, then press Enter.\n", n, name);
	} else {
		if (madvise(buf, len, MADV_PAGEOUT))
			perror("madvise(MADV_PAGEOUT)");
		printf("%zu pages (%s) paged out. Press Enter to read them back.\n", n, name);
	}
	fflush(stdout);
	getchar();

	/* Reading one byte per page decompresses each page. */
	unsigned long sum = 0;
	for (size_t i = 0; i < n; i++)
		sum += buf[i * page_size];
	printf("done, sum=%lu\n", sum);
	return 0;
}
