#pragma once
#include <string>

namespace renderer {
int runProductionService(const std::wstring& screenshotDirectory = {});
int runMaterialReview(const std::wstring& screenshotDirectory);
int runStillCapture(const std::wstring& directory);
int runStillPopup(const std::wstring& directory);
}
