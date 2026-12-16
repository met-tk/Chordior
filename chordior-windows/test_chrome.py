"""Input, layout and accessibility checks for frameless windows and menus."""
import ctypes
from ctypes import wintypes
from unittest.mock import patch

from test_support import DesktopTestCase

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QAbstractButton

from audio_settings_dialog import AudioSettingsDialog
from chord_finder import ChordStudioMainWindow
from scale_ui import MAJOR, MINOR
from window_frame import (CORNER_RADIUS, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND,
                          DWMWCP_ROUND, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT, HTCAPTION, HTCLIENT,
                          HTLEFT, HTMAXBUTTON, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT,
                          WM_NCHITTEST, WM_NCLBUTTONDOWN, frame_edge)


class _FrameProbe(ChordStudioMainWindow):
    """Record the OS move/size command without entering a mouse capture loop."""

    frame_command = None

    def nativeEvent(self, event_type, message):
        if message and getattr(self, "_native_frame", False):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x112 and msg.wParam & 0xfff0 in (0xf000, 0xf010):
                self.frame_command = msg.wParam
                return True, 0
        return super().nativeEvent(event_type, message)


class FrameInputTests(DesktopTestCase):
    """Run with QT_QPA_PLATFORM=windows to include Win32 child routing and cursors."""

    def setUp(self):
        super().setUp()
        self.w = _FrameProbe()
        self.w.resize(1440, 900)
        if self.app.platformName() == "windows":
            self.w.setAttribute(Qt.WA_ShowWithoutActivating)
            # A fully transparent HWND is skipped by ChildWindowFromPointEx.
            # Keep the real window opaque and beyond all connected displays.
            left = min(s.geometry().left() for s in self.app.screens())
            self.w.move(left - 2 * self.w.width(), 40)
        self.w.show()
        self.settle(25)

    def tearDown(self):
        self.w.close()
        super().tearDown()

    def test_owned_windows_never_promote_the_workspace_to_native_children(self):
        w = self.w
        for phase in ("launch", "studio", "dialog", "theme"):
            if phase == "studio":
                w.prog_studio.setAttribute(Qt.WA_DontShowOnScreen)
                w.prog_studio.show()
                w.prog_studio.close()
            elif phase == "dialog":
                settings = AudioSettingsDialog(w.play_settings, w, w.is_dark_theme)
                settings.setAttribute(Qt.WA_DontShowOnScreen)
                settings.show()
                settings.close()
            elif phase == "theme":
                w.apply_theme(not w.is_dark_theme)
            self.settle()
            for child in (w.workspace, w.toolbar, w.workspace_splitter, w.brand):
                self.assertFalse(child.testAttribute(Qt.WA_NativeWindow), (phase, child))
                self.assertIsNone(child.windowHandle(), (phase, child))

    def caption_point(self):
        w = self.w
        left = w.volume_slider if w.volume_slider.isVisible() else w.volume_btn
        mid = (left.geometry().right() + w.view_modes.geometry().left()) // 2
        return w.toolbar.mapTo(w, QPoint(mid, w.toolbar.height() // 2))

    def test_caption_and_all_eight_resize_directions(self):
        w = self.w
        cases = [
            (self.caption_point(), HTCAPTION, None),
            (w.brand.mapTo(w, w.brand.rect().center()), HTCAPTION, None),
            (w.volume_slider.mapTo(w, w.volume_slider.rect().center()), HTCLIENT, None),
            (w.theme_btn.mapTo(w, w.theme_btn.rect().center()), HTCLIENT, None),
            (QPoint(2, 250), HTLEFT, 32644), (QPoint(1438, 250), HTRIGHT, 32644),
            (QPoint(720, 2), HTTOP, 32645), (QPoint(720, 898), HTBOTTOM, 32645),
            # Stay inside the visible arc, including on systems using a region.
            (QPoint(8, 2), HTTOPLEFT, 32642), (QPoint(1431, 897), HTBOTTOMRIGHT, 32642),
            (QPoint(1437, 8), HTTOPRIGHT, 32643), (QPoint(2, 891), HTBOTTOMLEFT, 32643),
        ]
        for point, hit, cursor in cases:
            self.assertEqual(w.frame_hit(point), hit)
            if self.app.platformName() == "windows":
                self.assert_windows_hit(point, hit, cursor)

    def test_corner_grips_and_legacy_window_region(self):
        w = self.w
        native = self.app.platformName() == "windows"
        with patch("window_frame._prefer_system_corners", return_value=False):
            w._sync_window_corners()
            for width, height in ((940, 610), (1281, 741), (1440, 900)):
                w.resize(width, height)
                self.settle(15)
                for x, y in ((CORNER_RADIUS, 1), (1, CORNER_RADIUS)):
                    self.assertEqual(w.frame_hit(QPoint(x, y)), HTTOPLEFT)
                    self.assertEqual(w.frame_hit(QPoint(width - 1 - x, y)), HTTOPRIGHT)
                    self.assertEqual(w.frame_hit(QPoint(x, height - 1 - y)), HTBOTTOMLEFT)
                    self.assertEqual(w.frame_hit(QPoint(width - 1 - x, height - 1 - y)), HTBOTTOMRIGHT)
                if native:
                    self.assert_window_region(w)
            if native:
                w.setWindowOpacity(0.)
                for action in (w.showMaximized, w.showFullScreen, w.showNormal):
                    action()
                    self.settle(35)
                    self.assert_window_region(w)

    def assert_window_region(self, window):
        api, gdi = ctypes.windll.user32, ctypes.windll.gdi32
        hwnd = wintypes.HWND(int(window.windowHandle().winId()))
        bounds = wintypes.RECT()
        self.assertTrue(api.GetWindowRect(hwnd, ctypes.byref(bounds)))
        width, height = bounds.right - bounds.left, bounds.bottom - bounds.top
        gdi.CreateRectRgn.restype = wintypes.HRGN
        region = wintypes.HRGN(gdi.CreateRectRgn(0, 0, 0, 0))
        try:
            status = api.GetWindowRgn(hwnd, region)
            if window.isMaximized() or window.isFullScreen():
                self.assertEqual(status, 0)
                return
            self.assertTrue(status)
            for x in (0, width - 1):
                self.assertTrue(gdi.PtInRegion(region, x, height // 2))
                for y in (0, height - 1):
                    self.assertFalse(gdi.PtInRegion(region, x, y))
                    self.assertTrue(gdi.PtInRegion(region, width // 2, y))
        finally:
            gdi.DeleteObject(region)

    def test_restoring_from_fullscreen_and_maximized_reenables_resize(self):
        w = self.w
        if self.app.platformName() == "windows":
            # State changes can move a test window onto the main display.
            w.setWindowOpacity(0.)
        for action, maximized, fullscreen in (
                (w.showMaximized, True, False), (w.toggle_full_screen, False, True),
                (w.toggle_full_screen, True, False), (w.showNormal, False, False),
                (w.toggle_full_screen, False, True), (w.toggle_full_screen, False, False)):
            action()
            self.settle(30)
            self.assertEqual((w.isMaximized(), w.isFullScreen()), (maximized, fullscreen))
            title, edge = self.caption_point(), QPoint(1, 100)
            if w.width() < w.minimumWidth():
                # The offscreen plugin can maximize to a virtual screen narrower
                # than our 940 px minimum. Test the clear strip above the controls.
                title = QPoint(w.width() // 2, 1)
            self.assertEqual(w.frame_hit(title), HTCLIENT if fullscreen else HTCAPTION)
            self.assertEqual(w.frame_hit(edge), HTCLIENT if maximized or fullscreen else HTLEFT)
            if self.app.platformName() == "windows":
                hwnd = wintypes.HWND(int(w.windowHandle().winId()))
                if not w._use_corner_region:
                    preference = ctypes.c_int()
                    status = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                        hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(preference),
                        ctypes.sizeof(preference))
                    self.assertEqual(status, 0)
                    self.assertEqual(preference.value, DWMWCP_DONOTROUND if maximized or fullscreen
                                     else DWMWCP_ROUND)
                if fullscreen:
                    continue
                style = ctypes.windll.user32.GetWindowLongW(hwnd, -16)
                self.assertTrue(style & 0x40000)  # WS_THICKFRAME
                self.assertEqual(style & 0xc00000, 0xc00000)  # WS_CAPTION

    def assert_windows_hit(self, point, expected, cursor):
        # Verify which HWND actually owns each point before testing WM_NCHITTEST.
        # A message sent directly to the top-level HWND alone misses child overlays.
        api = ctypes.WinDLL("user32")
        api.ChildWindowFromPointEx.argtypes = [wintypes.HWND, wintypes.POINT, wintypes.UINT]
        api.ChildWindowFromPointEx.restype = wintypes.HWND
        api.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        api.SendMessageW.restype = ctypes.c_ssize_t
        handle = int(self.w.windowHandle().winId())
        scale = self.w.devicePixelRatioF()
        pt = wintypes.POINT(round(point.x() * scale), round(point.y() * scale))
        bounds = wintypes.RECT()
        self.assertTrue(api.GetClientRect(wintypes.HWND(handle), ctypes.byref(bounds)))
        self.assertEqual(api.ChildWindowFromPointEx(handle, pt, 7), handle,
                         (point, scale, bounds.right, bounds.bottom))
        self.assertTrue(api.ClientToScreen(wintypes.HWND(handle), ctypes.byref(pt)))
        packed = (pt.x & 0xffff) | ((pt.y & 0xffff) << 16)
        hit = api.SendMessageW(handle, WM_NCHITTEST, 0, packed)
        self.assertEqual(hit, expected, point)
        if cursor:
            api.LoadCursorW.restype = api.GetCursor.restype = wintypes.HANDLE
            previous = api.GetCursor()
            try:
                api.SendMessageW(handle, 0x20, handle, (0x200 << 16) | hit)  # WM_SETCURSOR
                self.assertEqual(api.GetCursor(), api.LoadCursorW(None, cursor), point)
            finally:
                api.SetCursor(wintypes.HANDLE(previous))
        if hit == HTCAPTION or cursor:
            self.w.frame_command = None
            api.SendMessageW(handle, WM_NCLBUTTONDOWN, hit, packed)
            # SC_MOVE | HTCAPTION, or SC_SIZE with the corresponding WMSZ edge.
            command = 0xf012 if hit == HTCAPTION else 0xf001 + hit - HTLEFT
            self.assertEqual(self.w.frame_command, command, point)


class ChromeTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.w = ChordStudioMainWindow()
        self.w.resize(1340, 810)
        self.w.show()
        self.settle()

    def tearDown(self):
        self.w.close()
        super().tearDown()

    def popup(self, combo):
        combo.setFocus()
        QTest.keyClick(combo, Qt.Key_F4)
        self.settle()
        self.assertTrue(combo.menu.isVisible())
        self.assertTrue(combo._open)
        bounds = combo.screen().availableGeometry()
        self.assertTrue(bounds.contains(combo.menu.geometry()), (bounds, combo.menu.geometry()))
        return combo.menu

    def test_search_and_click_lookup_once_in_both_orders(self):
        w = self.w
        self.assertFalse(hasattr(w, "apply_preset_btn"))
        searches = [b for b in w.findChildren(QAbstractButton)
                    if getattr(b, "icon_name", "") == "search" and b.isVisibleTo(w)]
        self.assertEqual(searches, [w.filter_btn])
        spy = QSignalSpy(w.synth.notes_played)
        menu = self.popup(w.root_combo)
        self.assertEqual(menu.model.rowCount(), 12)
        pos = menu.list.visualRect(menu.model.index(0, 0)).center()
        QTest.mouseClick(menu.list.viewport(), Qt.LeftButton, pos=pos)
        self.assertFalse(menu.isVisible())
        self.assertEqual(w.root_combo.currentData(), "C")
        self.assertEqual(len(spy), 0)
        menu = self.popup(w.type_combo)
        self.assertEqual(menu.model.rowCount(), 42)
        QTest.keyClicks(menu.search, "maj7")
        self.assertEqual(menu.model.rowCount(), 3)
        QTest.keyClick(menu.search, Qt.Key_Return)
        self.settle()
        self.assertEqual(w.chord_display_label.text(), "C Maj7")
        self.assertEqual(len(spy), 1)
        w.clear_all_selection()
        menu = self.popup(w.type_combo)
        self.assertEqual(menu.search.text(), "")
        menu.search.setText("小三和弦")
        QTest.keyClick(menu.search, Qt.Key_Return)
        self.assertEqual(w.type_combo.currentData(), "min")
        self.assertEqual(len(spy), 1)
        menu = self.popup(w.root_combo)
        QTest.keyClick(menu.list, Qt.Key_Down)
        QTest.keyClick(menu.list, Qt.Key_Down)
        QTest.keyClick(menu.list, Qt.Key_Enter)
        self.assertEqual(w.root_combo.currentData(), "D")
        self.assertEqual(w._analysis["name"], "D min")
        self.assertEqual(len(spy), 2)

    def test_escape_empty_filter_and_navigation_do_not_clear_workspace(self):
        w = self.w
        w.piano_view.set_active_indices([12, 16, 19, 23])
        state = w._selection_state()
        menu = self.popup(w.type_combo)
        menu.search.setText("unavailable")
        self.assertEqual(menu.model.rowCount(), 0)
        self.assertTrue(menu.empty.isVisible())
        QTest.keyClick(menu.search, Qt.Key_Return)
        self.assertTrue(menu.isVisible())
        QTest.keyClick(menu.search, Qt.Key_Escape)
        self.settle()
        self.assertFalse(menu.isVisible())
        self.assertEqual(w._selection_state(), state)
        self.assertEqual(w.type_combo.currentData(), "Maj7")
        menu = self.popup(w.harmonic_matrix.mode_combo)
        menu.search.setText("minor")
        QTest.keyClick(menu.search, Qt.Key_Down)
        self.assertEqual(menu.list.currentIndex().row(), 1)
        QTest.keyClick(menu.search, Qt.Key_Return)
        self.assertTrue(w.current_scale_mode.startswith("Harmonic Minor"))
        self.assertEqual(w.piano_view.get_active_indices(), list(state[0]))

    def test_every_menu_kind_follows_theme_and_hides(self):
        w = self.w
        w.harmony_panel.add("A", MINOR)
        studio = w.prog_studio
        studio.add_chord(["C", "E", "G"], "C Maj")
        studio.show()
        dialog = AudioSettingsDialog(w.play_settings, w, True)
        dialog.show()
        self.settle()
        for combo in (w.quick_timbre_combo, w.quick_mode_combo, dialog.preset_combo,
                      w.harmony_panel.rows[0].mode_combo, w.harmonic_matrix.depth_combo,
                      studio.flow_widget.blocks[0].beats_combo):
            menu = self.popup(combo)
            self.assertTrue(menu.is_dark)
            self.assertTrue(menu.list.accessibleName())
            self.assertFalse(menu.grab().isNull())
            combo.hidePopup()
            self.assertFalse(combo._open)
            self.assertIsNone(menu.backing)
        dialog.close()
        studio.close()
        w.apply_theme(False)
        for combo in (w.type_combo, w.harmonic_matrix.mode_combo, w.quick_timbre_combo):
            menu = self.popup(combo)
            self.assertFalse(menu.is_dark)
            self.assertFalse(menu.grab().isNull())
            combo.hidePopup()

    def test_advice_and_context_bar_have_transparent_corners_in_both_themes(self):
        w = self.w
        studio = w.prog_studio
        studio.add_chord(["C", "E", "G"], "C Maj")
        block = studio.flow_widget.blocks[0]
        for dark in (True, False):
            w.apply_theme(dark)
            row = w.harmonic_matrix
            QTest.mouseClick(row.blocks[0], Qt.RightButton)
            self.assert_rounded_popup(row.active_advice_popup)
            w.escape_selection()
            self.assertIsNone(row.active_advice_popup)
            studio.show()
            block.show_context_menu(block.rect().center())
            self.assert_rounded_popup(block.context_bar)
            buttons = block.context_bar.findChildren(QAbstractButton)
            self.assertEqual(len(buttons), 5)
            self.assertTrue(all(b.accessibleName() and not b.text() for b in buttons))
            block.context_bar.close()
            studio.close()
            self.settle()

    def assert_rounded_popup(self, popup):
        self.assertTrue(popup.isVisible())
        image = popup.grab().toImage()
        width, height = image.width(), image.height()
        for x in (0, width - 1):
            for y in (0, height - 1):
                self.assertEqual(image.pixelColor(x, y).alpha(), 0)
        self.assertEqual(image.pixelColor(width // 2, height // 2).alpha(), 255)

    def test_caption_hit_areas_and_fullscreen_preserve_music(self):
        w = self.w
        w.piano_view.set_active_indices([12, 16, 19])
        w.harmony_panel.add("A", MINOR)
        state, rows = w._selection_state(), w.harmony_panel.snapshot()
        self.assertEqual(w.frame_hit(QPoint(640, 24)), HTCAPTION)
        self.assertEqual(w.frame_hit(QPoint(440, 164)), HTCLIENT)
        self.assertEqual(w.frame_hit(QPoint(120, 1)), HTTOP)
        self.assertEqual(w.frame_hit(QPoint(2, 400)), HTLEFT)
        self.assertEqual(w.frame_hit(QPoint(1, 1)), HTTOPLEFT)
        self.assertEqual(frame_edge(QPoint(999, 799), 1000, 800, 5), HTBOTTOMRIGHT)
        button = w.caption_buttons.maximize
        self.assertEqual(w.frame_hit(button.mapTo(w, button.rect().center())), HTMAXBUTTON)
        self.assertEqual(w.frame_hit(w.theme_btn.mapTo(w, w.theme_btn.rect().center())), HTCLIENT)
        QTest.keyClick(w, Qt.Key_F11)
        self.settle()
        self.assertTrue(w.isFullScreen())
        self.assertTrue(w.caption_buttons.isHidden())
        self.assertEqual(w.frame_hit(QPoint(1, 1)), HTCLIENT)
        QTest.keyClick(w, Qt.Key_Escape)
        self.settle()
        self.assertFalse(w.isFullScreen())
        self.assertFalse(w.caption_buttons.isHidden())
        self.assertEqual(w._selection_state(), state)
        self.assertEqual(w.harmony_panel.snapshot(), rows)

    def test_all_instruments_and_drop_strip_fit_in_every_density(self):
        w = self.w
        for i in range(4):
            w.harmony_panel.add("F", MAJOR)
        for width, height in [(940, 610), (1024, 672), (1140, 680), (1160, 720), (1280, 768),
                              (1180, 809), (1280, 810), (1366, 830), (1440, 900), (1536, 960),
                              (1920, 1080), (2560, 1400)]:
            w.resize(width, height)
            self.settle(12)
            for widget in (w.toolbar, w.caption_buttons, w.harmony_panel, w.harmony_panel.target,
                           w.harmony_panel.main, w.harmony_panel.scroll, w.piano_view,
                           w.guitar_view, w.guitar_container, w.piano_container, w.instruments_panel):
                parent = widget.parentWidget()
                self.assertTrue(parent.rect().contains(widget.geometry()),
                                (width, height, type(widget), widget.geometry(), parent.rect()))
            self.assertGreaterEqual(w.guitar_view.height(), 144)
            self.assertGreaterEqual(w.piano_view.height(), 98)
