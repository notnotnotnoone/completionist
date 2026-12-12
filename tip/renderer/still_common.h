// Shared headless-still helpers: WARP device creation and procedural backdrops.
// Used by --still-capture (glass material stills) and --still-popup (full popup stills).
#pragma once

#include <windows.h>

#include <d3d11.h>
#include <objbase.h>
#include <wrl/client.h>

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

#include "../src/popup_palette.h"
#include "fixture.h"

namespace renderer::still {

using Microsoft::WRL::ComPtr;

constexpr UINT kWidth = 960;
constexpr UINT kHeight = 540;

struct Pixel {
    std::uint8_t b, g, r, a;
};

inline void FillRect(std::vector<Pixel>& pixels, int left, int top, int right, int bottom,
                     std::uint8_t r, std::uint8_t g, std::uint8_t b) {
    for (int y = top; y < bottom; ++y) {
        if (y < 0 || y >= static_cast<int>(kHeight)) continue;
        for (int x = left; x < right; ++x) {
            if (x < 0 || x >= static_cast<int>(kWidth)) continue;
            Pixel& p = pixels[static_cast<size_t>(y) * kWidth + x];
            p.b = b; p.g = g; p.r = r; p.a = 255;
        }
    }
}

inline void FillCircle(std::vector<Pixel>& pixels, int cx, int cy, int radius,
                       std::uint8_t r, std::uint8_t g, std::uint8_t b) {
    for (int y = cy - radius; y <= cy + radius; ++y) {
        for (int x = cx - radius; x <= cx + radius; ++x) {
            const int dx = x - cx, dy = y - cy;
            if (dx * dx + dy * dy > radius * radius) continue;
            if (x < 0 || y < 0 || x >= static_cast<int>(kWidth) || y >= static_cast<int>(kHeight)) continue;
            Pixel& p = pixels[static_cast<size_t>(y) * kWidth + x];
            p.b = b; p.g = g; p.r = r; p.a = 255;
        }
    }
}

// A fake document window: chrome bar, dots, text lines, a pine accent block and
// a photo-style gradient. Deterministic, no randomness. Clearly synthetic; it is
// only ever a backdrop for the production rendering under test.
inline std::vector<Pixel> MakeBackdrop(const palette::Theme& theme) {
    std::vector<Pixel> pixels(static_cast<size_t>(kWidth) * kHeight);
    for (auto& p : pixels) { p.b = theme.paper.b; p.g = theme.paper.g; p.r = theme.paper.r; p.a = 255; }
    FillRect(pixels, 0, 0, kWidth, 52, theme.paper2.r, theme.paper2.g, theme.paper2.b);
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

inline bool CreateWarpDevice(ComPtr<ID3D11Device>& device, ComPtr<ID3D11DeviceContext>& context) {
    constexpr D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_11_0};
    // BGRA support is required for all Direct2D interop below.
    if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr,
                                 D3D11_CREATE_DEVICE_BGRA_SUPPORT, levels, 1,
                                 D3D11_SDK_VERSION, &device, nullptr, &context))) return false;
    return true;
}

inline bool UploadBackdrop(ID3D11Device* device, const std::vector<Pixel>& pixels,
                           ComPtr<ID3D11Texture2D>& texture, ComPtr<ID3D11ShaderResourceView>& view) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = kWidth; desc.Height = kHeight; desc.MipLevels = 1; desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM; desc.SampleDesc.Count = 1;
    desc.Usage = D3D11_USAGE_DEFAULT; desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA data{};
    data.pSysMem = pixels.data(); data.SysMemPitch = kWidth * 4;
    if (FAILED(device->CreateTexture2D(&desc, &data, &texture))) return false;
    return SUCCEEDED(device->CreateShaderResourceView(texture.Get(), nullptr, &view));
}

}  // namespace renderer::still
