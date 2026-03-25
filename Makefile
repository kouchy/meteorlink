PYLON_ROOT ?= /opt/pylon
CPPFLAGS += $(shell $(PYLON_ROOT)/bin/pylon-config --cflags)
LDLIBS   += $(shell $(PYLON_ROOT)/bin/pylon-config --libs)

basler_timed_acquisition: basler_timed_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_acquisition: basler_timed_config_acquisition.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

basler_timed_config_cube: basler_timed_config_cube.cpp
	$(CXX) $(CPPFLAGS) -o $@ $^ $(LDFLAGS) $(LDLIBS)

ALL: basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube


clean:
	rm -f basler_timed_acquisition basler_timed_config_acquisition basler_timed_config_cube