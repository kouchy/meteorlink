#include <pylon/PylonIncludes.h>
#include <iostream>
#include <string>
#include <fstream>
#include <sys/stat.h>
#include <chrono>
#include <iomanip>

using namespace Pylon;
using namespace std;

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
        cout << "Usage: " << argv[0] << " <duration_min> <output_dir> <config.pfs>" << endl;
        return 1;
    }

    double totalMinutes = atof(argv[1]);
    string baseDir = argv[2];
    string configFile = argv[3];
    const int SEGMENT_SECONDS = 60; 

    // Statistics Variables
    long long totalFramesSaved = 0;
    long long totalDropCount = 0;

    PylonInitialize();

    try {
        CInstantCamera camera(CTlFactory::GetInstance().CreateFirstDevice());
        camera.Open();
        CFeaturePersistence::Load(configFile.c_str(), &camera.GetNodeMap(), true);
        mkdir(baseDir.c_str(), 0777);

        // Get the configured frame rate for the final report
        double configFps = 0.0;
        GenApi::CFloatPtr fpsNode(camera.GetNodeMap().GetNode("ResultingFrameRate"));
        if (GenApi::IsAvailable(fpsNode)) configFps = fpsNode->GetValue();

        camera.StartGrabbing(GrabStrategy_OneByOne);

        auto startTime = chrono::steady_clock::now();
        auto globalEndTime = startTime + chrono::seconds(static_cast<long long>(totalMinutes * 60));
        
        CGrabResultPtr ptrGrabResult;

        while (camera.IsGrabbing() && chrono::steady_clock::now() < globalEndTime) {
            string segTime = get_ut_timestamp();
            string binPath = baseDir + "/seg_" + segTime + ".bin";
            string logPath = baseDir + "/seg_" + segTime + ".csv";

            ofstream binFile(binPath, ios::binary);
            ofstream logFile(logPath);
            logFile << "Local_UT,Hardware_BlockID,Status" << endl;

            auto currentSegEnd = chrono::steady_clock::now() + chrono::seconds(SEGMENT_SECONDS);

            while (camera.IsGrabbing() && chrono::steady_clock::now() < currentSegEnd && chrono::steady_clock::now() < globalEndTime) {
                camera.RetrieveResult(5000, ptrGrabResult, TimeoutHandling_ThrowException);

                if (ptrGrabResult->GrabSucceeded()) {
                    binFile.write((char*)ptrGrabResult->GetBuffer(), ptrGrabResult->GetPayloadSize());
                    logFile << get_ut_timestamp() << "," << ptrGrabResult->GetBlockID() << ",OK" << endl;
                    totalFramesSaved++;
                } else {
                    logFile << get_ut_timestamp() << ",0,ERR_" << ptrGrabResult->GetErrorCode() << endl;
                    totalDropCount++;
                }
            }
            binFile.close();
            logFile.close();
            
            cout << "\r[Progress] Saved: " << totalFramesSaved << " frames | Drops: " << totalDropCount << flush;
        }

        auto actualEndTime = chrono::steady_clock::now();
        camera.StopGrabbing();

        // --- FINAL STATISTICS REPORT ---
        chrono::duration<double> elapsed = actualEndTime - startTime;
        double averageFps = totalFramesSaved / elapsed.count();

        cout << endl << string(40, '=') << endl;
        cout << "ACQUISITION SUMMARY" << endl;
        cout << string(40, '-') << endl;
        cout << "Total Duration:     " << fixed << setprecision(2) << elapsed.count() << " seconds" << endl;
        cout << "Configured Rate:    " << configFps << " FPS" << endl;
        cout << "Average Saved Rate: " << averageFps << " FPS" << endl;
        cout << "Total Frames Saved: " << totalFramesSaved << endl;
        cout << "Total Drops/Errors: " << totalDropCount << endl;
        
        if (totalDropCount > 0) {
            double dropRate = (double)totalDropCount / (totalFramesSaved + totalDropCount) * 100.0;
            cout << "Drop Rate:          " << setprecision(2) << dropRate << "%" << endl;
        } else {
            cout << "Drop Rate:          0.00% (Perfect Capture)" << endl;
        }
        cout << string(40, '=') << endl;

    }
    catch (const GenericException &e) {
        cerr << "\nPylon Exception: " << e.GetDescription() << endl;
        return 1;
    }

    PylonTerminate();
    return 0;
}