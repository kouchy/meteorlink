PYLON_ROOT ?= /opt/pylon
CPPFLAGS += $(shell $(PYLON_ROOT)/bin/pylon-config --cflags)
LDLIBS   += $(shell $(PYLON_ROOT)/bin/pylon-config --libs) -Wl,-rpath,$(shell $(PYLON_ROOT)/bin/pylon-config --libdir)

basler_timed_acquisition: basler_timed_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_acquisition: basler_timed_config_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_cube: basler_timed_config_cube.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_meteor_night: basler_meteor_night.cpp
	$(CXX) -std=c++17 -O2 -Wall $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS) -pthread

ALL: basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube basler_meteor_night


clean:
	rm -f basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube basler_meteor_night