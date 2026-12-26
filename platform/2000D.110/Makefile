# Canon EOS 2000D / 1500D / Rebel T7 -- firmware 1.1.0
#
# EXPERIMENTAL, ASSUMPTION-BASED BUILD FOR FIRST HARDWARE TESTS.
# See docs/2000D-110/install-assumptions.md before using the output.
#
# Values marked VERIFIED come from the local 1.1.0 ROM / loader lab.
# All other platform data comes from the historical public 2000D.110 port
# (ccritix) and the 2000D.130 port template (romangarms); those are
# ASSUMPTIONS and have not been confirmed on 1.1.0 hardware.

MODEL = 2000D
FW_VERSION = 110

TOP_DIR = ../..

AUTOEXEC_BASE = 0x800000
FIR_BASE = 0x800120

ML_MODULES_SYM_NAME = t7_$(FW_VERSION).sym

MAIN_FIRMWARE_ADDR = 0xFE0C0000
PLATFORM_ARCH = armv5te

# VERIFIED: heap is [0x2D0000, 0xC80000); boot-d45-ch cache hack patches
# the BSS-end instruction to MOV R1, #0xC80000.
RESTARTSTART = 0xC80000
ML_BOOT_OBJ = boot-d45-ch.o

FIRMWARE_ID_2000D = 0x80000432
ML_SRC_EXTRA_OBJS += $(BUILD_DIR)/function_overrides.o

include ../Makefile

# Existing generic menu initializer omits newer optional fields; keep GCC 10 quiet.
CFLAGS += -Wno-missing-field-initializers

.DEFAULT_GOAL := $(BUILD_DIR)/cam_complete
