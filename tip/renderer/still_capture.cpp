// Headless glass stills: renders the production lens pipeline (same shaders,
// same blur, same tint constants as live glass) over procedural backdrops and
// saves PNGs. No window, no desktop duplication, no typing needed, so it runs
// anywhere WARP does, including background shells. The backdrops are clearly
// synthetic; these stills prove the material, not a live product shot.
#include "material.h"

#include <windows.h>

#include <d3d11.h>
#include <objbase.h>
#include <wrl/client.h>

#include <cmath>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

#include "../src/popup_palette.h"
#include "fixture.h"
#include "production_service.h"

namespace renderer {
namespace {

constexpr UINT kStillWidth = 960;
constexpr UINT kStillHeight = 540;
constexpr RECT kPanel{280, 150, 680, 370};

struct Pixel {
    std::uint8_t b, g, r, a;
};

void FillRect(std::vector<Pixel>& pixels, int left, int top, int right, int bottom,
              std::uint8_t r, std::uint8_t g, std::uint8_t b) {
    for (int y = top; y < bottom; ++y) {
        if (y < 0 || y >= static_cast<int>(kStillHeight)) continue;
        for (int x = left; x < right; ++x) {
            if (x < 0 || x >= static_cast<int>(kStillWidth)) continue;
            Pixel& p = pixels[static_cast<size_t>(y) * kStillWidth + x];
            p.b = b; p.g = g; p.r = r; p.a = 255;
        }
    }
}

void FillCircle(std::vector<Pixel>& pixels, int cx, int cy, int radius,
                std::uint8_t r, std::uint8_t g, std::uint8_t b) {
    for (int y = cy - radius; y <= cy + radius; ++y) {
        for (int x = cx - radius; x <= cx + radius; ++x) {
            const int dx = x - cx, dy = y - cy;
            if (dx * dx + dy * dy > radius * radius) continue;
            if (x < 0 || y < 0 || x >= static_cast<int>(kStillWidth) || y >= static_cast<int>(kStillHeight)) continue;
            Pixel& p = pixels[static_cast<size_t>(y) * kStillWidth + x];
            p.b = b; p.g = g; p.r = r; p.a = 255;
        }
    }
}

// A fake document window: chrome bar, traffic dots, text lines, one pine
// accent block and one photo-style gradient. Deterministic, no randomness.
std::vector<Pixel> MakeBackdrop(const palette::Theme& theme) {
    std::vector<Pixel> pixels(static_cast<size_t>(kStillWidth) * kStillHeight);
    for (auto& p : pixels) { p.b = theme.paper.b; p.g = theme.paper.g; p.r = theme.paper.r; p.a = 255; }
    FillRect(pixels, 0, 0, kStillWidth, 52, theme.paper2.r, theme.paper2.g, theme.paper2.b);
    FillCircle(pixels, 34, 26, 7, theme.accent.r, theme.accent.g, theme.accent.b);
    FillCircle(pixels, 58, 26, 7, theme.muted.r, theme.muted.g, theme.muted.b);
    FillCircle(pixels, 82, 26, 7, theme.ghost.r, theme.ghost.g, theme.ghost.b);
    for (int i = 0; i < 9; ++i) {
        const int y = 92 + i * 34;
        const int w = 200 + ((i * 167) % 260);
        FillRect(pixels, 48, y, 48 + w, y + 12, theme.ink.r, theme.ink.g, theme.ink.b);
    }
    FillRect(pixels, 640, 92, 912, 240, theme.engine.r, theme.engine.g, theme.engine.b);
    for (int y = 280; y < 420; ++y) {
        const float t = static_cast<float>(y - 280) / 140.0f;
        const std::uint8_t r = static_cast<std::uint8_t>(theme.tsf.r * (1.0f - t) + theme.accent.r * t);
        const std::uint8_t g = static_cast<std::uint8_t>(theme.tsf.g * (1.0f - t) + theme.accent.g * t);
        const std::uint8_t b = static_cast<std::uint8_t>(theme.tsf.b * (1.0f - t) + theme.accent.b * t);
        FillRect(pixels, 48, y, 420, y + 1, r, g, b);
    }
    return pixels;
}

bool SaveBackdrop(ID3D11Device* device, ID3D11DeviceContext* context,
                  const std::vector<Pixel>& pixels, const std::wstring& path,
                  ComPtr<ID3D11Texture2D>& texture, ComPtr<ID3D11ShaderResourceView>& view) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = kStillWidth; desc.Height = kStillHeight; desc.MipLevels = 1; desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM; desc.SampleDesc.Count = 1;
    desc.Usage = D3D11_USAGE_DEFAULT; desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA data{};
    data.pSysMem = pixels.data(); data.SysMemPitch = kStillWidth * 4;
    if (FAILED(device->CreateTexture2D(&desc, &data, &texture))) return false;
    if (FAILED(device->CreateShaderResourceView(texture.Get(), nullptr, &view))) return false;
    return saveTexturePng(path, context, texture.Get());
}

bool RenderVariant(ID3D11Device* device, ID3D11DeviceContext* context,
                   const palette::Theme& theme, bool dark, const std::wstring& directory) {
    const std::vector<Pixel> pixels = MakeBackdrop(theme);
    const std::wstring base = directory + (dark ? L"\\doc-dark" : L"\\doc-light");
    ComPtr<ID3D11Texture2D> backdrop;
    ComPtr<ID3D11ShaderResourceView> backdropView;
    if (!SaveBackdrop(device, context, pixels, base + L".png", backdrop, backdropView)) return false;
    BlurMaterial material;
    if (!material.create(device, kStillWidth, kStillHeight)) return false;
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
    constexpr D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_11_0};
    HRESULT created = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0,
                                        levels, 1, D3D11_SDK_VERSION,
                                        &device, nullptr, &context);
    int result = ERROR_GEN_FAILURE;
    if (SUCCEEDED(created) &&
        RenderVariant(device.Get(), context.Get(), palette::kLight, false, directory) &&
        RenderVariant(device.Get(), context.Get(), palette::kDark, true, directory)) {
        result = ERROR_SUCCESS;
    }
    CoUninitialize();
    return result;
}

}  // namespace renderer
