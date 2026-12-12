CC         ?= gcc
CFLAGS     ?= -O2 -Wall -Wextra
KERNEL_SRC ?= $(HOME)/linux

# The lab gives one option file per architecture (x86_64, or ARM64 for Apple
# Silicon VMs). Override with `make config MACHINE=aarch64` if needed.
MACHINE ?= $(shell uname -m)
ifneq (,$(filter aarch64 arm64,$(MACHINE)))
DEFCONFIG   := defconfig
BASE_CONFIG := env/base-arm64.config
else
DEFCONFIG   := x86_64_defconfig
BASE_CONFIG := env/base.config
endif

TEST   := tracer/tests/pageout_test
CLIENT := workloads/memcached/memcached_client
STREAM := workloads/stream/stream
NO_THP := workloads/pagerank/pr_no_thp
GAPBS  := workloads/pagerank/gapbs
PR     := $(GAPBS)/pr
CONVERTER := $(GAPBS)/converter

.PHONY: all stream pagerank trace memcached config kernel clean

all: $(TEST) $(CLIENT)

$(CLIENT): LDLIBS += -pthread -lm

$(TEST) $(CLIENT) $(NO_THP): %: %.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)

stream: $(STREAM)

$(STREAM): $(STREAM).c
	$(CC) $(CFLAGS) $(STREAM_CPPFLAGS) -fopenmp -o $@ $< -lm

# PageRank (pr) and the graph converter from gapbs, whose source is in
# workloads/pagerank/gapbs, and the wrapper that runs pr with transparent huge
# pages off (sweep.py always uses it, unless --thp). gapbs's own flags.
pagerank: $(NO_THP) $(PR) $(CONVERTER)

$(PR) $(CONVERTER): %: %.cc $(wildcard $(GAPBS)/*.h)
	$(CXX) -std=c++11 -O3 -Wall -fopenmp $< -o $@

# Runs pageout_test under the tracer and prints the kernel's counters next to
# the tracer's output. Needs root. `make run MODE=self` (or external, writeback) runs one.
run: $(TEST)
	sudo bash tracer/tests/run_pageout.sh $(MODE)

# Runs memcached in its own cgroup with the client. The settings are at the top
# of the script, for example `make memcached LIMIT=20M`. No root, except for
# TRACE=1, which also runs the tracer.
memcached: $(CLIENT)
	bash workloads/memcached/run_memcached.sh

# Needs root. Ctrl-C stops the tracer and prints the result maps.
trace:
	sudo bpftrace tracer/bpftrace/zswaplat.bt

# Rebuild $(KERNEL_SRC)/.config from scratch: the architecture's defaults,
# then the lab's options (base.config, or base-arm64.config on ARM), then
# ring4.config (this project). Overwrites .config. olddefconfig drops options
# the architecture does not support, so the last line warns about missing ones.
config:
	$(MAKE) -C $(KERNEL_SRC) $(DEFCONFIG)
	cd $(KERNEL_SRC) && scripts/kconfig/merge_config.sh -m .config $(CURDIR)/$(BASE_CONFIG) $(CURDIR)/env/ring4.config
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
	rm -f $(TEST) $(CLIENT) $(STREAM) $(NO_THP) $(PR) $(CONVERTER)
