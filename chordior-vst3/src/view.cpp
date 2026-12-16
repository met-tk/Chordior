#include "public.sdk/source/vst/vstsinglecomponenteffect.h"
#include "public.sdk/source/common/pluginview.h"
#include "pluginterfaces/gui/iplugviewcontentscalesupport.h"
#include "session.h"
#include "editor_surface.h"
#include <algorithm>
#include <cmath>
#include <filesystem>
#include <windowsx.h>

extern HINSTANCE ghInst;
using namespace Steinberg;
using namespace Steinberg::Vst;

namespace chordior {
#ifdef CHORDIOR_MIDI_INSERT
std::filesystem::path midiEditorPath();
#endif
namespace {
class View final : public CPluginView, public IPlugViewContentScaleSupport {
    std::shared_ptr<Session> session;
    IPtr<EditController> controller;
    HWND host{};
    WNDPROC original{};
    HANDLE editor{};
    LONG generation{}, commit{};
    float scale = 1.f;
    bool failed = false, hostScale = false;
    bool tracking = false;
    unsigned buttons = 0;
    HCURSOR cursor = nullptr;
    EditorSurface surface;
    bool testMode = false;

    // SetParent across processes joins their input queues even if the other
    // window is disabled. The only native window here belongs to the host.
    // Qt consumes a bounded queue of plain values from its own event loop.
    static constexpr UINT frameReady = WM_APP + 0x1400;
    static constexpr UINT setCursorShape = WM_APP + 0x1500;
    static constexpr UINT requestKeys = WM_APP + 0x1501;
    void deliver(UINT message, WPARAM keys = 0, LPARAM position = 0) const {
        auto& w = *session->wire;
        if (!editor || !generation || w.epoch != generation) return;
        const uint32_t write = w.inputWrite;
        const uint32_t pending = write - uint32_t(w.inputRead);
        // Reserve space for the release and keyboard events on high-polling
        // mice. If the editor stalls, cancel rather than latch a held button.
        if (message == WM_MOUSEMOVE && pending >= inputCapacity - 64) return;
        if (pending >= inputCapacity) {
            InterlockedIncrement(&w.inputCancelled);
            return;
        }
        w.input[write % inputCapacity] = {message, uint32_t(keys), uint32_t(position)};
        InterlockedExchange(&w.inputWrite, LONG(write + 1));
    }
    static WPARAM modifiers() {
        return (GetKeyState(VK_SHIFT) < 0 ? MK_SHIFT : 0) |
               (GetKeyState(VK_CONTROL) < 0 ? MK_CONTROL : 0) |
               (GetKeyState(VK_MENU) < 0 ? 0x80 : 0);
    }
    void pointer(UINT msg, WPARAM wp, LPARAM lp) {
        const unsigned button = msg >= WM_MBUTTONDOWN ? MK_MBUTTON :
                                msg >= WM_RBUTTONDOWN ? MK_RBUTTON : MK_LBUTTON;
        const bool pressed = msg == WM_LBUTTONDOWN || msg == WM_LBUTTONDBLCLK ||
                             msg == WM_RBUTTONDOWN || msg == WM_RBUTTONDBLCLK ||
                             msg == WM_MBUTTONDOWN || msg == WM_MBUTTONDBLCLK;
        if (pressed) {
            buttons |= button;
            if (IsWindowVisible(host) && IsWindowEnabled(host) &&
                GetForegroundWindow() == GetAncestor(host, GA_ROOT)) {
                // Clicking a key or empty area must not change the DAW's focus.
                if (GetCapture() != host) SetCapture(host);
            }
        }
        if (msg == WM_MOUSEMOVE && !tracking) {
            TRACKMOUSEEVENT request{sizeof(request), TME_LEAVE, host, 0};
            tracking = TrackMouseEvent(&request) != FALSE;
        }
        if (msg == WM_MOUSEWHEEL || msg == WM_MOUSEHWHEEL) {
            POINT pt{GET_X_LPARAM(lp), GET_Y_LPARAM(lp)};
            if (!ScreenToClient(host, &pt)) return;
            lp = MAKELPARAM(pt.x, pt.y);
        }
        deliver(msg, wp | (modifiers() & 0x80), lp);
        if (msg == WM_LBUTTONUP || msg == WM_RBUTTONUP || msg == WM_MBUTTONUP) {
            buttons &= ~button;
            if (!buttons && GetCapture() == host) ReleaseCapture();
        }
    }

