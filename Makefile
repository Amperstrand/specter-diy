TARGET_DIR = bin
BOARD ?= STM32F469DISC
FLAVOR ?= SPECTER
USER_C_MODULES ?= ../../../usermods
MPY_DIR ?= f469-disco/micropython
EMBIT_INIT ?= f469-disco/libs/common/embit/src/embit/__init__.py
ifeq ($(shell uname),Linux)
    MPY_CFLAGS ?= -Wno-dangling-pointer -Wno-enum-int-mismatch
    # NLR_SETJMP for the unix port ONLY. The asm NLR (nlrx64.c) restores
    # callee-saved registers to push-time values on catch, but gcc>=14
    # may cache exception-path state (nlr.ret_val) across nlr_push in
    # those registers -> stale NULL/garbage at exception_handler ->
    # SIGSEGV on any exception delivered from a C callee (e.g. the
    # frozen-import-smoke; proven gcc-14.2 vs gcc-13, bench 2026-11-20).
    # setjmp-based NLR makes the catch compiler-visible and conservative.
    # It must not reach the STM32 targets or mpy-cross: nlrsetjmp.c calls
    # setjmp/longjmp, and the stm32 port links with -nostdlib and libgcc
    # only, so the firmware does not link (undefined reference to `setjmp'
    # and `longjmp'); the device images are proven with the asm NLR.
    MPY_CFLAGS_UNIX ?= $(MPY_CFLAGS) -DMICROPY_NLR_SETJMP=1
else
    MPY_CFLAGS ?=
    MPY_CFLAGS_UNIX ?= $(MPY_CFLAGS)
endif
FROZEN_MANIFEST_DISCO ?= ../../../../manifests/disco.py
FROZEN_MANIFEST_DEBUG ?= ../../../../manifests/debug.py
FROZEN_MANIFEST_UNIX ?= ../../../../manifests/unix.py
FROZEN_MANIFEST_HIL ?= ../../../../manifests/hil.py
DEBUG ?= 0
USE_DBOOT ?= 0
GIT_INFO ?= src/git_info.py

$(TARGET_DIR):
	mkdir -p $(TARGET_DIR)

# check submodules
$(MPY_DIR)/mpy-cross/Makefile:
	git submodule update --init --recursive

$(EMBIT_INIT): | $(MPY_DIR)/mpy-cross/Makefile
	git submodule update --init --recursive

# cross-compiler
mpy-cross: $(TARGET_DIR) $(MPY_DIR)/mpy-cross/Makefile $(EMBIT_INIT)
	@echo Building cross-compiler
	make -C $(MPY_DIR)/mpy-cross \
        DEBUG=$(DEBUG) \
        CFLAGS_EXTRA="$(MPY_CFLAGS)" && \
	cp $(MPY_DIR)/mpy-cross/mpy-cross $(TARGET_DIR)

# embed git metadata for firmware builds
.PHONY: git-info
git-info:
	./tools/embed_git_info.py $(GIT_INFO)

# disco board with bitcoin library
disco: $(TARGET_DIR) mpy-cross $(MPY_DIR)/ports/stm32 git-info
	@echo Building firmware
	make -C $(MPY_DIR)/ports/stm32 \
        BOARD=$(BOARD) \
        FLAVOR=$(FLAVOR) \
        USE_DBOOT=$(USE_DBOOT) \
        USER_C_MODULES=$(USER_C_MODULES) \
        FROZEN_MANIFEST=$(FROZEN_MANIFEST_DISCO) \
        DEBUG=$(DEBUG) \
        CFLAGS_EXTRA="$(MPY_CFLAGS)" && \
	arm-none-eabi-objcopy -O binary \
        $(MPY_DIR)/ports/stm32/build-STM32F469DISC/firmware.elf \
        $(TARGET_DIR)/specter-diy.bin && \
        cp $(MPY_DIR)/ports/stm32/build-STM32F469DISC/firmware.hex \
                $(TARGET_DIR)/specter-diy.hex

# disco board with the HIL console (hil/ is frozen only by manifests/hil.py).
# Its own build directory: a later `make disco` must never pick up HIL frozen content.
hil: $(TARGET_DIR) mpy-cross $(MPY_DIR)/ports/stm32 git-info
	@echo Building HIL firmware
	make -C $(MPY_DIR)/ports/stm32 \
        BOARD=$(BOARD) \
        FLAVOR=$(FLAVOR) \
        USE_DBOOT=$(USE_DBOOT) \
        USER_C_MODULES=$(USER_C_MODULES) \
        FROZEN_MANIFEST=$(FROZEN_MANIFEST_HIL) \
        BUILD=build-$(BOARD)-hil \
        DEBUG=$(DEBUG) \
        CFLAGS_EXTRA="$(MPY_CFLAGS)" && \
	arm-none-eabi-objcopy -O binary \
        $(MPY_DIR)/ports/stm32/build-$(BOARD)-hil/firmware.elf \
        $(TARGET_DIR)/specter-diy-hil.bin && \
        cp $(MPY_DIR)/ports/stm32/build-$(BOARD)-hil/firmware.hex \
                $(TARGET_DIR)/specter-diy-hil.hex

