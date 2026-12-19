PYLON_ROOT ?= /opt/pylon
CPPFLAGS += $(shell $(PYLON_ROOT)/bin/pylon-config --cflags)
LDLIBS   += $(shell $(PYLON_ROOT)/bin/pylon-config --libs) -Wl,-rpath,$(shell $(PYLON_ROOT)/bin/pylon-config --libdir)

basler_timed_acquisition: basler_timed_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_acquisition: basler_timed_config_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_cube: basler_timed_config_cube.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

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

basler_meteor_night: basler_meteor_night.cpp segz.hpp
	$(CXX) -std=c++17 -O2 -Wall $(CPPFLAGS) $(SEGZ_FLAGS) -o $@ $< $(LDFLAGS) $(LDLIBS) $(SEGZ_LIBS) -pthread

# test tool: a raw segment through the writer of the acquisition program (no camera, no Pylon)
bin2binz: bin2binz.cpp segz.hpp
	$(CXX) -std=c++17 -O2 -Wall $(SEGZ_FLAGS) -o $@ $< $(SEGZ_LIBS)

ALL: basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube basler_meteor_night


clean:
	rm -f basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube basler_meteor_night bin2binz