"""Capture PCM and simulate the Windows driver without playing real audio."""
from unittest.mock import Mock, patch

import numpy as np

from test_support import DesktopTestCase
from audio_synth import SynthEngine, WaveOutChannel
from sample_bank import INSTRUMENTS, SAMPLE_RATE, SampleBank


class RecordedSoundTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        self.engine = SynthEngine()
        self.addCleanup(self.engine.close)

    def _drain_keyboard(self):
        self.engine.stop_input_notes()
        stream = self.engine._input
        if stream.handle:
            stream.render(SAMPLE_RATE // 200)
            self.assertFalse(stream.render(1).any())

    def test_recordings_are_complete_and_have_quiet_tails(self):
        expected = {"grand": 64, "rhodes": 39, "strings": 16, "nylon": 48}
        for timbre, folder in INSTRUMENTS.items():
            regions = self.engine.bank.regions(timbre)
            self.assertEqual(sum(map(len, regions.values())), expected[folder])
            for key, layers in regions.items():
                for layer in layers:
                    data = self.engine.bank.read(timbre, key, layer)
                    self.assertGreater(len(data), SAMPLE_RATE // 2)
                    self.assertGreater(np.std(data[:SAMPLE_RATE // 2]), .02)
                    self.assertLess(np.max(np.abs(data[-16:])), .001)

    def test_octaves_guitar_frets_and_pitch_of_the_central_register(self):
        for timbre in INSTRUMENTS:
            for index in (-24, 0, 24, 33, 49, 73):
                audio = self.engine.render_chord_wave([index], {"timbre": timbre})
                self.assertTrue(audio.any())
                self.assertLessEqual(abs(int(audio[-1])), 1)
                if index in (24, 33):
                    y = audio[:SAMPLE_RATE] * np.hanning(SAMPLE_RATE)
                    spectrum = np.abs(np.fft.rfft(y))
                    hz = self.engine.pitch_to_frequency(index)
                    partials = [spectrum[round(hz * n * .986):round(hz * n * 1.014)].max()
                                for n in (1, 2, 3)]
                    self.assertGreater(max(partials), .85 * spectrum.max(), (timbre, index))
            low = self.engine.render_chord_wave([0], {"timbre": timbre})
            down = self.engine.render_chord_wave([12], {"timbre": timbre, "octave_shift": -1})
            np.testing.assert_array_equal(low, down)

    def test_three_dynamic_layers_and_chord_headroom(self):
        for instrument in ("Grand Piano", "Electric Piano"):
            velocities = (47, 84, 116)
            audio = [self.engine.render_chord_wave([24], dict(timbre=instrument, velocity=value))
                     for value in velocities]
            levels = [np.std(block) for block in audio]
            self.assertEqual(levels, sorted(levels))
            for a, b in zip(audio, audio[1:]):
                self.assertLess(abs(np.corrcoef(a, b)[0, 1]), .999)
        for timbre in INSTRUMENTS:
            samples = self.engine._mix(range(12, 24), dict(timbre=timbre, velocity=127))
            self.assertLess(np.max(np.abs(samples)), .951)
            self.assertGreater(np.std(samples), .015)

    def test_missing_bank_does_not_claim_a_note_was_played(self):
        self.engine.bank = SampleBank(self.profile)
        errors, notes = [], []
        self.engine.error_occurred.connect(errors.append)
        self.engine.notes_played.connect(notes.append)
        self.engine.play_chord([12, 16, 19], {"mode": "Arpeggio"})
        self.assertIn("采样", errors[0])
        self.assertEqual(notes, [])
        self.assertFalse(self.engine._timer.isActive())
        self.channels.return_value.play_pcm_bytes.assert_not_called()

    def test_local_audio_opens_on_demand_and_reports_device_failure(self):
        api = self._wave_api()
        with patch("audio_synth.winmm", api):
            channel = WaveOutChannel()
            self.engine.channels = [channel]
            api.waveOutOpen.assert_not_called()
            self.engine.play_single_key(12)
            api.waveOutOpen.assert_called_once()
            api.waveOutWrite.assert_called_once()
            channel.close()
            api.waveOutClose.assert_called_once()
            self.assertFalse(channel.is_open)
            errors = []
            self.engine.error_occurred.connect(errors.append)
            api.waveOutOpen.return_value = 5
            self.engine.play_single_key(24)
            self.assertIn("音频输出", errors[0])

    @staticmethod
    def _wave_api():
        api = Mock()
        for operation in ("Open", "PrepareHeader", "Write", "Reset", "UnprepareHeader", "Close"):
            getattr(api, "waveOut" + operation).return_value = 0
        return api

    def test_preview_buffers_remain_owned_until_stopped(self):
        api = self._wave_api()
        with patch("audio_synth.winmm", api):
            channel = WaveOutChannel()
            try:
                self.assertTrue(channel.play_pcm_bytes(b"\x00" * 32))
                self.assertEqual(len(channel._queued), 1)
                api.waveOutUnprepareHeader.assert_not_called()
                channel.stop()
                self.assertFalse(channel._queued)
                api.waveOutUnprepareHeader.assert_called_once()
                api.waveOutWrite.return_value = 5
                self.assertFalse(channel.play_pcm_bytes(b"\x00" * 32))
                self.assertFalse(channel.is_open)
                self.assertFalse(channel._queued)
            finally:
                channel.close()

    def test_keyboard_uses_real_velocity_transposition_and_shared_takes(self):
        notes = []
        self.engine.notes_played.connect(notes.append)
        settings = dict(timbre="Grand Piano", octave_shift=1, velocity=1, volume=1.)
        for velocity, layer in ((47, 0), (84, 1), (116, 2)):
            self._drain_keyboard()
            self.engine.play_input_note(60, velocity, settings)
            take = self.engine._tone("Grand Piano", 36, layer)
            result = self.engine._input.render(22050)
            gain = .72 * (velocity / 127.) ** .7
            np.testing.assert_allclose(result, take[:22050] * gain, atol=1.e-7)
        self.assertEqual(notes, [(24,)] * 3)
        self.assertGreaterEqual(self.engine._tone.cache_info().hits, 3)
        self.channels.return_value.play_pcm_bytes.assert_not_called()
        for pitch, shift, actual in ((0, -2, 0), (127, 2, 127)):
            self._drain_keyboard()
            self.engine.play_input_note(pitch, 80, dict(settings, octave_shift=shift))
            take = self.engine._tone("Grand Piano", actual - 36, 1)
            np.testing.assert_allclose(self.engine._input.render(480), take[:480] * .72 * (80/127.)**.7, atol=1.e-7)
        for invalid in (-1, 128):
            self.engine.play_input_note(invalid, 80, settings)
        self.assertEqual(notes[-2:], [(-36,), (91,)])

    def test_keyboard_volume_dynamics_and_natural_release(self):
        stream = self.engine._input
        levels = []
        for velocity, volume in ((127, 1.), (127, .25), (32, 1.)):
            self._drain_keyboard()
            self.engine.play_input_note(69, velocity, dict(timbre="Pure Sine", volume=volume))
            stream.render(1500)
            levels.append(stream.render(11025).std())
        self.assertAlmostEqual(levels[1] / levels[0], .25, places=3)
        self.assertAlmostEqual(levels[2] / levels[0], (32 / 127.) ** .7, places=3)
        self.engine.release_input_note(69)
        tail = np.array_split(stream.render(8820), 4)
        self.assertGreater(tail[0].std(), .65 * levels[-1])
        self.assertGreater(tail[1].std(), tail[2].std())
        self.assertFalse(tail[3].any())
        self.assertTrue(self.engine._idle_audio.isActive())
        self.engine._idle_audio.timeout.emit()
        self.assertIsNone(stream.handle)

    def test_single_note_is_sample_exact_across_irregular_device_requests(self):
        # Exercise the compiled callback in offline mode at arbitrary split points.
        stream = self.engine._input
        for timbre in (*INSTRUMENTS, "Pure Sine"):
            for pitch in (60, 61, 69):
                self._drain_keyboard()
                self.engine.play_input_note(pitch, 84, dict(timbre=timbre, volume=.85))
                sizes = [127, 512, 441, 882, 64, 251, 601] * 15
                pcm = np.concatenate([stream.render(n) for n in sizes])
                original = self.engine._tone(timbre, pitch - 36, 1)
                expected = original[:sum(sizes)] * (.72 * .85 * (84/127.) ** .7)
                if expected.shape[1] == 1:
                    expected = expected.repeat(2, axis=1)
                np.testing.assert_allclose(pcm, expected, atol=1.e-7, err_msg=(timbre, pitch))

    def test_live_keyboard_sustains_without_changing_cached_samples(self):
        stream = self.engine._input
        for timbre in (*INSTRUMENTS, "Pure Sine"):
            self._drain_keyboard()
            take = self.engine._tone(timbre, 24, 1)
            before = take.copy()
            self.engine.play_input_note(60, 80, dict(timbre=timbre, duration_ms=20))
            held = stream.render(round(1.85 * SAMPLE_RATE))
            self.assertGreater(held[-4410:].std(), .00015, timbre)
            if timbre in ("Synth Pad", "Pure Sine"):
                self.assertGreater(stream.render(4 * SAMPLE_RATE)[-4410:].std(), .00075)
            else:
                self.assertFalse(stream.render(3 * SAMPLE_RATE)[-4410:].any())
            np.testing.assert_array_equal(take, before)

    def test_mute_and_retrigger_shorten_a_release_without_a_gain_jump(self):
        stream = self.engine._input
        # A constant take makes every gain discontinuity visible in the PCM.
        take = np.full((SAMPLE_RATE, 1), .5, dtype=np.float32)
        for action, milliseconds in (("mute", 5), ("retrigger", 20)):
            self._drain_keyboard()
            self.assertTrue(stream.start(60, take, 1.))
            stream.release(60)
            prior = stream.render(SAMPLE_RATE * 75 // 1000)[-1, 0]
            if action == "mute":
                stream.stop()
            else:
                self.assertTrue(stream.start(60, take, 0.))
            frames = SAMPLE_RATE * milliseconds // 1000
            tail = stream.render(frames + 1)[:, 0]
            self.assertAlmostEqual(prior, .25, places=3)
            self.assertAlmostEqual(tail[0], prior, places=3)
            self.assertTrue((np.diff(tail) <= 0).all())
            self.assertLess(np.max(np.abs(np.diff(tail))), .002)
            self.assertEqual(tail[-1], 0.)

    def test_retrigger_polyphony_mute_and_preview_are_independent(self):
        stream = self.engine._input
        self.engine.play_chord([12, 16, 19], dict(mode="Arpeggio", speed=.5))
        pending = list(self.engine._pending)
        for pitch in (60, 64, 67):
            self.engine.play_input_note(pitch, 90, {})
        stream.render(11025)
        self.engine.play_input_note(60, 48, {})
        self.engine.play_input_note(64, 0, {})
        self.engine.release_input_note(64)
        self.assertEqual(self.engine._input_pitches, {60, 67})
        self.assertTrue(stream.render(8820).any())
        self._drain_keyboard()
        self.assertFalse(stream.render(500).any())
        self.assertEqual(list(self.engine._pending), pending)
        self.assertTrue(self.engine._timer.isActive())
        self.channels.return_value.stop.assert_not_called()
        self.engine.play_input_note(60, 88, {})
        self.engine.play_single_key(40, dict(timbre="Nylon Guitar"))
        self.assertTrue(stream.render(2500).any())
        for pitch in range(90):
            self.engine.play_input_note(pitch, 127, dict(timbre="Pure Sine"))
        block = stream.render(4410)
        self.assertTrue(np.isfinite(block).all())
        self.assertLess(np.abs(block).max(), .98)
        self.engine.play_input_note(60, 42, dict(volume=0))
        self.assertFalse(stream.render(2048)[SAMPLE_RATE // 200:].any())
        self.engine.stop()
        self.assertFalse(self.engine._timer.isActive())

    def test_keyboard_failure_makes_no_false_playback_claim(self):
        errors, notes = [], []
        self.engine.error_occurred.connect(errors.append)
        self.engine.notes_played.connect(notes.append)
        with patch.object(self.engine._input, "open", return_value=False) as open_device:
            self.engine.play_input_note(60, 100, {})
            open_device.assert_called_once_with()
        self.assertIn("音频输出", errors[-1])
        self.engine.bank = SampleBank(self.profile)
        self.engine.play_input_note(62, 107, {})
        self.assertIn("采样", errors[-1])
        self.assertFalse(notes)

    def test_keyboard_native_backend_reopens_after_device_failure(self):
        stream = self.engine._input
        self.assertTrue(stream.open())
        with patch.object(stream, "start", side_effect=(False, True)) as start:
            self.engine.play_input_note(60, 88, {})
            self.assertEqual(start.call_count, 2)
            self.assertIn(60, self.engine._input_pitches)
        self.engine.close()
        self.engine.play_input_note(60, 80, {})
        self.assertIsNone(stream.handle)
        self.assertFalse(self.engine._idle_audio.isActive())
