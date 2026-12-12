// Headless popup stills: renders the REAL suggestion list (production text
// layout plus production glass material) into PNGs with no window, no desktop
// duplication, and no typing. The snapshot is synthetic but fixed; every pixel
// of the popup itself comes from the same TextRenderer and lens code that
// ships. Only the wallpaper behind the glass is fake.
#include <windows.h>

#include <d2d1_1.h>
#include <d3d11.h>
#include <dwrite.h>
#include <objbase.h>
#include <wrl/client.h>

#include <algorithm>
#include <cmath>
#include <filesystem>
#include <string>

#include "../src/popup_layout.h"
#include "../src/popup_palette.h"
#include "../src/render_protocol.h"
#include "fixture.h"
#include "material.h"
#include "production_service.h"
#include "still_common.h"
#include "text.h"

namespace renderer {

namespace {

// Mirrors the review fixture's content so stills and the interactive review
// show the same words. Fixed by design: this is a product render, not a demo.
constexpr int kStillScale = 3;
constexpr float kStillDpi = 96.0f * static_cast<float>(kStillScale);

completionist::render::Snapshot StillSnapshot() {
    completionist::render::Snapshot snapshot{};
    snapshot.owner = {GetCurrentProcessId(), 0, "still-popup", 1};
    snapshot.revision = 1;
    snapshot.caret = {300 * kStillScale, 220 * kStillScale, 302 * kStillScale, 244 * kStillScale};
    snapshot.words = {{L"know", "local", {}}, {L"knowledge", "learned", {}}, {L"known", "local", {}}};
    snapshot.selection = 0;
    snapshot.typedFragment = L"kno";
    snapshot.phrase = L"where the meeting is";
    snapshot.phraseLead = L"kno";
    snapshot.ai = completionist::render::AiState::Scheduled;
    snapshot.waitMs = 400;
    snapshot.engineConnected = true;
    snapshot.settings.font_size = 12;
    return snapshot;
}

std::vector<still::Pixel> MakeSharpBackdrop(const palette::Theme& theme, UINT w, UINT h) {
    std::vector<still::Pixel> pixels(static_cast<size_t>(w) * h);
    const float fw = static_cast<float>(w);
    const float fh = static_cast<float>(h);
    for (UINT y = 0; y < h; ++y) {
        const float ny = static_cast<float>(y) / fh;
        for (UINT x = 0; x < w; ++x) {
            const float nx = static_cast<float>(x) / fw;
            // Subtle, balanced ambient glow behind the glass so rim refraction shines
            // without cutting harshly across the typography.
            const float d1x = (nx - 0.36f) / 0.28f;
            const float d1y = (ny - 0.56f) / 0.32f;
            const float g1 = std::exp(-(d1x * d1x + d1y * d1y));
            const float d2x = (nx - 0.66f) / 0.26f;
            const float d2y = (ny - 0.48f) / 0.30f;
            const float g2 = std::exp(-(d2x * d2x + d2y * d2y));
            const float r = theme.paper.r + g1 * (theme.tsf.r - theme.paper.r) * 0.38f +
                            g2 * (theme.engine.r - theme.paper.r) * 0.28f;
            const float g = theme.paper.g + g1 * (theme.tsf.g - theme.paper.g) * 0.38f +
                            g2 * (theme.engine.g - theme.paper.g) * 0.28f;
            const float b = theme.paper.b + g1 * (theme.tsf.b - theme.paper.b) * 0.38f +
                            g2 * (theme.engine.b - theme.paper.b) * 0.28f;
            still::Pixel& p = pixels[static_cast<size_t>(y) * w + x];
            p.r = static_cast<std::uint8_t>(std::clamp(r, 0.0f, 255.0f));
            p.g = static_cast<std::uint8_t>(std::clamp(g, 0.0f, 255.0f));
            p.b = static_cast<std::uint8_t>(std::clamp(b, 0.0f, 255.0f));
            p.a = 255;
        }
    }
    return pixels;
}

bool RenderPopup(ID3D11Device* device, ID3D11DeviceContext* context,
                 ID2D1DeviceContext* d2d,
                 IDWriteFactory* writeFactory, const palette::Theme& theme,
                 bool dark, const std::wstring& path) {
    const UINT bgW = still::kWidth * static_cast<UINT>(kStillScale);
    const UINT bgH = still::kHeight * static_cast<UINT>(kStillScale);
    const std::vector<still::Pixel> pixels = MakeSharpBackdrop(theme, bgW, bgH);
    D3D11_TEXTURE2D_DESC bgDesc{};
    bgDesc.Width = bgW; bgDesc.Height = bgH; bgDesc.MipLevels = 1; bgDesc.ArraySize = 1;
    bgDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM; bgDesc.SampleDesc.Count = 1;
    bgDesc.Usage = D3D11_USAGE_DEFAULT; bgDesc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA bgData{};
    bgData.pSysMem = pixels.data(); bgData.SysMemPitch = bgW * 4;
    ComPtr<ID3D11Texture2D> backdrop;
    ComPtr<ID3D11ShaderResourceView> backdropView;
    if (FAILED(device->CreateTexture2D(&bgDesc, &bgData, &backdrop))) return false;
    if (FAILED(device->CreateShaderResourceView(backdrop.Get(), nullptr, &backdropView))) return false;

    BlurMaterial material;
    if (!material.create(device, bgW, bgH)) return false;
    if (!material.blur(context, backdropView.Get(), kStillDpi)) return false;

    const completionist::render::Snapshot snapshot = StillSnapshot();
    text::TextRenderer textRenderer(writeFactory);
    text::PreparedText prepared;
    if (!textRenderer.Prepare(snapshot, 330.0f, &prepared)) return false;
    const completionist::layout::WorkArea work{
        {0, 0, static_cast<LONG>(bgW), static_cast<LONG>(bgH)},
        static_cast<unsigned>(kStillDpi)};
    const completionist::layout::Layout layout =
        completionist::layout::Place(snapshot, work, prepared.metrics);
    const LONG width = layout.menuBounds.right - layout.menuBounds.left;
    const LONG height = layout.menuBounds.bottom - layout.menuBounds.top;
    if (width <= 0 || height <= 0) return false;

    float tint[4]{
        static_cast<float>(theme.surface.r) / 255.0f,
        static_cast<float>(theme.surface.g) / 255.0f,
        static_cast<float>(theme.surface.b) / 255.0f,
        dark ? kGlassTintAlphaDark : kGlassTintAlphaLight};
    const D3D11_VIEWPORT viewport{
        static_cast<float>(layout.menuBounds.left), static_cast<float>(layout.menuBounds.top),
        static_cast<float>(width), static_cast<float>(height), 0, 1};
    if (!material.renderLens(context, viewport, 26, 18, kStillDpi, tint, true)) return false;

    // Own render target sized to the panel (no swapchain, no window).
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = static_cast<UINT>(width); desc.Height = static_cast<UINT>(height);
    desc.MipLevels = 1; desc.ArraySize = 1; desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    desc.SampleDesc.Count = 1; desc.Usage = D3D11_USAGE_DEFAULT;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET;
    ComPtr<ID3D11Texture2D> panel;
    if (FAILED(device->CreateTexture2D(&desc, nullptr, &panel))) return false;
    ComPtr<IDXGISurface> panelSurface;
    if (FAILED(panel->QueryInterface(IID_PPV_ARGS(&panelSurface)))) return false;
    const auto targetProperties = D2D1::BitmapProperties1(
        D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW,
        D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED), kStillDpi, kStillDpi);
    ComPtr<ID2D1Bitmap1> target;
    if (FAILED(d2d->CreateBitmapFromDxgiSurface(panelSurface.Get(), &targetProperties, &target))) return false;

