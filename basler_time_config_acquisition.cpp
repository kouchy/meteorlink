#include <pylon/PylonIncludes.h>
#include <iostream>
#include <string>
#include <fstream>
#include <sys/stat.h>
#include <chrono>
#include <iomanip>
#include <sstream>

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
        cout << "Usage: " << argv[0] << " <duration_s> <output_dir> <config.pfs>" << endl;
        return 1;
    }

    double durationSeconds = atof(argv[1]);
    string folderName = argv[2];
    string configFile = argv[3];

    PylonInitialize();

    try {
        CInstantCamera camera(CTlFactory::GetInstance().CreateFirstDevice());
        camera.Open();
        cout << "Connected to: " << camera.GetDeviceInfo().GetModelName() << endl;

        // --- LOAD CONFIGURATION ---
        cout << "Loading configuration: " << configFile << "..." << endl;
        CFeaturePersistence::Load(configFile.c_str(), &camera.GetNodeMap(), true);

        mkdir(folderName.c_str(), 0777);

        // --- SETUP TIME-BASED GRABBING ---
        // We start grabbing without a frame limit
        camera.StartGrabbing(GrabStrategy_OneByOne);

        auto startTime = chrono::steady_clock::now();
        auto endTime = startTime + chrono::milliseconds(static_cast<long long>(durationSeconds * 1000));
        
        CGrabResultPtr ptrGrabResult;
        int count = 0;

        cout << "Acquisition started. Duration: " << durationSeconds << "s" << endl;

        // Loop until current time exceeds calculated end time
        while (camera.IsGrabbing() && chrono::steady_clock::now() < endTime) {
            
            // Retrieve result (shorter timeout for high speed: 1000ms is plenty)
            camera.RetrieveResult(1000, ptrGrabResult, TimeoutHandling_ThrowException);

            if (ptrGrabResult->GrabSucceeded()) {
                string ts = get_ut_timestamp();
                const uint8_t* pBuffer = (uint8_t*)ptrGrabResult->GetBuffer();
                size_t size = ptrGrabResult->GetPayloadSize();

                char filename[512];
                snprintf(filename, sizeof(filename), "%s/UT_%s.raw", folderName.c_str(), ts.c_str());
                
                ofstream outFile(filename, ios::binary);
                outFile.write((char*)pBuffer, size);
                outFile.close();

                count++;
                
                // Update console every 100 frames to avoid slowing down high FPS capture
                if (count % 100 == 0) {
                    auto now = chrono::steady_clock::now();
                    double elapsed = chrono::duration_cast<chrono::milliseconds>(now - startTime).count() / 1000.0;
                    cout << "\rCaptured: " << count << " frames | Elapsed: " << fixed << setprecision(1) << elapsed << "/" << durationSeconds << "s" << flush;
                }
            }
        }

        camera.StopGrabbing();
        cout << "\nCapture finished. Total frames: " << count << endl;
        cout << "Average FPS: " << count / durationSeconds << endl;
    }
    catch (const GenericException &e) {
        cerr << "\nPylon Runtime Error: " << e.GetDescription() << endl;
        return 1;
    }

    PylonTerminate();
    return 0;
}