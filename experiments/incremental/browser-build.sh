#!/bin/bash
# Link a separate frontend beside the working headless target and engine.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
cd .local/tagged-txp/src/frontend
patch -o ../../build/browser.c main.c < "$root/experiments/incremental/browser.patch"
make -f Makefile -f - browser <<'MAKE'
browser:
	$(CC) -I../dvi/ -I../include -c ../../build/browser.c -o $(DIR)/browser.o
	$(LDCC) -o $(BUILD)/browser $(DIR)/driver.o $(DIR)/browser.o $(DIR)/logo.o $(DIR_OBJECTS) $(DIR)/libmydvi.a $(BUILD)/common/libcommon.a $(LIBS)
MAKE
