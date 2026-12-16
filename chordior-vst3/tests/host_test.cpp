// Standalone, silent VST3 host. No audio driver, MIDI device or user's DAW is opened.
#include <windows.h>
#include <objbase.h>
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <exception>
#include <initializer_list>
#include <stdexcept>
#include <type_traits>
#include "pluginterfaces/base/ipluginbase.h"
#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/gui/iplugviewcontentscalesupport.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstmidicontrollers.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/eventlist.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/parameterchanges.h"

namespace {
using namespace Steinberg;
using namespace Steinberg::Vst;

// Optional visible regression harness. The owner imitates a DAW that hides
// floating editors when focus leaves its process. No application hooks, no
// keyboard/audio ports and no input injection into the user's desktop.
struct VisibleProbe {
    HWND root{}, panel{};
    bool passive = false;
    DWORD rendererPid = 0;
    unsigned deactivated = 0, foreignFocus = 0, hidden = 0, clicks = 0;
    bool quit = false;
    static LRESULT CALLBACK proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
        if (msg == WM_NCCREATE)
            SetWindowLongPtrW(h, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(
                reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams));
        auto* self = reinterpret_cast<VisibleProbe*>(GetWindowLongPtrW(h, GWLP_USERDATA));
        if (self) {
            if (msg == WM_CLOSE) { self->quit = true; return 0; }
            if (msg == WM_ACTIVATEAPP && !wp) {
                ++self->deactivated;
                HANDLE other = OpenThread(THREAD_QUERY_LIMITED_INFORMATION, FALSE, DWORD(lp));
                DWORD pid = other ? GetProcessIdOfThread(other) : 0;
                if (other) CloseHandle(other);
                if (self->rendererPid && pid == self->rendererPid) {
                    ++self->foreignFocus;
                    ShowWindow(h, SW_HIDE);
                }
                std::printf("Host activation left test process, thread %lu\n", DWORD(lp));
                std::fflush(stdout);
            }
            if (msg == WM_SHOWWINDOW && !wp) ++self->hidden;
            if (msg == WM_PARENTNOTIFY && LOWORD(wp) == WM_LBUTTONDOWN) ++self->clicks;
        }
        return DefWindowProcW(h, msg, wp, lp);
    }
    HWND create(int width, int height) {
        WNDCLASSW wc{};
        wc.hInstance = GetModuleHandleW(nullptr);
        wc.lpszClassName = L"ChordiorVisibleProbe";
        wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
        wc.lpfnWndProc = proc;
        RegisterClassW(&wc);
        const DWORD style = WS_CAPTION | WS_SYSMENU | WS_CLIPCHILDREN;
        RECT r{0, 0, width, height};
        AdjustWindowRectExForDpi(&r, style, FALSE, 0, GetDpiForSystem());
        root = CreateWindowExW(0, wc.lpszClassName, L"Chordior Monitor - VST3 input test", style,
               80, 70, r.right - r.left, r.bottom - r.top, nullptr, nullptr, wc.hInstance, this);
        return root;
    }
    void inspect() {
        RECT client{};
        GetClientRect(root, &client);
        POINT pt{client.right / 2, client.bottom / 2};
        ClientToScreen(root, &pt);
        HWND target = WindowFromPoint(pt);
        DWORD pid = 0;
        GetWindowThreadProcessId(target, &pid);
        std::printf("Visible panel %d, hit PID %lu, host PID %lu, target is host child %d\n",
            !!IsWindowVisible(root), pid, GetCurrentProcessId(), int(target == panel));
        std::fflush(stdout);
    }
    bool unobstructed() const {
        const auto hit = [&](POINT pt) {
            ClientToScreen(panel, &pt);
            return WindowFromPoint(pt) == panel;
        };
        if (!hit({2, 2})) return false;
        for (auto key : {L"ChordiorPianoPoint", L"ChordiorChoicePoint", L"ChordiorSearchPoint",
                         L"ChordiorSettingsPoint", L"ChordiorClearPoint"}) {
            auto point = reinterpret_cast<UINT_PTR>(GetPropW(panel, key));
            if (!point || !hit({LOWORD(point), HIWORD(point)})) return false;
        }
        return true;
    }
    // Keep a non-activating test window clear of existing floating DAW panels.
    // Only our own test HWND moves. No input ever goes to an obscuring window.
    static BOOL CALLBACK place(HMONITOR monitor, HDC, LPRECT, LPARAM data) {
        auto* self = reinterpret_cast<VisibleProbe*>(data);
        MONITORINFO mi{sizeof(mi)};
        RECT bounds{};
        if (!GetMonitorInfoW(monitor, &mi) || !GetWindowRect(self->root, &bounds)) return TRUE;
        const RECT& area = mi.rcWork;
        const int dx = area.right - area.left - (bounds.right - bounds.left);
        const int dy = area.bottom - area.top - (bounds.bottom - bounds.top);
        if (dx < 0 || dy < 0) return TRUE;
        for (int x : {dx, 0, dx / 2}) for (int y : {0, dy, dy / 2}) {
            SetWindowPos(self->root, HWND_TOPMOST, area.left + x, area.top + y, 0, 0,
                         SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW);
            if (self->unobstructed()) return FALSE;
        }
        return TRUE;
    }
};

