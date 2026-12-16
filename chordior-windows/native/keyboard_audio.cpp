// Chordior live sampler. Only the control thread touches Python or allocates takes.
// The Windows audio engine requests frames on its own clock in shared mode.
#define NOMINMAX
#include <windows.h>
#include <audioclient.h>
#include <avrt.h>
#include <mmdeviceapi.h>
#include <wrl/client.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "avrt.lib")

using Microsoft::WRL::ComPtr;
namespace {
constexpr unsigned rate = 44100;
constexpr unsigned maxHeld = 32;
enum Mode { Playback, Offline, SilentDevice };

struct Voice {
    std::vector<float> data;
    unsigned frames = 0, channels = 0, offset = 0, loop = 0;
    unsigned remaining = 0, fadeLength = 0;
    int pitch = -1;
    uint64_t age = 0;
    float gain = 0;

    float level() const {
        if (!remaining) return gain;
        // Cubic smoothstep has a flat tangent at both ends of the tail.
        const float t = static_cast<float>(remaining) / fadeLength;
        return gain * t * t * (3.f - 2.f * t);
    }

    void release(unsigned ms) {
        const unsigned length = rate * ms / 1000;
        if (remaining && remaining <= length) return;
        // A retrigger or mute can shorten a release already in progress.
        // Continue from its current level without jumping back to full gain.
        gain = level();
        remaining = fadeLength = length;
    }

    void add(float* output, unsigned count) {
        for (unsigned i = 0; i < count; ++i) {
            const float amplitude = level();
            if (remaining) --remaining;
            const float* source = data.data() + offset * channels;
            output[2*i] += source[0] * amplitude;
            output[2*i+1] += source[channels-1] * amplitude;
            ++offset;
            if ((fadeLength && !remaining) || (offset == frames && !loop)) {
                pitch = -1;
                break;
            }
            if (offset == frames) offset = loop;
        }
    }
};

struct Sampler {
    std::mutex lock;
    std::array<Voice, maxHeld * 2> voices;
    uint64_t serial = 0;
    const Mode mode;
    HANDLE wake = nullptr, quit = nullptr, ready = nullptr;
    std::thread worker;
    std::atomic<HRESULT> status{E_PENDING};
    std::atomic<unsigned> framesSent{0}, emptyBuffers{0};

    explicit Sampler(Mode m) : mode(m) {}

    ~Sampler() {
        if (worker.joinable()) {
            SetEvent(quit);
            worker.join();
        }
        for (auto handle : {ready, quit, wake}) if (handle) CloseHandle(handle);
    }

    bool open() {
        if (mode == Offline) {
            status = S_OK;
            return true;
        }
        quit = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        ready = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        wake = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!quit || !ready || !wake) return false;
        worker = std::thread([this]() {
            HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            if (SUCCEEDED(hr)) {
                hr = stream();
                CoUninitialize();
            }
            status = hr;
            SetEvent(ready);
        });
        return WaitForSingleObject(ready, 5000) == WAIT_OBJECT_0 && SUCCEEDED(status.load());
    }

    void note(int pitch, const float* pcm, unsigned length, unsigned channels,
              unsigned loop, float gain) {
        // Copy outside the lock. Replacing a slot swaps its data out so even
        // deallocation of the previous take happens on the control thread.
        std::vector<float> take(pcm, pcm + length * channels);
        std::lock_guard<std::mutex> guard(lock);
        Voice *idle = nullptr, *oldest = nullptr, *tail = nullptr;
        unsigned held = 0;
        for (auto& v : voices) {
            if (v.pitch < 0) { if (!idle) idle = &v; continue; }
            if (v.pitch == pitch) v.release(20);
            if (v.remaining) {
                if (!tail || v.remaining < tail->remaining) tail = &v;
            } else {
                ++held;
                if (!oldest || v.age < oldest->age) oldest = &v;
            }
        }
        if (held >= maxHeld) oldest->release(20);
        Voice& v = *(idle ? idle : tail);
        v.data.swap(take);
        v.frames = length;
        v.channels = channels;
        v.offset = v.remaining = v.fadeLength = 0;
        v.loop = loop;
        v.gain = gain;
        v.pitch = pitch;
        v.age = ++serial;
    }

    void release(int pitch) {
        std::lock_guard<std::mutex> guard(lock);
        for (auto& v : voices) {
            if (v.pitch < 0) continue;
            if (pitch < 0) v.release(5);
            else if (v.pitch == pitch) v.release(150);
        }
    }