    // Blurred glass first (same source the production popup draws).
    ComPtr<IDXGISurface> glassSurface;
    if (FAILED(material.glassTexture->QueryInterface(IID_PPV_ARGS(&glassSurface)))) return false;
    const auto glassProperties = D2D1::BitmapProperties1(
        D2D1_BITMAP_OPTIONS_NONE,
        D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED), kStillDpi, kStillDpi);
    ComPtr<ID2D1Bitmap1> glassSource;
    if (FAILED(d2d->CreateBitmapFromDxgiSurface(glassSurface.Get(), &glassProperties, &glassSource))) return false;

    d2d->SetTarget(target.Get());
    d2d->SetDpi(kStillDpi, kStillDpi);
    d2d->SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE);
    d2d->BeginDraw();
    const float invScale = 1.0f / static_cast<float>(kStillScale);
    const float wDip = static_cast<float>(width) * invScale;
    const float hDip = static_cast<float>(height) * invScale;
    d2d->DrawBitmap(glassSource.Get(), D2D1::RectF(0, 0, wDip, hDip), 1.0f,
                    D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR,
                    D2D1::RectF(static_cast<float>(layout.menuBounds.left) * invScale,
                                static_cast<float>(layout.menuBounds.top) * invScale,
                                static_cast<float>(layout.menuBounds.right) * invScale,
                                static_cast<float>(layout.menuBounds.bottom) * invScale));
    const bool textReady = textRenderer.Draw(d2d, snapshot, layout, prepared, theme,
                                             text::Surface::Menu, 1.0f, true);
    const HRESULT drawn = d2d->EndDraw();
    d2d->SetTarget(nullptr);
    if (!textReady || FAILED(drawn)) return false;
    return saveTexturePng(path, context, panel.Get());
}

}  // namespace

int runStillPopup(const std::wstring& directory) {
    std::error_code error;
    std::filesystem::create_directories(directory, error);
    if (error) return ERROR_PATH_NOT_FOUND;
    const HRESULT comResult = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(comResult)) return ERROR_FUNCTION_FAILED;
    int result = ERROR_GEN_FAILURE;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<ID2D1Factory1> d2dFactory;
    ComPtr<IDWriteFactory> writeFactory;
    ComPtr<ID2D1Device> d2dDevice;
    ComPtr<ID2D1DeviceContext> d2d;
    D2D1_FACTORY_OPTIONS options{};
    ComPtr<IDXGIDevice> dxgiDevice;
    if (still::CreateWarpDevice(device, context) &&
        SUCCEEDED(D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, options, d2dFactory.GetAddressOf())) &&
        SUCCEEDED(DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory),
                                      reinterpret_cast<IUnknown**>(writeFactory.GetAddressOf()))) &&
        SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(&dxgiDevice))) &&
        SUCCEEDED(d2dFactory->CreateDevice(dxgiDevice.Get(), &d2dDevice)) &&
        SUCCEEDED(d2dDevice->CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE, &d2d)) &&
        RenderPopup(device.Get(), context.Get(), d2d.Get(), writeFactory.Get(),
                    palette::kLight, false, directory + L"\\popup-glass-light.png") &&
        RenderPopup(device.Get(), context.Get(), d2d.Get(), writeFactory.Get(),
                    palette::kDark, true, directory + L"\\popup-glass-dark.png")) {
        result = ERROR_SUCCESS;
    }
    CoUninitialize();
    return result;
}

}  // namespace renderer