# disco board with bitcoin library
debug: $(TARGET_DIR) mpy-cross $(MPY_DIR)/ports/stm32 git-info
	@echo Building firmware
	make -C $(MPY_DIR)/ports/stm32 \
        BOARD=$(BOARD) \
        FLAVOR=$(FLAVOR) \
        USE_DBOOT=$(USE_DBOOT) \
        USER_C_MODULES=$(USER_C_MODULES) \
        FROZEN_MANIFEST=$(FROZEN_MANIFEST_DEBUG) \
        BUILD=build-$(BOARD)-debug \
        DEBUG=$(DEBUG) \
        CFLAGS_EXTRA="$(MPY_CFLAGS)" && \
	arm-none-eabi-objcopy -O binary \
        $(MPY_DIR)/ports/stm32/build-$(BOARD)-debug/firmware.elf \
        $(TARGET_DIR)/debug.bin && \
	cp $(MPY_DIR)/ports/stm32/build-$(BOARD)-debug/firmware.hex \
        $(TARGET_DIR)/debug.hex


# unixport (simulator)
unix: $(TARGET_DIR) mpy-cross $(MPY_DIR)/ports/unix git-info
	@echo Building binary with frozen files
	make -C $(MPY_DIR)/ports/unix \
        USER_C_MODULES=$(USER_C_MODULES) \
        FROZEN_MANIFEST=$(FROZEN_MANIFEST_UNIX) \
        CFLAGS_EXTRA="$(MPY_CFLAGS_UNIX)" && \
	cp $(MPY_DIR)/ports/unix/micropython $(TARGET_DIR)/micropython_unix

simulate: unix
	$(TARGET_DIR)/micropython_unix simulate.py

frozen-import-smoke: unix
	cd /tmp && $(abspath $(TARGET_DIR)/micropython_unix) -c 'import asyncio; import asyncio.core; import microur.encoder; import microur.decoder; import microur.util.bytewords; import embit.bip39; import embit.bip85; import embit.compact; import embit.ec; import embit.hashes; import embit.networks; import embit.psbt; import embit.psbtview; import embit.script; import embit.transaction; import embit.descriptor; import embit.descriptor.arguments; import embit.descriptor.checksum; import embit.liquid; import embit.liquid.addresses; import embit.liquid.descriptor; import embit.liquid.networks; import embit.liquid.pset; import embit.liquid.psetview; import embit.liquid.slip77; import embit.liquid.transaction; import main'

test: unix frozen-import-smoke
	cd test && ../$(TARGET_DIR)/micropython_unix run_tests.py
	cd test && ../$(TARGET_DIR)/micropython_unix run_import_smoke.py
	cd test && ../$(TARGET_DIR)/micropython_unix run_gp_tests.py

all: mpy-cross disco unix

clean:
	rm -rf $(TARGET_DIR)
	make -C $(MPY_DIR)/mpy-cross clean
	make -C $(MPY_DIR)/ports/unix \
		USER_C_MODULES=$(USER_C_MODULES) \
		FROZEN_MANIFEST=$(FROZEN_MANIFEST_UNIX) clean
	make -C $(MPY_DIR)/ports/stm32 \
		BOARD=$(BOARD) \
		USER_C_MODULES=$(USER_C_MODULES) \
		FROZEN_MANIFEST=$(FROZEN_MANIFEST_DISCO) clean
	make -C $(MPY_DIR)/ports/stm32 \
		BOARD=$(BOARD) \
		BUILD=build-$(BOARD)-hil \
		USER_C_MODULES=$(USER_C_MODULES) \
		FROZEN_MANIFEST=$(FROZEN_MANIFEST_HIL) clean
	make -C $(MPY_DIR)/ports/stm32 \
		BOARD=$(BOARD) \
		BUILD=build-$(BOARD)-debug \
		USER_C_MODULES=$(USER_C_MODULES) \
		FROZEN_MANIFEST=$(FROZEN_MANIFEST_DEBUG) clean

.PHONY: all clean git-info frozen-import-smoke hil
