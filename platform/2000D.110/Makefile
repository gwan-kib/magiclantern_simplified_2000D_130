# Canon EOS 2000D / 1500D / Rebel T7 — firmware 1.1.0
#
# Safe identity skeleton. No executable camera build is enabled.
#
# A normal build is refused unless all of these exact identity values pass
# tools/eos2000d/identity_gate.py:
#   model 0x432, firmware 1.1.0, exact 32 MiB ROM1 SHA-256.
# Any other model, firmware or ROM is refused. Even after the gate passes,
# the normal build stays blocked because no platform stubs or task layout
# are enabled here.

MODEL = 2000D
FW_VERSION = 110
TOP_DIR = ../..
PLATFORM_ARCH = armv5te
PYTHON ?= python3

EOS2000D_MODEL_ID = 0x432
EOS2000D_FIRMWARE = 1.1.0

# Supplied by the operator; never committed. The gate reads this file only.
PORT_IDENTITY_ROM ?=

# Firmware-specific build values stay unset until a separate, complete
# platform implementation is reviewed. The emulator loader experiment does
# not enable a camera build.
PORT_MAIN_FIRMWARE_ADDR ?=
PORT_RESTARTSTART ?=
PORT_ML_BOOT_OBJ ?=

.PHONY: all preflight identity-gate clean

ifeq ($(filter preflight identity-gate clean,$(MAKECMDGOALS)),)

ifneq ($(MODEL),2000D)
$(error 2000D.110: refused MODEL=$(MODEL); only MODEL=2000D is accepted)
endif
ifneq ($(FW_VERSION),110)
$(error 2000D.110: refused FW_VERSION=$(FW_VERSION); only firmware 1.1.0 (FW_VERSION=110) is accepted)
endif
ifdef PORT_MAIN_FIRMWARE_ADDR
$(error 2000D.110: camera build remains blocked; do not supply platform addresses)
endif
ifdef PORT_RESTARTSTART
$(error 2000D.110: camera build remains blocked; do not supply platform addresses)
endif
ifdef PORT_ML_BOOT_OBJ
$(error 2000D.110: camera build remains blocked; do not supply platform addresses)
endif
ifeq ($(strip $(PORT_IDENTITY_ROM)),)
$(error 2000D.110: exact identity gate not passed; ROM1 path is required in PORT_IDENTITY_ROM)
endif

all:
	@$(MAKE) --no-print-directory identity-gate PORT_IDENTITY_ROM="$(PORT_IDENTITY_ROM)"
	@echo "2000D.110: exact model/firmware/ROM identity gate passed"
	@echo "2000D.110: normal camera build remains blocked; no stubs or task layout are enabled"
	@exit 1

endif

identity-gate:
	@$(PYTHON) $(TOP_DIR)/tools/eos2000d/identity_gate.py \
		--model $(EOS2000D_MODEL_ID) --firmware $(EOS2000D_FIRMWARE) \
		--rom "$(PORT_IDENTITY_ROM)"

preflight:
	@echo "2000D.110 identity skeleton"
	@echo "  MODEL=$(MODEL)"
	@echo "  FW_VERSION=$(FW_VERSION)"
	@echo "  PLATFORM_ARCH=$(PLATFORM_ARCH)"
	@echo "  accepted identity: model 0x432, firmware 1.1.0, exact ROM1 SHA-256"
	@echo "  firmware-specific addresses: intentionally unset"
	@echo "  normal build: blocked unless the exact identity gate passes; still blocked after it passes"

clean:
	@rm -rf -- build