    static LRESULT CALLBACK procedure(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
        auto* self = reinterpret_cast<View*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (!self) return DefWindowProcW(hwnd, msg, wp, lp);
        switch (msg) {
            case WM_NCHITTEST: return HTCLIENT; // STATIC normally passes hits through.
            // Respect the host's floating window activation policy.
            case WM_MOUSEACTIVATE: return DefWindowProcW(hwnd, msg, wp, lp);
            case frameReady: {
                if (!self->editor || !self->generation || LONG(wp) != self->generation) return 0;
                try {
                    if (self->surface.receive(self->session->name, self->generation,
                                              uint32_t(lp), self->session->wire->revision)) {
                        InvalidateRect(hwnd, nullptr, FALSE);
                        if (self->testMode) {
                            const auto tick = reinterpret_cast<UINT_PTR>(GetPropW(hwnd, L"ChordiorFrames"));
                            SetPropW(hwnd, L"ChordiorFrameSize",
                                     reinterpret_cast<HANDLE>(UINT_PTR(self->surface.size())));
                            SetPropW(hwnd, L"ChordiorFrameRevision",
                                     reinterpret_cast<HANDLE>(UINT_PTR(self->session->wire->revision) + 1));
                            SetPropW(hwnd, L"ChordiorFrames", reinterpret_cast<HANDLE>(tick + 1));
                        }
                    }
                } catch (...) { /* Keep painting the previous complete frame. */ }
                return 0;
            }
            case requestKeys:
                // Only an explicit text field, keyboard navigation or an open
                // menu can request focus. Never reactivate a background DAW.
                if (LONG(wp) == self->generation && self->editor && IsWindowVisible(hwnd) &&
                    IsWindowEnabled(hwnd) && GetFocus() != hwnd &&
                    GetForegroundWindow() == GetAncestor(hwnd, GA_ROOT)) SetFocus(hwnd);
                return 0;
            case WM_LBUTTONDOWN: case WM_LBUTTONUP: case WM_LBUTTONDBLCLK:
            case WM_RBUTTONDOWN: case WM_RBUTTONUP: case WM_RBUTTONDBLCLK:
            case WM_MBUTTONDOWN: case WM_MBUTTONUP: case WM_MBUTTONDBLCLK:
            case WM_MOUSEMOVE: case WM_MOUSEWHEEL: case WM_MOUSEHWHEEL:
                self->pointer(msg, wp, lp);
                return 0;
            case WM_MOUSELEAVE:
                self->tracking = false;
                self->cursor = nullptr;
                // A non-activating DAW palette may not own capture. Once
                // outside this HWND, a release can then go to another window.
                if (self->buttons && GetCapture() != hwnd) {
                    self->buttons = 0;
                    self->deliver(WM_CANCELMODE);
                }
                self->deliver(msg);
                return 0;
            case WM_CAPTURECHANGED: case WM_CANCELMODE:
                if (self->buttons) {
                    self->buttons = 0;
                    self->deliver(WM_CANCELMODE);
                }
                break;
            case WM_SETFOCUS: case WM_KILLFOCUS:
                self->deliver(msg);
                return 0;
            case WM_GETDLGCODE:
                return DLGC_WANTARROWS | DLGC_WANTCHARS | DLGC_WANTTAB | DLGC_WANTALLKEYS;
            case WM_KEYDOWN: case WM_KEYUP: case WM_CHAR: case WM_UNICHAR:
                if (msg == WM_UNICHAR && wp == UNICODE_NOCHAR) return TRUE;
                self->deliver(msg, wp, modifiers());
                return 0;
            case WM_SETCURSOR:
                if (LOWORD(lp) == HTCLIENT) {
                    SetCursor(self->cursor ? self->cursor : LoadCursorW(nullptr, IDC_ARROW));
                    return TRUE;
                }
                break;
            case setCursorShape: {
                if (LONG(lp) != self->generation || !self->editor) return 0;
                LPCWSTR id = IDC_ARROW;
                switch (wp) {
                    case 4: id = IDC_IBEAM; break;
                    case 5: case 11: id = IDC_SIZENS; break;
                    case 6: case 12: id = IDC_SIZEWE; break;
                    case 7: id = IDC_SIZENESW; break;
                    case 8: id = IDC_SIZENWSE; break;
                    case 9: id = IDC_SIZEALL; break;
                    case 13: case 17: case 18: id = IDC_HAND; break;
                    case 14: id = IDC_NO; break;
                    case 2: id = IDC_CROSS; break;
                }
                self->cursor = LoadCursorW(nullptr, id);
                if (self->tracking || GetCapture() == hwnd) SetCursor(self->cursor);
                return 0;
            }
        }
        if (msg == WM_TIMER && wp == 1) {
            if (self->editor && WaitForSingleObject(self->editor, 0) == WAIT_OBJECT_0) {
                CloseHandle(self->editor);
                self->editor = nullptr;
                self->failed = true;
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            const LONG tick = self->session->wire->committed;
            if (tick != self->commit) {
                const bool userEdit = self->commit || self->session->wire->presetSize;
                self->commit = tick;
                if (userEdit && self->controller) self->controller->setDirty(true);
            }
            return 0;
        }
        if (msg == WM_ERASEBKGND) return 1;
        if (msg == WM_PAINT || msg == WM_PRINTCLIENT) {
            PAINTSTRUCT ps;
            HDC dc = msg == WM_PAINT ? BeginPaint(hwnd, &ps) : reinterpret_cast<HDC>(wp);
            RECT bounds{};
            GetClientRect(hwnd, &bounds);
            if (!self->failed && self->surface.paint(dc, bounds)) {
                if (msg == WM_PAINT) EndPaint(hwnd, &ps);
                return 0;
            }
            SetDCBrushColor(dc, RGB(21, 25, 32));
            FillRect(dc, &bounds, static_cast<HBRUSH>(GetStockObject(DC_BRUSH)));
            SetBkMode(dc, TRANSPARENT);
            SetTextColor(dc, RGB(208, 218, 225));
#ifdef CHORDIOR_MIDI_INSERT
            const auto label = self->failed ? L"编辑器无法启动，请检查 Chordior Monitor 1.4.0 的完整性"
                                            : L"Chordior MIDI Monitor";
#else
            const auto label = self->failed ? L"编辑器未能启动，请检查完整的 Chordior Monitor.vst3 文件夹"
                                            : L"Chordior Monitor";
#endif
            DrawTextW(dc, label,
                      -1, &bounds, DT_SINGLELINE | DT_CENTER | DT_VCENTER);
            if (msg == WM_PAINT) EndPaint(hwnd, &ps);
            return 0;
        }
        if (msg == WM_NCDESTROY) {
            self->host = nullptr;
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
        }
        return CallWindowProcW(self->original, hwnd, msg, wp, lp);
    }

    bool launch() {
#ifdef CHORDIOR_MIDI_INSERT
        const auto path = midiEditorPath();
        if (path.empty()) return false;
#else
        wchar_t module[32768]{};
        const auto length = GetModuleFileNameW(ghInst, module, 32768);
        if (!length || length >= 32768) return false;
        const auto path = std::filesystem::path(module).parent_path().parent_path() /
                          L"Resources" / L"ChordiorView" / L"ChordiorView.exe";
#endif
        auto command = L"\"" + path.wstring() + L"\" --vst-view \"" +
                       session->name + L":" + std::to_wstring(generation) + L"\"";
        STARTUPINFOW si{};
        si.cb = sizeof(si);
        PROCESS_INFORMATION pi{};
        if (!CreateProcessW(path.c_str(), command.data(), nullptr, nullptr, FALSE,
                            CREATE_NO_WINDOW, nullptr, path.parent_path().c_str(), &si, &pi))
            return false;
        editor = pi.hProcess;
        if (testMode)
            SetPropW(host, L"ChordiorRendererPid", reinterpret_cast<HANDLE>(UINT_PTR(pi.dwProcessId)));
        CloseHandle(pi.hThread);
        return true;
    }
    void notifySize() {
        session->width = int(std::lround(rect.getWidth() / scale));
        session->height = int(std::lround(rect.getHeight() / scale));
        if (host) {
            auto& wire = *session->wire;
            InterlockedIncrement(&wire.dimensions);
            wire.width = rect.getWidth();
            wire.height = rect.getHeight();
            wire.scaleMilli = uint32_t(std::lround(scale * 1000));
            InterlockedIncrement(&wire.dimensions);
            RECT client{};
            if (!GetClientRect(host, &client) || client.right != rect.getWidth() ||
                client.bottom != rect.getHeight())
                SetWindowPos(host, nullptr, 0, 0, rect.getWidth(), rect.getHeight(),
                             SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOMOVE);
        }
    }

public:
    View(std::shared_ptr<Session> s, EditController* owner)
        : session(std::move(s)), controller(owner) {
        // Some hosts never call setContentScaleFactor. IPlugView uses
        // physical pixels, while the Qt workspace measures logical pixels.
        scale = std::clamp(GetDpiForSystem() / 96.f, 1.f, 4.f);
        RECT desktop{};
        if (SystemParametersInfoW(SPI_GETWORKAREA, 0, &desktop, 0)) {
            session->width = std::clamp(session->width, 940,
                (std::max)(940, int((desktop.right - desktop.left) / scale) - 48));
            session->height = std::clamp(session->height, 610,
                (std::max)(610, int((desktop.bottom - desktop.top) / scale) - 96));
        }
        rect = ViewRect(0, 0, int(std::lround(session->width * scale)),
                              int(std::lround(session->height * scale)));
    }
    ~View() override { if (host || editor) removed(); }
    tresult PLUGIN_API queryInterface(const TUID _iid, void** obj) override {
        DEF_INTERFACE(IPlugViewContentScaleSupport)
        return CPluginView::queryInterface(_iid, obj);
    }
    REFCOUNT_METHODS(CPluginView)
    tresult PLUGIN_API isPlatformTypeSupported(FIDString type) override {
        return type && std::strcmp(type, kPlatformTypeHWND) == 0 ? kResultTrue : kResultFalse;
    }
    tresult PLUGIN_API attached(void* parent, FIDString type) override {
        if (!parent || isAttached() || isPlatformTypeSupported(type) != kResultTrue)
            return kResultFalse;
        if (!hostScale) {
            const auto dpi = GetDpiForWindow(static_cast<HWND>(parent));
            if (dpi) setContentScaleFactor(dpi / 96.f);
        }
        host = CreateWindowExW(WS_EX_NOPARENTNOTIFY, L"STATIC", L"Chordior Monitor",
                 WS_CHILD | WS_CLIPCHILDREN | WS_CLIPSIBLINGS, 0, 0,
                 rect.getWidth(), rect.getHeight(), static_cast<HWND>(parent),
                 nullptr, ghInst, nullptr);
        if (!host) return kResultFalse;
        SetWindowLongPtrW(host, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
        original = reinterpret_cast<WNDPROC>(SetWindowLongPtrW(host, GWLP_WNDPROC,
                                                reinterpret_cast<LONG_PTR>(procedure)));
        auto& w = *session->wire;
        w.parent = reinterpret_cast<uint64_t>(host);
        w.inputRead = w.inputWrite = w.inputCancelled = 0;
        testMode = GetEnvironmentVariableW(L"CHORDIOR_MONITOR_TEST_INPUT", nullptr, 0) > 0;
        notifySize();
        commit = w.committed;
        generation = InterlockedIncrement(&w.epoch);
        SetTimer(host, 1, 220, nullptr);
        ShowWindow(host, SW_SHOWNOACTIVATE);
        try { failed = !launch(); } catch (...) { failed = true; }
        return CPluginView::attached(parent, type);
    }
    tresult PLUGIN_API removed() override {
        if (generation) {
            InterlockedCompareExchange(&session->wire->epoch, generation + 1, generation);
            generation = 0;
        }
        if (host) {
            if (GetCapture() == host) ReleaseCapture();
            KillTimer(host, 1);
            DestroyWindow(host);
            host = nullptr;
        }
        if (editor) {
            CloseHandle(editor);
            editor = nullptr;
        }
        buttons = 0;
        surface.clear();
        tracking = false;
        cursor = nullptr;
        return CPluginView::removed();
    }
    tresult PLUGIN_API canResize() override { return kResultTrue; }
    tresult PLUGIN_API checkSizeConstraint(ViewRect* bounds) override {
        if (!bounds) return kInvalidArgument;
        bounds->right = bounds->left + std::clamp<int>(bounds->getWidth(), int(std::ceil(940 * scale)), 6144);
        bounds->bottom = bounds->top + std::clamp<int>(bounds->getHeight(), int(std::ceil(610 * scale)), 4096);
        return kResultTrue;
    }
    tresult PLUGIN_API onSize(ViewRect* bounds) override {
        if (!bounds || bounds->getWidth() <= 0 || bounds->getHeight() <= 0 ||
            bounds->getWidth() > 6144 || bounds->getHeight() > 4096) return kInvalidArgument;
        rect = *bounds;
        notifySize();
        return kResultOk;
    }
    tresult PLUGIN_API setContentScaleFactor(ScaleFactor next) override {
        if (!(next >= .75f && next <= 4.f)) return kResultFalse;
        hostScale = true;
        if (scale == next) return kResultTrue;
        scale = next;
        ViewRect proposed(0, 0, int(std::lround(session->width * scale)),
                               int(std::lround(session->height * scale)));
        checkSizeConstraint(&proposed);
        if (plugFrame && plugFrame->resizeView(this, &proposed) == kResultTrue) return kResultTrue;
        return onSize(&proposed);
    }
};
} // namespace

IPlugView* createEditor(std::shared_ptr<Session> session, EditController* controller) {
    return new View(std::move(session), controller);
}
} // namespace chordior
