CC         ?= gcc
CFLAGS     ?= -O2 -Wall -Wextra
KERNEL_SRC ?= $(HOME)/linux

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

pagerank: $(NO_THP) $(PR) $(CONVERTER)

$(PR) $(CONVERTER): %: %.cc $(wildcard $(GAPBS)/*.h)
	$(CXX) -std=c++11 -O3 -Wall -fopenmp $< -o $@


run: $(TEST)
	sudo bash tracer/tests/run_pageout.sh $(MODE)


memcached: $(CLIENT)
	bash workloads/memcached/run_memcached.sh


trace:
	sudo bpftrace tracer/bpftrace/zswaplat.bt

config:
	$(MAKE) -C $(KERNEL_SRC) $(DEFCONFIG)
	cd $(KERNEL_SRC) && scripts/kconfig/merge_config.sh -m .config $(CURDIR)/$(BASE_CONFIG) $(CURDIR)/env/ring4.config
	$(MAKE) -C $(KERNEL_SRC) olddefconfig


$(KERNEL_SRC)/.config:
	$(MAKE) config

kernel: $(KERNEL_SRC)/.config
	$(MAKE) -C $(KERNEL_SRC) CFLAGS_zswap.o=-fno-inline-functions-called-once -j$(shell nproc)

clean:
	rm -f $(TEST) $(CLIENT) $(STREAM) $(NO_THP) $(PR) $(CONVERTER)
