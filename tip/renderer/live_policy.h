#pragma once

namespace renderer {

enum class MaterialMode { Hidden, Opaque, Glass };
enum class OutputColorSpace { Unknown, Sdr709, Unsupported };
constexpr OutputColorSpace ClassifyOutputColorSpace(bool descriptorAvailable, bool supportedSdr709) {
    if (!descriptorAvailable) return OutputColorSpace::Unknown;
    return supportedSdr709 ? OutputColorSpace::Sdr709 : OutputColorSpace::Unsupported;
}
struct MaterialConditions {
    bool visible = false;
    bool locked = false;
    bool highContrast = false;
    bool transparencyEnabled = true;
    OutputColorSpace outputColorSpace = OutputColorSpace::Unknown;
    bool supportedSession = true;
    bool captureAvailable = true;
    // True only when the sampled desktop cannot contain our own windows:
    // sampled while hidden, then frozen while shown. Fail closed.
    bool backgroundClean = false;
};

constexpr MaterialMode ChooseMaterialMode(const MaterialConditions& c) {
    if (!c.visible || c.locked) return MaterialMode::Hidden;
    if (c.highContrast || !c.transparencyEnabled || c.outputColorSpace != OutputColorSpace::Sdr709 || !c.supportedSession ||
        !c.captureAvailable || !c.backgroundClean) return MaterialMode::Opaque;
    return MaterialMode::Glass;
}

// Shared transition used by rendering and policy tests. Capture resources are retired
// before an opaque/hidden state can be exposed to the user.
template<class Retire>
MaterialMode ApplyMaterialMode(MaterialMode current, const MaterialConditions& conditions, Retire retire) {
    const MaterialMode next = ChooseMaterialMode(conditions);
    if (current == MaterialMode::Glass && next != MaterialMode::Glass) retire();
    return next;
}

constexpr bool SupportsLiveWindowsBuild(unsigned major, unsigned minor, unsigned build) {
    return major > 10 || (major == 10 && (minor > 0 || (minor == 0 && build >= 19041)));
}

}  // namespace renderer
