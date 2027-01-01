SCANNER ?= wayland-scanner
PROTOCOLS ?= $(shell pkg-config --variable=pkgdatadir wayland-protocols)
CLIENT ?= $(shell pkg-config --cflags --libs wayland-client)
.build/present: present.c Makefile
	mkdir -p .build
	for name in xdg-shell presentation-time; do \
		xml="$(PROTOCOLS)/stable/$$name/$$name.xml"; \
		$(SCANNER) client-header $$xml .build/$$name.h && \
		$(SCANNER) private-code $$xml .build/$$name.c || exit 1; \
	done
	$(CC) -std=c11 -Wall -Wextra -Wno-unused-parameter $(CFLAGS) -I.build present.c \
		.build/xdg-shell.c .build/presentation-time.c $(CLIENT) -o $@

.PHONY: test
test: .build/present
	python3 test_wire.py