    bool render(float* output, unsigned count) {
        std::fill_n(output, count * 2, 0.f);
        bool active = false;
        {
            std::lock_guard<std::mutex> guard(lock);
            for (auto& v : voices) {
                if (v.pitch < 0) continue;
                active = true;
                v.add(output, count);
            }
        }
        // Leave ordinary notes untouched. A stereo-linked soft knee keeps a
        // dense chord below full scale with no gain steps at buffer boundaries.
        if (active) {
            for (unsigned i = 0; i < 2 * count; i += 2) {
                const float peak = std::max(std::abs(output[i]), std::abs(output[i + 1]));
                if (peak <= .76f) continue;
                const float excess = peak - .76f;
                const float scale = (.76f + .22f * excess / (.22f + excess)) / peak;
                output[i] *= scale;
                output[i + 1] *= scale;
            }
        }
        return active;
    }

    HRESULT stream() {
        ComPtr<IMMDeviceEnumerator> enumerator;
        ComPtr<IMMDevice> device;
        ComPtr<IAudioClient> client;
        ComPtr<IAudioRenderClient> sink;
        HRESULT hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                      IID_PPV_ARGS(&enumerator));
        if (FAILED(hr)) return hr;
        hr = enumerator->GetDefaultAudioEndpoint(eRender, eMultimedia, &device);
        if (FAILED(hr)) return hr;
        hr = device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                              reinterpret_cast<void**>(client.GetAddressOf()));
        if (FAILED(hr)) return hr;
        WAVEFORMATEX format{WAVE_FORMAT_IEEE_FLOAT, 2, rate, rate * 8, 8, 32, 0};
        const DWORD flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_NOPERSIST |
                            AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
        // Let Windows choose its shared-mode device period and do any necessary
        // sample-rate conversion. No timer resolution or system mixer changes.
        hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 0, 0, &format, nullptr);
        if (FAILED(hr)) return hr;
        UINT32 capacity = 0;
        if (FAILED(hr = client->GetBufferSize(&capacity))) return hr;
        if (FAILED(hr = client->SetEventHandle(wake))) return hr;
        if (FAILED(hr = client->GetService(IID_PPV_ARGS(&sink)))) return hr;
        BYTE* target = nullptr;
        if (FAILED(hr = sink->GetBuffer(capacity, &target))) return hr;
        if (FAILED(hr = sink->ReleaseBuffer(capacity, AUDCLNT_BUFFERFLAGS_SILENT))) return hr;
        if (FAILED(hr = client->Start())) return hr;
        DWORD task = 0;
        HANDLE mmcss = AvSetMmThreadCharacteristicsW(L"Pro Audio", &task);
        const HANDLE events[] = {quit, wake};
        status = S_OK;
        SetEvent(ready);
        while (true) {
            const DWORD result = WaitForMultipleObjects(2, events, FALSE, 2000);
            if (result == WAIT_OBJECT_0) break;
            if (result != WAIT_OBJECT_0 + 1) { hr = E_FAIL; break; }
            UINT32 padding = 0;
            if (FAILED(hr = client->GetCurrentPadding(&padding))) break;
            if (padding >= capacity) continue;
            const UINT32 available = capacity - padding;
            if (FAILED(hr = sink->GetBuffer(available, &target))) break;
            const bool active = render(reinterpret_cast<float*>(target), available);
            const DWORD options = active && mode == Playback ? 0 : AUDCLNT_BUFFERFLAGS_SILENT;
            if (FAILED(hr = sink->ReleaseBuffer(available, options))) break;
            if (padding == 0) ++emptyBuffers;
            framesSent += available;
        }
        client->Stop();
        if (mmcss) AvRevertMmThreadCharacteristics(mmcss);
        return hr;
    }
};
} // namespace

#define API extern "C" __declspec(dllexport)
API Sampler* keyboard_open(int mode) noexcept {
    if (mode < Playback || mode > SilentDevice) return nullptr;
    try {
        auto sampler = std::make_unique<Sampler>(static_cast<Mode>(mode));
        return sampler->open() ? sampler.release() : nullptr;
    } catch (...) { return nullptr; }
}
API void keyboard_close(Sampler* s) noexcept { delete s; }
API int keyboard_start(Sampler* s, int pitch, const float* data, unsigned frames,
                       unsigned channels, unsigned loop, float gain) noexcept {
    if (!s || FAILED(s->status.load()) || !data || pitch < 0 || pitch > 127 ||
        frames < 1 || frames > rate * 60 || (channels != 1 && channels != 2) ||
        loop >= frames || !std::isfinite(gain)) return 0;
    try {
        s->note(pitch, data, frames, channels, loop, gain);
        return 1;
    } catch (...) { return 0; }
}
API void keyboard_release(Sampler* s, int pitch) noexcept { if (s) s->release(pitch); }
API int keyboard_render(Sampler* s, float* output, unsigned count) noexcept {
    if (!s || s->mode != Offline || !output || count > rate * 60) return 0;
    return s->render(output, count);
}
API int keyboard_status(Sampler* s, unsigned* frames, unsigned* empty) noexcept {
    if (!s) return 0;
    *frames = s->framesSent.load();
    *empty = s->emptyBuffers.load();
    return SUCCEEDED(s->status.load());
}
