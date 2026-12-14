.PHONY: all
all:
	/usr/bin/python3 check-layouts.py "$(target_kernel)"
	$(MAKE) -f Makefile KERNELRELEASE="$(target_kernel)" KERNEL_SRC="/lib/modules/$(target_kernel)/build"
