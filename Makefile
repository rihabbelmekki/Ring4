CC         ?= gcc
CFLAGS     ?= -O2 -Wall -Wextra
KERNEL_SRC ?= $(HOME)/linux

TEST := tracer/tests/pageout_test

.PHONY: all trace config kernel clean

all: $(TEST)

$(TEST): $(TEST).c
	$(CC) $(CFLAGS) -o $@ $<

# Runs pageout_test under the tracer and prints the kernel's counters next to
# the tracer's output. Needs root. `make run MODE=self` runs one scenario.
run: $(TEST)
	sudo bash tracer/tests/run_pageout.sh $(MODE)

# Needs root. Ctrl-C stops the tracer and prints the result maps.
trace:
	sudo bpftrace tracer/bpftrace/zswaplat.bt

# Rebuild $(KERNEL_SRC)/.config from scratch: the x86_64 defaults, then
# base.config (course VM), then ring4.config (this project). Overwrites .config.
config:
	$(MAKE) -C $(KERNEL_SRC) x86_64_defconfig
	cd $(KERNEL_SRC) && scripts/kconfig/merge_config.sh -m .config $(CURDIR)/env/base.config $(CURDIR)/env/ring4.config
	$(MAKE) -C $(KERNEL_SRC) olddefconfig

# `make kernel` creates .config only if it is missing; `make config` redoes it.
$(KERNEL_SRC)/.config:
	$(MAKE) config

# mm/zswap.c is built with one extra GCC flag. Without it GCC inlines
# zswap_compress(), zswap_store_page() and zswap_writeback_entry(), and the
# tracer cannot attach to them. Choose the source tree with the KERNEL_SRC
# environment variable or `make kernel KERNEL_SRC=/path`.
kernel: $(KERNEL_SRC)/.config
	$(MAKE) -C $(KERNEL_SRC) CFLAGS_zswap.o=-fno-inline-functions-called-once -j$(shell nproc)

clean:
	rm -f $(TEST)
