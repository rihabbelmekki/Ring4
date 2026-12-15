import time

MIB = 1024 * 1024
TARGET_MIB = 384
STEP_MIB = 16

chunks = []

print("Starting memory workload...", flush=True)

for allocated in range(STEP_MIB, TARGET_MIB + 1, STEP_MIB):
    block = bytearray(STEP_MIB * MIB)

    # Touch each page to force physical memory allocation.
    for i in range(0, len(block), 4096):
        block[i] = 1

    chunks.append(block)

    print(f"Allocated: {allocated} MiB", flush=True)
    time.sleep(0.5)

print("Allocation complete. Holding memory...", flush=True)
time.sleep(90)
