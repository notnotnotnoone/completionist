// Headless glass stills: renders the production lens pipeline over procedural
// backdrops and saves PNGs. No window, no desktop duplication, no typing needed,
// so it runs anywhere WARP does, including background shells. The backdrops are
// clearly synthetic; these stills prove the material, not a live product shot.
#include <windows.h>

#include <d3d11.h>
#include <objbase.h>
#include <wrl/client.h>

#include <filesystem>
#include <string>
#include <vector>

#include "../src/popup_palette.h"
#include "fixture.h"
#include "material.h"
#include "production_service.h"
#include "still_common.h"

namespace renderer {

namespace {
constexpr RECT kPanel{280, 150, 680, 370};

bool RenderVariant(ID3D11Device* device, ID3D11DeviceContext* context,
                   const palette::Theme& theme, bool dark, const std::wstring& directory) {
    const std::vector<still::Pixel> pixels = still::MakeBackdrop(theme);
    const std::wstring base = directory + (dark ? L"\\doc-dark" : L"\\doc-light");
    ComPtr<ID3D11Texture2D> backdrop;
    ComPtr<ID3D11ShaderResourceView> backdropView;
    if (!still::UploadBackdrop(device, pixels, backdrop, backdropView)) return false;
    if (!saveTexturePng(base + L".png", context, backdrop.Get())) return false;
    BlurMaterial material;
    if (!material.create(device, still::kWidth, still::kHeight)) return false;
    if (!material.blurRegions(context, backdropView.Get(), 96.0f, &kPanel, 1)) return false;
    float tint[4]{
        static_cast<float>(theme.surface.r) / 255.0f,
        static_cast<float>(theme.surface.g) / 255.0f,
        static_cast<float>(theme.surface.b) / 255.0f,
        dark ? kGlassTintAlphaDark : kGlassTintAlphaLight};
    const D3D11_VIEWPORT viewport{
        static_cast<float>(kPanel.left), static_cast<float>(kPanel.top),
        static_cast<float>(kPanel.right - kPanel.left),
        static_cast<float>(kPanel.bottom - kPanel.top), 0, 1};
    if (!material.renderLens(context, viewport, 26, 18, 96.0f, tint, true)) return false;
    return saveTexturePng(directory + (dark ? L"\\glass-dark.png" : L"\\glass-light.png"),
                           context, material.glassTexture.Get());
}
}  // namespace

int runStillCapture(const std::wstring& directory) {
    std::error_code error;
    std::filesystem::create_directories(directory, error);
    if (error) return ERROR_PATH_NOT_FOUND;
    const HRESULT comResult = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(comResult)) return ERROR_FUNCTION_FAILED;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    int result = ERROR_GEN_FAILURE;
    if (still::CreateWarpDevice(device, context) &&
        RenderVariant(device.Get(), context.Get(), palette::kLight, false, directory) &&
        RenderVariant(device.Get(), context.Get(), palette::kDark, true, directory)) {
        result = ERROR_SUCCESS;
    }
    CoUninitialize();
    return result;
}

}  // namespace renderer
