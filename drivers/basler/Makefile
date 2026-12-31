# The Basler driver of MeteorLink: basler_acquire needs the pylon SDK (PYLON_ROOT, default /opt/pylon).
#   make                         basler_acquire
#   make bin2binz                the test tool of the compressed segments (no pylon)
ifeq ($(shell uname -s),Darwin)
# macOS: the pylon framework (PYLON_FRAMEWORK); built for its architecture (pylon 6: x86_64 only, run by Rosetta)
PYLON_FRAMEWORK ?= /Library/Frameworks/pylon.framework
PYLON_ARCH ?= $(firstword $(filter $(shell uname -m),$(shell lipo -archs $(PYLON_FRAMEWORK)/pylon 2>/dev/null)) \
                          $(shell lipo -archs $(PYLON_FRAMEWORK)/pylon 2>/dev/null))
PYLON_CXXFLAGS := -arch $(PYLON_ARCH) -Wno-deprecated-declarations
CPPFLAGS += -I$(PYLON_FRAMEWORK)/Headers -I$(PYLON_FRAMEWORK)/Headers/GenICam
LDLIBS   += -F$(dir $(PYLON_FRAMEWORK:/=)) -framework pylon -Wl,-rpath,$(dir $(PYLON_FRAMEWORK:/=))
else
PYLON_ROOT ?= /opt/pylon
CPPFLAGS += $(shell $(PYLON_ROOT)/bin/pylon-config --cflags)
LDLIBS   += $(shell $(PYLON_ROOT)/bin/pylon-config --libs) -Wl,-rpath,$(shell $(PYLON_ROOT)/bin/pylon-config --libdir)
endif

# Compressed raw segments (--compress, segz.hpp): each codec is built in when its library is on the machine.
# zstd needs libzstd-dev; lz4 only needs the run-time library liblz4.so.1 (its functions are declared in segz.hpp).
SEGZ_FLAGS :=
SEGZ_LIBS  := -lz
ifneq ($(wildcard /usr/include/zstd.h),)
SEGZ_FLAGS += -DHAVE_ZSTD
SEGZ_LIBS  += -lzstd
endif
ifneq ($(wildcard /usr/lib/*/liblz4.so.1 /usr/lib/liblz4.so.1 /usr/lib64/liblz4.so.1),)
SEGZ_FLAGS += -DHAVE_LZ4
SEGZ_LIBS  += -l:liblz4.so.1
endif

basler_acquire: basler_acquire.cpp segz.hpp
	$(CXX) -std=c++17 -O2 -Wall $(PYLON_CXXFLAGS) $(CPPFLAGS) $(SEGZ_FLAGS) -o $@ $< $(LDFLAGS) $(LDLIBS) $(SEGZ_LIBS) -pthread

# test tool: a raw segment through the writer of the acquisition program (no camera, no pylon)
bin2binz: bin2binz.cpp segz.hpp
	$(CXX) -std=c++17 -O2 -Wall $(SEGZ_FLAGS) -o $@ $< $(SEGZ_LIBS)

clean:
	rm -f basler_acquire basler_meteor_night bin2binz   # (basler_meteor_night: its name before December 2026)

.PHONY: clean
