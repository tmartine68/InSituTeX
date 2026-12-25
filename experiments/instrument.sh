#!/bin/bash
set -eu
cd upstream/texpresso/src/frontend
sed '/txp_renderer_set_contents(ps->ctx, ui->doc_renderer, dl);/r ../../../../experiments/probe.inc' main.c > ../../build/probe.c
make -f Makefile -f - probe <<'MAKE'
probe:
	$(CC) -I../dvi/ -I../include -c ../../build/probe.c -o $(DIR)/probe.o
	$(LDCC) -o $(BUILD)/probe $(DIR)/driver.o $(DIR)/probe.o $(DIR)/logo.o $(DIR_OBJECTS) $(DIR)/libmydvi.a $(BUILD)/common/libcommon.a $(LIBS)
MAKE