void require(bool passed, const char* message) {
    if (!passed) throw std::runtime_error(message);
}

template<class Predicate>
bool waitFor(Predicate ready, DWORD timeout = 5000) {
    const auto end = GetTickCount64() + timeout;
    do {
        MSG msg{};
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if (ready()) return true;
        MsgWaitForMultipleObjectsEx(0, nullptr, 12, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
    } while (GetTickCount64() < end);
    return ready();
}

class Frame final : public IPlugFrame {
public:
    explicit Frame(HWND parent) : window(parent) { FUNKNOWN_CTOR }
    tresult PLUGIN_API resizeView(IPlugView* view, ViewRect* rect) override {
        if (!view || !rect || !SetWindowPos(window, nullptr, 0, 0, rect->getWidth(),
                rect->getHeight(), SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOZORDER))
            return kInvalidArgument;
        return view->onSize(rect);
    }
    HWND window;
    DECLARE_FUNKNOWN_METHODS
};
IMPLEMENT_FUNKNOWN_METHODS(Frame, IPlugFrame, IPlugFrame::iid)

constexpr wchar_t maskName[] = L"ChordiorMonitorMask";

BOOL CALLBACK findEditor(HWND child, LPARAM storage) {
    if (!GetPropW(child, maskName) || !GetPropW(child, L"ChordiorFrames") ||
        !GetPropW(child, L"ChordiorRendererPid") || !GetPropW(child, L"ChordiorInputReady"))
        return TRUE;
    *reinterpret_cast<HWND*>(storage) = child;
    return FALSE;
}

struct Editor {
    HWND parent{}, panel{};
    HANDLE process{};
    IPtr<IPlugView> view;
    IPtr<Frame> frame;
    bool attached = false;

    UINT_PTR prop(const wchar_t* name) const {
        return reinterpret_cast<UINT_PTR>(GetPropW(panel, name));
    }

    // Exercise the same DIB paint path that presents frames to the DAW, not
    // just the renderer state. Read a patch of the white C4 key above its tip.
    uint64_t keyPixels() const {
        RECT bounds{};
        require(GetClientRect(panel, &bounds) != FALSE, "Missing client area");
        BITMAPINFO info{};
        auto& b = info.bmiHeader;
        b.biSize = sizeof(b);
        b.biWidth = bounds.right;
        b.biHeight = -bounds.bottom;
        b.biPlanes = 1;
        b.biBitCount = 32;
        b.biCompression = BI_RGB;
        void* data{};
        HDC memory = CreateCompatibleDC(nullptr);
        HBITMAP bitmap = CreateDIBSection(memory, &info, DIB_RGB_COLORS, &data, nullptr, 0);
        require(memory && bitmap && data, "Cannot allocate host test bitmap");
        auto prior = SelectObject(memory, bitmap);
        SendMessageW(panel, WM_PRINTCLIENT, reinterpret_cast<WPARAM>(memory), PRF_CLIENT);
        GdiFlush();
        const auto point = prop(L"ChordiorPianoPoint");
        int x = LOWORD(point), y = HIWORD(point);
        uint64_t hash = 14695981039346656037ull;
        unsigned bright = 0;
        const auto* pixels = static_cast<const uint32_t*>(data);
        if (x >= 5 && y >= 20 && x + 5 < bounds.right && y < bounds.bottom) {
            for (int j = y - 20; j <= y; ++j) for (int i = x - 5; i <= x + 5; ++i) {
                const auto rgb = pixels[j * bounds.right + i] & 0xffffff;
                hash = (hash ^ rgb) * 1099511628211ull;
                bright += (rgb & 0xff) > 60 || (rgb & 0xff00) > 0x3c00 || rgb > 0x3c0000;
            }
        }
        SelectObject(memory, prior);
        DeleteObject(bitmap);
        DeleteDC(memory);
        require(bright > 10, "Host painted blank or placeholder pixels over C4");
        return hash;
    }

    void open(IEditController* controller, VisibleProbe* probe = nullptr) {
        view = owned(controller->createView(ViewType::kEditor));
        require(view && view->isPlatformTypeSupported(kPlatformTypeHWND) == kResultTrue,
                "No Windows IPlugView");
        if (probe && probe->passive) {
            FUnknownPtr<IPlugViewContentScaleSupport> scaling(view.get());
            require(scaling && scaling->setContentScaleFactor(1.f) == kResultTrue,
                    "Host could not request a 100% plug-in view");
        }
        ViewRect rect;
        require(view->getSize(&rect) == kResultOk && rect.getWidth() > 0 && rect.getHeight() > 0,
                "Invalid initial view bounds");
        parent = probe ? probe->create(rect.getWidth(), rect.getHeight()) :
            CreateWindowExW(0, L"STATIC", L"Chordior hidden test host",
            WS_POPUP | WS_CLIPCHILDREN, 0, 0, rect.getWidth(), rect.getHeight(),
            nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
        require(parent != nullptr, "Cannot create hidden host HWND");
        frame = owned(new Frame(parent));
        require(view->setFrame(frame) == kResultOk, "setFrame failed");
        attached = view->attached(parent, kPlatformTypeHWND) == kResultOk;
        require(attached, "IPlugView::attached failed");
        require(waitFor([&] {
            EnumChildWindows(parent, findEditor, reinterpret_cast<LPARAM>(&panel));
            return panel != nullptr;
        }, 30000), "Timed out waiting for the first offscreen frame");
        DWORD pid = 0;
        GetWindowThreadProcessId(panel, &pid);
        require(pid == GetCurrentProcessId() && GetParent(panel) == parent && !GetWindow(panel, GW_CHILD),
                "The host panel must be a native leaf in the host process");
        const auto renderer = DWORD(prop(L"ChordiorRendererPid"));
        require(renderer && renderer != pid, "Missing isolated renderer process");
        process = OpenProcess(SYNCHRONIZE, FALSE, renderer);
        require(process != nullptr, "Cannot observe editor process exit");
        std::printf("Host panel PID %lu, offscreen renderer PID %lu, initial size %dx%d\n",
                    pid, renderer, rect.getWidth(), rect.getHeight());
        if (probe) {
            probe->panel = panel;
            probe->rendererPid = renderer;
            if (probe->passive) {
                SetWindowPos(parent, HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW);
            } else ShowWindow(parent, SW_SHOWNORMAL);
            UpdateWindow(parent);
            if (probe->passive) {
                // A new top-level HWND can be visible before the compositor
                // has made it available for desktop hit testing.
                if (!waitFor([&] { return probe->unobstructed(); }, 350)) {
                    EnumDisplayMonitors(nullptr, nullptr, VisibleProbe::place, reinterpret_cast<LPARAM>(probe));
                    require(waitFor([&] { return probe->unobstructed(); }, 500),
                            "Desktop occluded the host test window at every available position");
                }
            }
            probe->inspect();
        }
    }

    void expect(unsigned mask) const {
        const auto read = [&] { return reinterpret_cast<UINT_PTR>(GetPropW(panel, maskName)); };
        if (!waitFor([&] { return read() == mask + 1; })) {
            std::fprintf(stderr, "Expected pitch mask 0x%x, Qt property = %llu (mask + 1)\n",
                         mask, static_cast<unsigned long long>(read()));
            throw std::runtime_error("Editor did not receive the expected note state");
        }
    }

    void checkClicks(VisibleProbe* probe = nullptr) const {
        const HWND container = panel;
        const auto ready = [&] { return prop(L"ChordiorInputReady"); };
        DWORD pid{};
        GetWindowThreadProcessId(container, &pid);
        require(pid == GetCurrentProcessId(), "Pointer target is outside the host process");
        const auto verifyChild = [&] {
            const LONG style = GetWindowLongW(panel, GWL_STYLE);
            const LONG extended = GetWindowLongW(panel, GWL_EXSTYLE);
            require(GetParent(panel) == parent && !GetWindow(panel, GW_CHILD) &&
                    (style & WS_CHILD) && !(style & WS_POPUP) &&
                    (style & WS_VISIBLE) && IsWindowEnabled(panel) && GetPropW(panel, maskName) && ready(),
                    "Host surface detached, hid or acquired a child window");
            require(extended & WS_EX_NOPARENTNOTIFY, "Unexpected parent notifications");
            if (probe)
                require(IsWindowVisible(parent) && IsWindowVisible(panel) && !probe->hidden && !probe->foreignFocus &&
                        GetForegroundWindow() != panel, "Floating host frame disappeared");
            if (HWND focus = GetFocus()) {
                DWORD owner = 0;
                GetWindowThreadProcessId(focus, &owner);
                require(owner == GetCurrentProcessId(), "Native focus left the host");
            }
        };
        const auto click = [&](LPARAM point) {
            verifyChild();
            POINT pt{LOWORD(point), HIWORD(point)};
            require(ChildWindowFromPointEx(container, pt, CWP_SKIPDISABLED | CWP_SKIPINVISIBLE)
                    == container, "Hit test reached the foreign Qt child");
            ClientToScreen(container, &pt);
            require(SendMessageW(container, WM_NCHITTEST, 0, MAKELPARAM(pt.x, pt.y)) == HTCLIENT,
                    "Host surface did not claim the hit");
            if (probe)
                require(WindowFromPoint(pt) == container, "Windows did not target the host's own HWND");
            const auto activation = SendMessageW(container, WM_MOUSEACTIVATE,
                reinterpret_cast<WPARAM>(parent), MAKELPARAM(HTCLIENT, WM_LBUTTONDOWN));
            require(activation == MA_ACTIVATE || activation == MA_NOACTIVATE,
                    "First press was discarded");
            const auto before = ready();
            SendMessageW(container, WM_MOUSEMOVE, 0, point);
            SendMessageW(container, WM_LBUTTONDOWN, MK_LBUTTON, point);
            SendMessageW(container, WM_LBUTTONUP, 0, point);
            require(waitFor([&] { return ready() == before + 1; }), "Qt did not receive a complete click");
            verifyChild();
        };
        require(waitFor([&] { return prop(L"ChordiorPianoPoint") && prop(L"ChordiorSelection"); }),
                "Missing test coordinates");
        // Exercise Qt logical focus without taking focus away from the desktop.
        SendMessageW(container, WM_SETFOCUS, 0, 0);
        const auto focus = GetFocus();
        if (!probe) {
            const auto settings = prop(L"ChordiorSettingsPoint");
            const auto before = ready();
            SendMessageW(container, WM_MOUSEMOVE, 0, settings);
            SendMessageW(container, WM_LBUTTONDOWN, MK_LBUTTON, settings);
            require(GetCapture() != panel, "Hidden editor captured desktop mouse");
            SendMessageW(container, WM_MOUSELEAVE, 0, 0);
            SendMessageW(container, WM_LBUTTONUP, 0, settings);
            require(waitFor([&] { return ready() == before + 1; }) && prop(L"ChordiorPanelCount") == 1,
                    "Pointer leaving a non-activating panel left a button pressed");
        }
        for (int pass = 0; pass < 8; ++pass) {
            click(MAKELPARAM(2, 2));
            require(GetFocus() == focus, "Blank click took native focus");
        }
        const auto initial = prop(L"ChordiorSelection") - 1;
        for (int pass = 0; pass < 6; ++pass) {
            const auto before = keyPixels();
            auto frameCount = prop(L"ChordiorFrames");
            click(prop(L"ChordiorPianoPoint"));
            require(GetFocus() == focus, "Piano click took native focus");
            const auto expected = (pass & 1) ? initial : (initial ^ (UINT_PTR(1) << 24));
            require(waitFor([&] { return prop(L"ChordiorSelection") == expected + 1; }),
                    "Piano click did not toggle exactly one C4");
            require(waitFor([&] {
                if (prop(L"ChordiorFrames") == frameCount) return false;
                frameCount = prop(L"ChordiorFrames");
                return keyPixels() != before;
            }), "C4 state changed without a visible host repaint");
        }
        click(prop(L"ChordiorChoicePoint"));
        require(waitFor([&] { return prop(L"ChordiorMenuOpen") == 2; }), "Inline menu failed to open");
        click(MAKELPARAM(2, 2));
        require(waitFor([&] { return prop(L"ChordiorMenuOpen") == 1; }), "Inline menu did not dismiss");
        click(prop(L"ChordiorSearchPoint"));
        for (wchar_t code : {L'i', L'o', L'n'}) SendMessageW(container, WM_CHAR, code, 0);
        require(waitFor([&] { return prop(L"ChordiorSearchLength") == 4; }),
                "Native text did not reach the in-editor search control");
        SendMessageW(container, WM_KEYDOWN, VK_ESCAPE, 0);
        require(waitFor([&] { return prop(L"ChordiorSearchLength") == 1; }),
                "Escape failed to dismiss the search");
        click(prop(L"ChordiorSettingsPoint"));
        require(waitFor([&] { return prop(L"ChordiorPanelCount") == 2; }), "Missing inline settings");
        SendMessageW(container, WM_KEYDOWN, VK_ESCAPE, 0);
        require(waitFor([&] { return prop(L"ChordiorPanelCount") == 1; }), "Settings failed to dismiss");
        verifyChild();
        if (probe) {
            click(prop(L"ChordiorPianoPoint"));
            click(prop(L"ChordiorClearPoint"));
            require(waitFor([&] { return prop(L"ChordiorSelection") == 1; }), "Clear did not empty selection");
        }
        SendMessageW(container, WM_KILLFOCUS, 0, 0);
        std::puts("Native host-only hits, eight blank clicks, six repainted C4 toggles, menu, typing and settings passed");
    }

    void resize() const {
        ViewRect rect;
        require(view->canResize() == kResultTrue && view->getSize(&rect) == kResultOk,
                "View does not support resizing");
        RECT before{};
        require(GetClientRect(panel, &before) != FALSE, "Missing host client rectangle");
        std::printf("Host client %ld x %ld, parent DPI %u, child DPI %u\n",
                    before.right, before.bottom, GetDpiForWindow(parent), GetDpiForWindow(panel));
        rect.right += 96;
        rect.bottom += 64;
        require(view->checkSizeConstraint(&rect) == kResultOk &&
                frame->resizeView(view, &rect) == kResultOk, "Resize request failed");
        ViewRect reported;
        require(view->getSize(&reported) == kResultOk && reported.getWidth() == rect.getWidth()
                && reported.getHeight() == rect.getHeight(), "View did not retain requested bounds");
        const bool resized = waitFor([&] {
            RECT now{};
            return GetClientRect(panel, &now) && now.right > 0 && now.bottom > 0 &&
                   (now.right != before.right || now.bottom != before.bottom) &&
                   prop(L"ChordiorFrameSize") == MAKELONG(rect.getWidth(), rect.getHeight());
        });
        RECT after{};
        GetClientRect(panel, &after);
        std::printf("Requested %d x %d, host client %ld x %ld\n",
                    rect.getWidth(), rect.getHeight(), after.right, after.bottom);
        require(resized, "Resize did not reach the offscreen renderer");
    }

    void checkScaleAndIdle() const {
        FUnknownPtr<IPlugViewContentScaleSupport> scaling(view.get());
        require(scaling != nullptr, "No DPI scaling support");
        for (float factor : {1.f, 1.25f, 2.f, 1.5f}) {
            ViewRect rect;
            require(scaling->setContentScaleFactor(factor) == kResultTrue &&
                    view->getSize(&rect) == kResultOk, "DPI change rejected");
            require(waitFor([&] {
                return prop(L"ChordiorFrameSize") == MAKELONG(rect.getWidth(), rect.getHeight());
            }), "Renderer did not follow host DPI");
            keyPixels();
        }
        // Polling for host notes must not require redrawing a static workspace.
        const auto settle = GetTickCount64() + 350;
        waitFor([&] { return GetTickCount64() >= settle; }, 400);
        const auto frames = prop(L"ChordiorFrames");
        require(!waitFor([&] { return prop(L"ChordiorFrames") > frames + 1; }, 350),
                "Idle renderer is continuously repainting");
        std::puts("100/125/150/200 percent host DPI and idle frame throttling passed");
    }

    bool close() {
        bool ok = true;
        if (attached) {
            ok = view->removed() == kResultOk;
            attached = false;
        }
        if (view) view->setFrame(nullptr);
        view = nullptr;
        if (process) {
            const bool exited = waitFor([&] {
                return WaitForSingleObject(process, 0) == WAIT_OBJECT_0;
            }, 10000);
            CloseHandle(process);
            process = nullptr;
            ok = ok && exited;
        }
        if (parent) {
            ok = !IsWindow(panel) && ok;
            DestroyWindow(parent);
            parent = nullptr;
        }
        return ok;
    }
    ~Editor() { close(); }
};

struct Instance {
    IPtr<IComponent> component;
    FUnknownPtr<IAudioProcessor> processor;
    FUnknownPtr<IEditController> controller;
    bool active = false, running = false;

    Instance(IPluginFactory* factory, const PClassInfo2& info, IHostApplication* host) {
        void* object = nullptr;
        require(factory->createInstance(info.cid, IComponent::iid, &object) == kResultOk && object,
                "Factory could not instantiate component");
        component = owned(static_cast<IComponent*>(object));
        require(component->initialize(host) == kResultOk, "Component initialization failed");
        processor = component.get();
        controller = component.get();
        require(processor && controller, "Expected a combined processor and edit controller");
    }
    ~Instance() {
        if (running) processor->setProcessing(false);
        if (active) component->setActive(false);
        component->terminate();
    }
    void start(int32 sampleSize = kSample32) {
        require(component->getBusCount(kEvent, kInput) == 1 &&
                component->getBusCount(kEvent, kOutput) == 0 &&
                component->getBusCount(kAudio, kOutput) == 1 &&
                component->getBusCount(kAudio, kInput) == 0, "Unexpected bus layout");
        auto in = SpeakerArr::kStereo, out = SpeakerArr::kStereo;
        require(processor->setBusArrangements(&in, 1, &out, 1) == kResultFalse,
                "Instrument accepted an audio input");
        require(processor->setBusArrangements(nullptr, 0, &out, 1)
                == kResultOk, "Cannot negotiate host channel layout");
        BusInfo bus{};
        require(component->getBusInfo(kEvent, kInput, 0, bus) == kResultOk &&
                bus.channelCount == 16, "Expected all 16 MIDI channels");
        require(component->getBusInfo(kAudio, kOutput, 0, bus) == kResultOk &&
                bus.channelCount == 2, "Unexpected output channel count");
        require(component->activateBus(kEvent, kInput, 0, true) == kResultOk &&
                component->activateBus(kAudio, kOutput, 0, true) == kResultOk,
                "Cannot enable event input and audio output");
        ProcessSetup setup{kRealtime, sampleSize, 256, 48000.};
        require(processor->canProcessSampleSize(sampleSize) == kResultTrue, "Unsupported precision");
        require(processor->setupProcessing(setup) == kResultOk, "Cannot configure 48 kHz processing");
        active = component->setActive(true) == kResultOk;
        require(active && processor->getLatencySamples() == 0, "Expected an active zero-latency plug-in");
        const auto result = processor->setProcessing(true);
        running = result == kResultOk || result == kNotImplemented;
        require(running, "Cannot start processing");
    }
};

// A silent instrument must also clear reused output buffers when MIDI is absent.
template<class Sample>
int32 checkSilence(IAudioProcessor* processor, ProcessData data) {
    constexpr int32 frames = 256;
    std::array<Sample, 2 * frames> output;
    output.fill(Sample(.375));
    Sample* channels[] = {output.data(), output.data() + frames};
    AudioBusBuffers bus;
    bus.numChannels = 2;
    if constexpr (std::is_same_v<Sample, Sample64>) {
        data.symbolicSampleSize = kSample64;
        bus.channelBuffers64 = channels;
    } else {
        data.symbolicSampleSize = kSample32;
        bus.channelBuffers32 = channels;
    }
    data.numSamples = frames;
    data.numOutputs = 1;
    data.outputs = &bus;
    require(processor->process(data) == kResultOk, "Processor rejected host block");
    require(std::all_of(output.begin(), output.end(), [](Sample v) { return v == 0; }) &&
            bus.silenceFlags == 3, "Monitor produced non-silent output");
    return frames;
}

struct Render {
    IAudioProcessor* processor;
    ParamID pedal{};
    ProcessContext context{};
    explicit Render(Instance& plugin) : processor(plugin.processor) {
        FUnknownPtr<IMidiMapping> mapping(plugin.controller.get());
        require(mapping && mapping->getMidiControllerAssignment(0, 0, kCtrlSustainOnOff, pedal)
                == kResultOk, "Missing CC64 IMidiMapping");
        require(plugin.controller->getParameterCount() == 64, "Unexpected instrument parameter count");
        for (int32 n = 0; n < plugin.controller->getParameterCount(); ++n) {
            ParameterInfo param{};
            require(plugin.controller->getParameterInfo(n, param) == kResultOk &&
                    param.id == 1024u + n && !(param.flags & ParameterInfo::kIsBypass),
                    "Instrument parameter layout changed");
        }
        context.sampleRate = 48000.;
        context.tempo = 120.;
        context.timeSigNumerator = context.timeSigDenominator = 4;
    }

    // Positive pitches start notes, negative pitches release them. CC64, if any,
    // precedes all note events in the same block to test sample ordering.
    void block(std::initializer_list<int> pitches, int sustain = -1, bool playing = true,
               bool live = false) {
        EventList events;
        for (int value : pitches) {
            Event e{};
            e.sampleOffset = 16 + 4 * events.getEventCount();
            e.flags = live ? Event::kIsLive : 0;
            if (value > 0) {
                e.type = Event::kNoteOnEvent;
                e.noteOn.pitch = static_cast<int16>(value);
                e.noteOn.velocity = .8f;
                e.noteOn.noteId = live ? -1 : value;
            } else {
                e.type = Event::kNoteOffEvent;
                e.noteOff.pitch = static_cast<int16>(-value);
                e.noteOff.noteId = live ? -1 : -value;
            }
            require(events.addEvent(e) == kResultOk, "Could not queue note");
        }
        ParameterChanges parameters(1);
        if (sustain >= 0) {
            int32 index = 0;
            auto* queue = parameters.addParameterData(pedal, index);
            require(queue && queue->addPoint(4, sustain ? 1. : 0., index) == kResultOk,
                    "Could not queue CC64");
        }
        context.state = ProcessContext::kTempoValid | ProcessContext::kTimeSigValid |
            ProcessContext::kProjectTimeMusicValid | (playing ? ProcessContext::kPlaying : 0);
        context.projectTimeMusic = context.projectTimeSamples / 24000.;
        ProcessData data;
        data.inputEvents = pitches.size() ? &events : nullptr;
        data.inputParameterChanges = &parameters;
        data.processContext = &context;
        const auto frames = checkSilence<Sample32>(processor, data);
        if (playing) context.projectTimeSamples += frames;
    }
};

void run(IPluginFactory* factory, const wchar_t* screenshot, bool interactive, bool visibleCheck,
         bool inspectTarget) {
    FUnknownPtr<IPluginFactory2> classes(factory);
    PClassInfo2 info{};
    const TUID original = INLINE_UID(0x49E71FB2, 0xBB7640C6, 0xBC88A245, 0xA210BE72);
    const TUID retired = INLINE_UID(0x6BC54C91, 0x75304038, 0xA32E32AF, 0x94361D39);
    require(classes && classes->countClasses() == 1 &&
            classes->getClassInfo2(0, &info) == kResultOk, "Expected a single instrument class");
    require(std::memcmp(original, info.cid, sizeof(TUID)) == 0 &&
            std::strcmp(info.name, "Chordior Monitor") == 0 &&
            std::strcmp(info.category, kVstAudioEffectClass) == 0 &&
            std::strcmp(info.subCategories, "Instrument|Tools") == 0, "Original instrument changed");
    void* obsolete = nullptr;
    require(factory->createInstance(retired, IComponent::iid, &obsolete) == kNoInterface && !obsolete,
            "Retired FX class is still available");
    std::puts("Only the original instrument is registered and the retired class is unavailable");
    auto host = owned(new HostApplication);
    if (interactive || visibleCheck || inspectTarget) {
        Instance plugin(factory, info, host);
        plugin.start();
        VisibleProbe probe;
        probe.passive = visibleCheck || inspectTarget;
        Editor editor;
        editor.open(plugin.controller, &probe);
        editor.expect(0);
        if (inspectTarget) {
            DWORD childPid{};
            GetWindowThreadProcessId(editor.panel, &childPid);
            std::printf("Editor PID %lu, child enabled %d\n", childPid, !!IsWindowEnabled(editor.panel));
            require(editor.close(), "Inspection shutdown failed");
            return;
        }
        if (visibleCheck) {
            editor.checkClicks(&probe);
            require(!probe.hidden && IsWindowVisible(probe.root), "Top-level host frame hid");
            require(editor.close(), "Visible editor shutdown failed");
            std::puts("Windows hit the host on every click and the entire frame stayed visible");
            return;
        }
        DWORD lastFocusPid = 0;
        waitFor([&] {
            DWORD pid = 0;
            if (HWND focus = GetFocus()) GetWindowThreadProcessId(focus, &pid);
            if (pid != lastFocusPid) {
                if (pid && pid != GetCurrentProcessId()) ++probe.foreignFocus;
                std::printf("Focus PID %lu, host active %d, child enabled %d\n",
                            pid, int(GetForegroundWindow() == editor.parent), !!IsWindowEnabled(editor.panel));
                std::fflush(stdout);
                lastFocusPid = pid;
            }
            return probe.quit || !IsWindow(editor.parent);
        }, 300000);
        probe.inspect();
        std::printf("Test finished: foreign focus %u, hidden %u, deactivations %u, parent clicks %u\n",
                    probe.foreignFocus, probe.hidden, probe.deactivated, probe.clicks);
        require(editor.close(), "Interactive editor shutdown failed");
        return;
    }
    {
        Instance plugin(factory, info, host);
        // A pre-upgrade instrument chunk contains just a header and the editor
        // preset. No extra flag may be required on read or appended on write.
        char json[] = R"({"version":1,"is_dark_theme":false,"piano_active_indices":[0,4,7]})";
        uint32 header[] = {0x314d4843u, 1260, 760, sizeof(json) - 1};
        MemoryStream legacy, echoed;
        require(legacy.write(header, sizeof(header), nullptr) == kResultOk &&
                legacy.write(json, sizeof(json) - 1, nullptr) == kResultOk &&
                legacy.seek(0, IBStream::kIBSeekSet, nullptr) == kResultOk &&
                plugin.component->setState(&legacy) == kResultOk &&
                plugin.component->getState(&echoed) == kResultOk &&
                legacy.getSize() == echoed.getSize() && std::memcmp(legacy.getData(),
                    echoed.getData(), static_cast<size_t>(legacy.getSize())) == 0,
                "Previous instrument state format changed");
        plugin.start(kSample64);
        checkSilence<Sample64>(plugin.processor, {});
        std::puts("Legacy instrument state and 64-bit silent output passed");
    }
    MemoryStream saved;
    {
        Instance plugin(factory, info, host);
        plugin.start();
        Render render(plugin);
        Editor editor;
        editor.open(plugin.controller);
        editor.expect(0);
        editor.checkScaleAndIdle();
        editor.resize();
        WIN32_FILE_ATTRIBUTE_DATA priorCapture{};
        if (screenshot) GetFileAttributesExW(screenshot, GetFileExInfoStandard, &priorCapture);
        constexpr unsigned major = (1u << 0) | (1u << 4) | (1u << 7);
        render.block({});
        editor.expect(0);
        // Sample the bare keyboard before opening any overlays. The panel
        // count updates before the renderer presents the dismissal frame.
        const auto quietKey = editor.keyPixels();
        const auto quietFrames = editor.prop(L"ChordiorFrames");
        render.block({60, 64, 67, 71});
        editor.expect(major | (1u << 11));
        require(waitFor([&] { return editor.prop(L"ChordiorFrames") != quietFrames &&
                editor.keyPixels() != quietKey; }), "Host MIDI did not visibly light C4");
        if (screenshot) {
            require(waitFor([&] {
                WIN32_FILE_ATTRIBUTE_DATA file{};
                return GetFileAttributesExW(screenshot, GetFileExInfoStandard, &file)
                    && file.nFileSizeLow > 1024 &&
                    CompareFileTime(&file.ftLastWriteTime, &priorCapture.ftLastWriteTime) != 0;
            }, 10000), "Timed out waiting for the optional PNG capture");
        }
        render.block({-71});
        editor.expect(major);
        render.block({-67, 62}, 1);
        editor.expect(major | (1u << 2));
        render.block({-60, -64, -62});
        editor.expect(major | (1u << 2));
        render.block({}, 0);
        editor.expect(0);
        render.block({65, 69});
        editor.expect((1u << 5) | (1u << 9));
        render.block({}, -1, false);
        editor.expect(0);
        render.block({61}, -1, false, true);
        editor.expect(1u << 1);
        render.block({-61}, -1, false, true);
        editor.expect(0);
        // Both edges may be delivered in a single buffer. The strike must
        // still reach the screen, then clear with no additional host events.
        render.block({66, -66}, -1, false, true);
        editor.expect(1u << 6);
        editor.expect(0);
        render.block({60, 64, 67});
        editor.expect(major);
        render.context.projectTimeSamples += 48000;
        render.block({62});
        editor.expect(1u << 2);
        render.context.projectTimeSamples = 0;
        render.block({});
        editor.expect(0);
        {
            Instance second(factory, info, host);
            second.start();
            Render other(second);
            other.block({65, 69});
            Editor another;
            another.open(second.controller);
            another.expect((1u << 5) | (1u << 9));
            render.block({61});
            editor.expect(1u << 1);
            another.expect((1u << 5) | (1u << 9));
            require(another.close(), "Second editor shutdown failed");
            render.block({-61});
            editor.expect(0);
        }
        std::puts("Single-block strikes, seeks, loop wrap and simultaneous instances passed");
        std::puts("Playback, individual releases, CC64, stop, live input and silence passed");
        editor.checkClicks();
        // Let the separate editor commit its first 200 ms snapshot even when
        // the UI and all events were processed faster than one save interval.
        const auto settled = GetTickCount64() + 250;
        waitFor([&] { return GetTickCount64() >= settled; }, 300);
        require(editor.close(), "Editor removal or process shutdown failed");
        require(plugin.component->getState(&saved) == kResultOk && saved.getSize() > 16,
                "No saved component state");
    }
    {
        Instance restored(factory, info, host);
        MemoryStream repeated;
        require(saved.seek(0, IBStream::kIBSeekSet, nullptr) == kResultOk &&
                restored.component->setState(&saved) == kResultOk &&
                restored.component->getState(&repeated) == kResultOk &&
                repeated.getSize() == saved.getSize() && std::memcmp(saved.getData(),
                    repeated.getData(), static_cast<size_t>(saved.getSize())) == 0,
                "Fresh instance did not restore the project state");
        std::printf("State round-trip passed (%lld bytes), editor exited\n",
                    static_cast<long long>(saved.getSize()));
        restored.start();
        Editor reloaded;
        reloaded.open(restored.controller);
        reloaded.expect(0);
        const HWND original = reloaded.panel;
        // DAWs may echo the editor's own chunk after an edit. Even one
        // transient detach here flashes the host's placeholder on screen.
        for (int pass = 0; pass < 3; ++pass) {
            MemoryStream echo;
            require(restored.component->getState(&echo) == kResultOk &&
                    echo.seek(0, IBStream::kIBSeekSet, nullptr) == kResultOk &&
                    restored.component->setState(&echo) == kResultOk, "State echo failed");
            require(!waitFor([&] {
                return !IsChild(reloaded.parent, original) || !GetPropW(original, maskName) ||
                       WaitForSingleObject(reloaded.process, 0) != WAIT_TIMEOUT;
            }, 250), "Unchanged state detached or restarted the editor");
        }
        std::puts("Repeated state echoes kept the original editor HWND and process");
        const auto previousRevision = reloaded.prop(L"ChordiorFrameRevision");
        char json[] = R"({"version":1,"is_dark_theme":false,"piano_active_indices":[2,6,9]})";
        uint32 header[] = {0x314d4843u, 1200, 740, sizeof(json) - 1};
        MemoryStream preset;
        require(preset.write(header, sizeof(header), nullptr) == kResultOk &&
                preset.write(json, sizeof(json) - 1, nullptr) == kResultOk &&
                preset.seek(0, IBStream::kIBSeekSet, nullptr) == kResultOk &&
                restored.component->setState(&preset) == kResultOk, "Changed preset switch failed");
        require(waitFor([&] {
            const auto revision = reloaded.prop(L"ChordiorFrameRevision");
            return IsWindow(original) && GetParent(original) == reloaded.parent &&
                revision > previousRevision && reloaded.prop(L"ChordiorRevision") == revision &&
                reloaded.prop(L"ChordiorSelection") == 1 + (1 << 2) + (1 << 6) + (1 << 9);
        }, 10000), "Editor did not refresh the preset in place");
        reloaded.checkClicks();
        Render afterRestore(restored);
        afterRestore.block({60, 64, 67});
        reloaded.expect(0x91);
        require(reloaded.close(), "Restored editor failed to close");
        std::puts("Open-editor preset reload and fresh notes passed");
    }
}

struct Module {
    HMODULE dll = nullptr;
    using Entry = bool (*)();
    Entry exitDll = nullptr;
    ~Module() {
        if (exitDll) exitDll();
        if (dll) FreeLibrary(dll);
    }
};
} // namespace

int wmain(int argc, wchar_t** argv) {
    if (argc < 2 || argc > 3) {
        std::fputs("Usage: host_test <absolute VST3 binary path> [capture.png|--visible-check|--interactive|--inspect-target]\n", stderr);
        return 2;
    }
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (FAILED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED))) return 2;
    int status = 0;
    try {
        require(SetEnvironmentVariableW(L"CHORDIOR_MONITOR_TEST_INPUT", L"1") != 0,
                "Could not configure hit testing");
        const bool interactive = argc == 3 && std::wcscmp(argv[2], L"--interactive") == 0;
        const bool visibleCheck = argc == 3 && std::wcscmp(argv[2], L"--visible-check") == 0;
        const bool inspectTarget = argc == 3 && std::wcscmp(argv[2], L"--inspect-target") == 0;
        const auto capture = argc == 3 && !interactive && !visibleCheck && !inspectTarget ? argv[2] : nullptr;
        if (capture) require(SetEnvironmentVariableW(L"CHORDIOR_MONITOR_CAPTURE", capture) != 0,
                               "Could not configure capture");
        Module module;
        module.dll = LoadLibraryW(argv[1]);
        require(module.dll != nullptr, "Cannot load specified plug-in binary");
        const auto init = reinterpret_cast<Module::Entry>(GetProcAddress(module.dll, "InitDll"));
        require(init && init(), "InitDll failed");
        module.exitDll = reinterpret_cast<Module::Entry>(GetProcAddress(module.dll, "ExitDll"));
        const auto getFactory = reinterpret_cast<GetFactoryProc>(
            GetProcAddress(module.dll, "GetPluginFactory"));
        require(module.exitDll && getFactory, "VST3 exports missing");
        auto factory = Steinberg::owned(getFactory());
        require(factory != nullptr, "GetPluginFactory returned null");
        run(factory, capture, interactive, visibleCheck, inspectTarget);
    } catch (const std::exception& e) {
        std::fprintf(stderr, "Host smoke test failed: %s\n", e.what());
        status = 1;
    }
    CoUninitialize();
    return status;
}
