include Makefile
.build/receive: receive.c af02.h .build/present
	$(CC) -std=c11 -Wall -Wextra -Wno-unused-parameter $(CFLAGS) -I.build receive.c \
		.build/xdg-shell.c .build/presentation-time.c $(CLIENT) -o $@
.PHONY: receiver-test
receiver-test: .build/receive
	python3 test_receive.py
