#include <pylon/PylonIncludes.h>
#include <iostream>
#include <string>
#include <fstream>
#include <sys/stat.h>
#include <chrono>
#include <iomanip>

using namespace Pylon;
using namespace std;

// Generates UT timestamp for filenames and CSV logs
string get_ut_timestamp() {
    auto now = chrono::system_clock::now();
    auto micros = chrono::duration_cast<chrono::microseconds>(now.time_since_epoch()) % 1000000;
    time_t timer = chrono::system_clock::to_time_t(now);
    tm bt = *gmtime(&timer);
    stringstream ss;
    ss << put_time(&bt, "%Y%m%d_%H%M%S") << "." << setfill('0') << setw(6) << micros.count();
    return ss.str();
}

int main(int argc, char* argv[]) {
    if (argc != 4) {
        cout << "Usage: " << argv[0] << " <duration_minutes> <output_dir> <config.pfs>" << endl;
        return 1;
    }

    double totalMinutes = atof(argv[1]);
    string baseDir = argv[2];
    string configFile = argv[3];
    
    // Internal segment size (1 minute)
    const int SEGMENT_SECONDS = 60; 

    PylonInitialize();

    try {
        CInstantCamera camera(CTlFactory::GetInstance().CreateFirstDevice());
        camera.Open();
        
        // Load the pylon configuration file
        CFeaturePersistence::Load(configFile.c_str(), &camera.GetNodeMap(), true);
        
        // Ensure output directory exists
        mkdir(baseDir.c_str(), 0777);

        // OneByOne strategy ensures we don't skip frames in the buffer if the CPU is busy
        camera.StartGrabbing(GrabStrategy_OneByOne);

        auto startTime = chrono::steady_clock::now();
        auto globalEndTime = startTime + chrono::seconds(static_cast<long long>(totalMinutes * 60));
        
        CGrabResultPtr ptrGrabResult;

        cout << "Recording for " << totalMinutes << " minutes (" << totalMinutes * 60 << "s)..." << endl;

        // Outer loop: Manages the creation of 1-minute files
        while (camera.IsGrabbing() && chrono::steady_clock::now() < globalEndTime) {
            
            string segTime = get_ut_timestamp();
            string binPath = baseDir + "/seg_" + segTime + ".bin";
            string logPath = baseDir + "/seg_" + segTime + ".csv";

            ofstream binFile(binPath, ios::binary);
            ofstream logFile(logPath);
            logFile << "Local_UT,Hardware_BlockID,Status" << endl;

            // Define the end time for THIS specific segment
            auto currentSegEnd = chrono::steady_clock::now() + chrono::seconds(SEGMENT_SECONDS);

            cout << "\r[Writing] " << binPath << " | Remaining: " 
                 << chrono::duration_cast<chrono::minutes>(globalEndTime - chrono::steady_clock::now()).count() 
                 << " min    " << flush;

            // Inner loop: Grabs frames for the 1-minute window
            while (camera.IsGrabbing() && 
                   chrono::steady_clock::now() < currentSegEnd && 
                   chrono::steady_clock::now() < globalEndTime) {
                
                // 5 second timeout for retrieval
                camera.RetrieveResult(5000, ptrGrabResult, TimeoutHandling_ThrowException);

                if (ptrGrabResult->GrabSucceeded()) {
                    // Write raw pixels to binary cube
                    binFile.write((char*)ptrGrabResult->GetBuffer(), ptrGrabResult->GetPayloadSize());

                    // Log the Hardware BlockID to detect drops later
                    logFile << get_ut_timestamp() << "," 
                            << ptrGrabResult->GetBlockID() << "," 
                            << "OK" << endl;
                } else {
                    // Log errors (e.g., USB bus reset or buffer underflow)
                    logFile << get_ut_timestamp() << ",0,ERR_" << ptrGrabResult->GetErrorCode() << endl;
                }
            }
            
            // Explicitly close files to ensure data is flushed to the SSD
            binFile.close();
            logFile.close();
        }

        camera.StopGrabbing();
        cout << "\n\nAcquisition Complete. All segments finalized." << endl;
    }
    catch (const GenericException &e) {
        cerr << "\nPylon Exception: " << e.GetDescription() << endl;
        return 1;
    }

    PylonTerminate();
    return 0;
}