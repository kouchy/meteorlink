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
    if (argc != 3) {
        cout << "Usage: " << argv[0] << " <duration_seconds> <output_directory>" << endl;
        return 1;
    }

    double duration = atof(argv[1]);
    string folderName = argv[2];

    PylonInitialize();

    try {
        CInstantCamera camera(CTlFactory::GetInstance().CreateFirstDevice());
        camera.Open();
        
        GenApi::INodeMap& nodemap = camera.GetNodeMap();

        // --- ROBUST FRAME RATE SETTING ---
        // Enable frame rate control
        GenApi::CBooleanPtr frameRateEnable(nodemap.GetNode("AcquisitionFrameRateEnable"));
        if (GenApi::IsWritable(frameRateEnable)) {
            frameRateEnable->SetValue(true);
        }

        // Set the rate to 25.0
        // Some cameras use 'AcquisitionFrameRateAbs', others use 'AcquisitionFrameRate'
        GenApi::CFloatPtr frameRate(nodemap.GetNode("AcquisitionFrameRate"));
        if (!GenApi::IsAvailable(frameRate)) {
            frameRate = nodemap.GetNode("AcquisitionFrameRateAbs");
        }

        if (GenApi::IsWritable(frameRate)) {
            frameRate->SetValue(25.0);
            cout << "Frame rate set to: " << frameRate->GetValue() << " fps" << endl;
        } else {
            cout << "Warning: Could not set frame rate. Using camera default." << endl;
        }
        // ----------------------------------

        mkdir(folderName.c_str(), 0777);

        int totalFrames = static_cast<int>(duration * 25);
        camera.StartGrabbing(totalFrames);

        CGrabResultPtr ptrGrabResult;
        int count = 0;

        while (camera.IsGrabbing()) {
            camera.RetrieveResult(5000, ptrGrabResult, TimeoutHandling_ThrowException);

            if (ptrGrabResult->GrabSucceeded()) {
                string ts = get_ut_timestamp();
                const uint8_t* pBuffer = (uint8_t*)ptrGrabResult->GetBuffer();
                size_t size = ptrGrabResult->GetPayloadSize();

                string path = folderName + "/UT_" + ts + ".raw";
                ofstream outFile(path, ios::binary);
                outFile.write((char*)pBuffer, size);
                outFile.close();

                count++;
                if (count % 25 == 0) cout << "\rRecorded " << count / 25 << " seconds..." << flush;
            }
        }
        cout << "\nDone." << endl;
    }
    catch (const GenericException &e) {
        cerr << "\nPylon Exception: " << e.GetDescription() << endl;
        return 1;
    }

    PylonTerminate();
    return 0;
}