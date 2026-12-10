/*
 * pr_no_thp - run a program with transparent huge pages off.
 *
 * Usage: pr_no_thp PROGRAM [ARGS...], for example
 *   pr_no_thp ../gapbs/pr -f graphs/kron20.sg -n 10
 * PR_SET_THP_DISABLE is inherited across execve(), so PROGRAM and its children
 * get no huge pages even when THP is set to "always".
 */
#include <stdio.h>
#include <sys/prctl.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: %s PROGRAM [ARGS...]\n", argv[0]);
        return 2;
    }

    if (prctl(PR_SET_THP_DISABLE, 1UL, 0UL, 0UL, 0UL) == -1) {
        perror("disable transparent huge pages");
        return 1;
    }

    execvp(argv[1], argv + 1);
    perror(argv[1]);
    return 1;
}
