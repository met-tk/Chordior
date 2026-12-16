#pragma once
#include <windows.h>
#include <cstdint>
#include <string>

namespace chordior {

// Raster output only. The editor has no HWND inside, or owned by, the DAW.
// After announcing a buffer the renderer waits for our acknowledgement
// before writing the other slot. Painting and slot switches both run on
// the host UI thread. Neither the audio thread nor the UI waits for Qt.
class EditorSurface {
    struct Header {
        volatile LONG published, accepted;
        uint32_t width, height, stride, revision;
        uint32_t reserved[10];
    };
    static_assert(sizeof(Header) == 64);
    Header* memory{};
    uint32_t serial{};
    const void* pixels{};
    BITMAPINFO info{};
    size_t length{};

public:
    EditorSurface() = default;
    EditorSurface(const EditorSurface&) = delete;
    EditorSurface& operator=(const EditorSurface&) = delete;
    ~EditorSurface() { clear(); }
    DWORD size() const {
        return MAKELONG(info.bmiHeader.biWidth, -info.bmiHeader.biHeight);
    }
    void clear() {
        if (memory) UnmapViewOfFile(memory);
        memory = nullptr;
        pixels = nullptr;
        serial = 0;
        length = 0;
    }
    bool receive(const std::wstring& name, LONG epoch, uint32_t id, uint32_t revision) {
        if (!id || id < serial) return false;
        auto* next = memory;
        size_t bytes = length;
        if (id != serial) {
            const auto tag = name + L"-frame-" + std::to_wstring(epoch) + L"-" + std::to_wstring(id);
            HANDLE file = OpenFileMappingW(FILE_MAP_WRITE, FALSE, tag.c_str());
            if (!file) return false;
            next = static_cast<Header*>(MapViewOfFile(file, FILE_MAP_WRITE, 0, 0, 0));
            CloseHandle(file);
            if (!next) return false;
            MEMORY_BASIC_INFORMATION region{};
            if (!VirtualQuery(next, &region, sizeof(region)) || region.RegionSize < sizeof(Header)) {
                UnmapViewOfFile(next);
                return false;
            }
            bytes = region.RegionSize;
        }
        const auto seq = InterlockedCompareExchange(&next->published, 0, 0);
        const uint32_t w = next->width, h = next->height, stride = next->stride;
        if (seq == next->accepted || !seq || w == 0 || h == 0 || w > 6144 || h > 4096 ||
            stride < uint64_t(w) * h * 4 || sizeof(Header) + uint64_t(stride) * 2 > bytes ||
            next->revision != revision) {
            if (next != memory) UnmapViewOfFile(next);
            return false;
        }
        if (next != memory) {
            clear();
            memory = next;
            length = bytes;
            serial = id;
        }
        pixels = reinterpret_cast<const uint8_t*>(memory + 1) + (seq & 1) * size_t(stride);
        auto& desc = info.bmiHeader;
        desc.biSize = sizeof(desc);
        desc.biWidth = static_cast<LONG>(w);
        desc.biHeight = -static_cast<LONG>(h); // Qt and the DIB both start at the top left.
        desc.biPlanes = 1;
        desc.biBitCount = 32;
        desc.biCompression = BI_RGB;
        InterlockedExchange(&memory->accepted, seq);
        return true;
    }
    bool paint(HDC dc, const RECT& bounds) const {
        if (!pixels) return false;
        const auto& desc = info.bmiHeader;
        // Stretch the last complete frame during resize. A slow render must
        // never expose a blank background or a loading screen between frames.
        SetStretchBltMode(dc, COLORONCOLOR);
        StretchDIBits(dc, 0, 0, bounds.right, bounds.bottom, 0, 0,
                      desc.biWidth, -desc.biHeight, pixels, &info, DIB_RGB_COLORS, SRCCOPY);
        return true;
    }
};
} // namespace chordior
