#pragma once
#include <windows.h>
#include <objbase.h>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

namespace chordior {
constexpr uint32_t stateLimit = 65536;
struct SavedState {
    uint32_t revision, length;
    char bytes[stateLimit];
};

constexpr uint32_t inputCapacity = 1024;
struct InputPacket {
    uint32_t type, keys, position;
};

// Win64 shared memory ABI. The editor writes a clear request and commits
// alternating save slots, and advances the input read cursor. The host owns
// the other fields. No process-local pointers or callbacks cross this boundary.
struct Wire {
    char magic[8];
    DWORD pid;
    volatile LONG epoch;
    uint64_t parent;
    uint32_t width, height;
    volatile LONG notes;
    uint32_t playing;
    uint8_t velocity[128], flags[128], attacks[128];
    volatile LONG revision;
    uint32_t presetSize;
    char preset[stateLimit];
    volatile LONG committed;
    SavedState saved[2];
    uint8_t attackLevels[128], attackFlags[128];
    volatile LONG clearRequest, clearApplied;
    uint32_t reserved[2]; // Keep the CHRMN004 layout used by existing editors.
    // Only the editor and host UI thread access the following fields.
    // The audio thread never queues input or touches any pixel buffers.
    uint32_t scaleMilli;
    volatile LONG inputWrite, inputRead, inputCancelled, dimensions;
    InputPacket input[inputCapacity];
};
static_assert(offsetof(Wire, notes) == 32 && offsetof(Wire, revision) == 424 &&
              offsetof(Wire, committed) == 65968 && offsetof(Wire, saved) == 65972);
static_assert(offsetof(Wire, attackLevels) == 197060 && offsetof(Wire, clearRequest) == 197316 &&
              offsetof(Wire, clearApplied) == 197320 && offsetof(Wire, reserved) == 197324 &&
              offsetof(Wire, scaleMilli) == 197332 &&
              offsetof(Wire, inputWrite) == 197336 && offsetof(Wire, dimensions) == 197348 &&
              offsetof(Wire, input) == 197352 && sizeof(Wire) == 209640);

struct Session final {
    HANDLE mapping{};
    Wire* wire{};
    std::wstring name;
    int width = 1200, height = 740;
    Session() {
        GUID id{};
        wchar_t text[42]{};
        if (FAILED(CoCreateGuid(&id)) || !StringFromGUID2(id, text, 42)) return;
        name = std::wstring(L"Local\\ChordiorMonitor-") + text;
        mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0,
                                     sizeof(Wire), name.c_str());
        if (!mapping || GetLastError() == ERROR_ALREADY_EXISTS) return;
        wire = static_cast<Wire*>(MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(Wire)));
        if (!wire) return;
        std::memset(wire, 0, sizeof(Wire));
        std::memcpy(wire->magic, "CHRMN004", 8);
        wire->pid = GetCurrentProcessId();
    }
    // The separate MIDI insert still constructs Session(false).
    explicit Session(bool) : Session() {}
    ~Session() {
        if (wire) {
            InterlockedIncrement(&wire->epoch);
            UnmapViewOfFile(wire);
        }
        if (mapping) CloseHandle(mapping);
    }
    Session(const Session&) = delete;
    Session& operator=(const Session&) = delete;

    // Called only on the DAW's state/UI thread. A host preset supersedes editor
    // writes from any prior revision, even if the previous view is still closing.
    void load(const std::vector<char>& data) {
        // A host may echo a just-saved state while editing. A revision means
        // a different preset; an echo must not tear down the embedded editor.
        if (!wire || data.size() > stateLimit || data == save()) return;
        InterlockedIncrement(&wire->revision);
        wire->presetSize = static_cast<uint32_t>(data.size());
        if (!data.empty()) std::memcpy(wire->preset, data.data(), data.size());
        InterlockedIncrement(&wire->revision);
    }
    std::vector<char> save() const {
        if (!wire) return {};
        for (int retry = 0; retry < 3; ++retry) {
            const auto tick = InterlockedCompareExchange(&wire->committed, 0, 0);
            const auto& slot = wire->saved[tick & 1];
            const auto n = slot.length;
            if (!tick || n > stateLimit || slot.revision != uint32_t(wire->revision)) break;
            std::vector<char> data(slot.bytes, slot.bytes + n);
            if (tick == InterlockedCompareExchange(&wire->committed, 0, 0)) return data;
        }
        const auto n = (std::min)(wire->presetSize, stateLimit);
        return {wire->preset, wire->preset + n};
    }
};
} // namespace chordior
