#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <omp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MIB (UINT64_C(1024) * 1024)

enum kernel { COPY, SCALE, ADD, TRIAD, KERNEL_COUNT };

static const char *const kernel_names[] = {"copy", "scale", "add", "triad"};
static const unsigned arrays_per_kernel[] = {2, 2, 3, 3};

/* This scale factor lets Triad restore the starting values. */
static const double scalar = 0x1.a827999fcef32p-2;

struct iteration_times {
    double seconds[KERNEL_COUNT];
};

static double now(void) {
    struct timespec ts;

    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void run_iteration(size_t n, double *restrict a, double *restrict b,
                          double *restrict c, struct iteration_times *timing) {
    double start = timing ? now() : 0.0;

    #pragma omp parallel for schedule(static)
    for (size_t j = 0; j < n; ++j)
        c[j] = a[j];
    if (timing) {
        double end = now();
        timing->seconds[COPY] = end - start;
        start = end;
    }

    #pragma omp parallel for schedule(static)
    for (size_t j = 0; j < n; ++j)
        b[j] = scalar * c[j];
    if (timing) {
        double end = now();
        timing->seconds[SCALE] = end - start;
        start = end;
    }

    #pragma omp parallel for schedule(static)
    for (size_t j = 0; j < n; ++j)
        c[j] = a[j] + b[j];
    if (timing) {
        double end = now();
        timing->seconds[ADD] = end - start;
        start = end;
    }

    #pragma omp parallel for schedule(static)
    for (size_t j = 0; j < n; ++j)
        a[j] = b[j] + scalar * c[j];
    if (timing)
        timing->seconds[TRIAD] = now() - start;
}

static int parse_uint(const char *arg, uint64_t *value) {
    char *end;

    if (*arg == '\0' || arg[strspn(arg, "0123456789")] != '\0')
        return 0;
    errno = 0;
    uintmax_t number = strtoumax(arg, &end, 10);
    if (errno || *end || number > UINT64_MAX)
        return 0;
    *value = (uint64_t)number;
    return 1;
}

static void usage(FILE *out, const char *program) {
    fprintf(out, "Usage: %s [--mib N] [--threads N] [--iterations N] "
                 "[--warmup N] [--wait]\n", program);
}

static double throughput(uint64_t bytes, double seconds) {
    return (double)bytes / MIB / seconds;
}

int main(int argc, char **argv) {
    uint64_t mib = 64, threads = 1, iterations = 10, warmup = 2;
    int wait_for_enter = 0;

    for (int i = 1; i < argc; ++i) {
        uint64_t *value;

        if (strcmp(argv[i], "--help") == 0) {
            usage(stdout, argv[0]);
            return EXIT_SUCCESS;
        }
        if (strcmp(argv[i], "--wait") == 0) {
            wait_for_enter = 1;
            continue;
        }
        if (strcmp(argv[i], "--mib") == 0)
            value = &mib;
        else if (strcmp(argv[i], "--threads") == 0)
            value = &threads;
        else if (strcmp(argv[i], "--iterations") == 0)
            value = &iterations;
        else if (strcmp(argv[i], "--warmup") == 0)
            value = &warmup;
        else {
            usage(stderr, argv[0]);
            return EXIT_FAILURE;
        }

        const char *option = argv[i];
        if (++i == argc || !parse_uint(argv[i], value)) {
            fprintf(stderr, "%s needs a non-negative integer\n", option);
            return EXIT_FAILURE;
        }
    }

    if (!mib || mib > SIZE_MAX / MIB || mib > UINT64_MAX / MIB ||
        !threads || threads > INT_MAX ||
        !iterations || iterations > SIZE_MAX / sizeof(struct iteration_times)) {
        fprintf(stderr, "Invalid size, thread count, or iteration count\n");
        return EXIT_FAILURE;
    }

    size_t n = (size_t)(mib * MIB / (3 * sizeof(double)));
    size_t array_bytes = n * sizeof(double);
    if (array_bytes > UINT64_MAX / 10 / iterations) {
        fprintf(stderr, "Total bytes processed would be too large to report\n");
        return EXIT_FAILURE;
    }
    uint64_t logical_bytes = UINT64_C(10) * array_bytes * iterations;

    double *a = malloc(array_bytes);
    double *b = malloc(array_bytes);
    double *c = malloc(array_bytes);
    struct iteration_times *times = calloc((size_t)iterations, sizeof(*times));
    int status = EXIT_FAILURE;

    if (!a || !b || !c || !times) {
        fprintf(stderr, "Could not allocate memory for the arrays or timings\n");
        goto cleanup;
    }

    int actual_threads = 0;
    omp_set_dynamic(0);
    omp_set_num_threads((int)threads);
    #pragma omp parallel
    {
        #pragma omp master
        actual_threads = omp_get_num_threads();

        #pragma omp for schedule(static)
        for (size_t j = 0; j < n; ++j) {
            static const double pattern[] = {3.0, 5.0, 6.0, 7.0};
            a[j] = pattern[j % 4];
            b[j] = scalar * a[j];
            c[j] = a[j] + b[j];
        }
    }

    for (uint64_t i = 0; i < warmup; ++i)
        run_iteration(n, a, b, c, NULL);

    if (wait_for_enter) {
        int ch;

        fputs("READY\n", stderr);
        fflush(stderr);
        while ((ch = getchar()) != '\n') {
            if (ch == EOF) {
                fprintf(stderr, "Input closed before STREAM received a newline\n");
                goto cleanup;
            }
        }
    }

    double start = now();
    for (uint64_t i = 0; i < iterations; ++i)
        run_iteration(n, a, b, c, &times[i]);
    double elapsed = now() - start;

    double kernel_seconds[KERNEL_COUNT] = {0};
    for (uint64_t i = 0; i < iterations; ++i) {
        for (int k = 0; k < KERNEL_COUNT; ++k)
            kernel_seconds[k] += times[i].seconds[k];
    }
    for (int k = 0; k < KERNEL_COUNT; ++k) {
        if (kernel_seconds[k] <= 0.0 || elapsed <= 0.0) {
            fprintf(stderr, "The run was too short to time\n");
            goto cleanup;
        }
    }

    printf("{\"threads\":%d,\"working_set_bytes\":%zu,"
           "\"warmup_iterations\":%" PRIu64 ",\"iterations\":%" PRIu64 ","
           "\"elapsed_seconds\":%.9f,\"logical_bytes\":%" PRIu64 ","
           "\"throughput_mib_s\":%.9f,\"kernels\":{",
           actual_threads, 3 * array_bytes, warmup, iterations, elapsed,
           logical_bytes, throughput(logical_bytes, elapsed));
    for (int k = 0; k < KERNEL_COUNT; ++k) {
        uint64_t bytes = (uint64_t)arrays_per_kernel[k] * array_bytes * iterations;
        printf("%s\"%s\":{\"throughput_mib_s\":%.9f,\"iteration_seconds\":[",
               k ? "," : "", kernel_names[k], throughput(bytes, kernel_seconds[k]));
        for (uint64_t i = 0; i < iterations; ++i)
            printf("%s%.9f", i ? "," : "", times[i].seconds[k]);
        printf("]}");
    }
    puts("}}");
    status = EXIT_SUCCESS;

cleanup:
    free(times);
    free(c);
    free(b);
    free(a);
    return status;
}
