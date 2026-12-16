#include "public.sdk/source/vst/vstsinglecomponenteffect.h"
#include "public.sdk/source/main/pluginfactory.h"
#include "pluginterfaces/base/ibstream.h"
#include "pluginterfaces/base/ustring.h"
#include "pluginterfaces/vst/ivstevents.h"
#include "pluginterfaces/vst/ivstmidicontrollers.h"
#include "pluginterfaces/vst/ivstparameterchanges.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "note_state.h"
#include "session.h"
#include <cstdio>

using namespace Steinberg;
using namespace Steinberg::Vst;

namespace chordior {
IPlugView* createEditor(std::shared_ptr<Session>, EditController*);
constexpr ParamID midiBase = 1024;
constexpr int controls[] = {64, 120, 121, 123};
constexpr int queueCount = 16 * 4;

struct Control {
    IParamValueQueue* queue{};
    int id{}, index{}, offset{};
    double value{};
    bool next() {
        return index < queue->getPointCount() &&
               queue->getPoint(index++, offset, value) == kResultOk;
    }
};

class Monitor final : public SingleComponentEffect, public IMidiMapping {
    std::shared_ptr<Session> session;
    NoteState notes;
    std::array<uint8_t, 128> attacks{}, attackLevels{}, attackFlags{};
    bool playing = false;
    TSamples previous = 0, expected = 0;
    LONG cleared = 0;

    template<class Sample>
    static void silence(AudioBusBuffers& out, Sample** channels, int32 frames) noexcept {
        out.silenceFlags = 0;
        for (int32 c = 0; c < out.numChannels && c < 64; ++c) {
            out.silenceFlags |= uint64(1) << c;
            if (channels && channels[c] && frames > 0)
                std::fill_n(channels[c], frames, Sample{});
        }
    }

    void publish() noexcept {
        if (!session || !session->wire) return;
        auto& w = *session->wire;
        InterlockedIncrement(&w.notes);
        notes.snapshot(w.velocity, w.flags);
        w.playing = playing;
        std::memcpy(w.attacks, attacks.data(), 128);
        std::memcpy(w.attackLevels, attackLevels.data(), 128);
        std::memcpy(w.attackFlags, attackFlags.data(), 128);
        w.clearApplied = cleared;
        InterlockedIncrement(&w.notes);
    }
    void clear() noexcept {
        notes.reset();
        playing = false;
        publish();
    }
    void apply(const Control& point) noexcept {
        const int channel = point.id % 16;
        switch (controls[point.id / 16]) {
            case 64: notes.sustain(channel, point.value >= .5); break;
            case 121: notes.sustain(channel, false); break;
            default: notes.allOff(channel); break;
        }
    }
    void accept(const Event& e) noexcept {
        if (e.busIndex != 0) return;
        const bool live = (e.flags & Event::kIsLive) != 0;
        if (e.type == Event::kNoteOnEvent) {
            const auto& n = e.noteOn;
            if (n.channel < 0 || n.channel >= 16 || n.pitch < 0 || n.pitch >= 128) return;
            if (n.velocity > 0.f) {
                ++attacks[n.pitch];
                attackLevels[n.pitch] = uint8_t(std::clamp(int((std::min)(1.f, n.velocity) * 127 + .5f), 1, 127));
                attackFlags[n.pitch] = NoteState::Held | (live ? NoteState::Live : NoteState::Playback);
            }
            notes.noteOn(n.channel, n.pitch, n.noteId, n.velocity, live);
        } else if (e.type == Event::kNoteOffEvent) {
            const auto& n = e.noteOff;
            notes.noteOff(n.channel, n.pitch, n.noteId, live);
        }
    }

public:
    static FUnknown* create(void*) { return static_cast<IAudioProcessor*>(new Monitor); }
    tresult PLUGIN_API queryInterface(const TUID _iid, void** obj) override {
        DEF_INTERFACE(IMidiMapping)
        return SingleComponentEffect::queryInterface(_iid, obj);
    }
    REFCOUNT_METHODS(SingleComponentEffect)

    tresult PLUGIN_API initialize(FUnknown* context) override {
        const auto result = SingleComponentEffect::initialize(context);
        if (result != kResultOk) return result;
        session = std::make_shared<Session>();
        if (!session->wire) return kResultFalse;
        addEventInput(STR16("MIDI"), 16);
        addAudioOutput(STR16("Silent"), SpeakerArr::kStereo);
        processContextRequirements.needTransportState();
        for (int i = 0; i < queueCount; ++i) {
            char ascii[48];
            std::snprintf(ascii, sizeof(ascii), "Ch %02d CC %d", i % 16 + 1, controls[i / 16]);
            String128 title{};
            UString(title, 128).fromAscii(ascii);
            parameters.addParameter(title, nullptr, 0, 0., ParameterInfo::kCanAutomate, midiBase + i);
        }
        return kResultOk;
    }
    tresult PLUGIN_API getMidiControllerAssignment(int32 bus, int16 channel,
                                                   CtrlNumber cc, ParamID& id) override {
        if (bus == 0 && channel >= 0 && channel < 16) {
            for (int i = 0; i < 4; ++i) if (cc == controls[i]) {
                id = midiBase + i * 16 + channel;
                return kResultTrue;
            }
        }
        return kResultFalse;
    }
    tresult PLUGIN_API setActive(TBool active) override {
        if (!active) clear();
        return kResultOk;
    }
    tresult PLUGIN_API setProcessing(TBool state) override {
        if (!state) clear();
        return kResultOk;
    }
    tresult PLUGIN_API canProcessSampleSize(int32 size) override {
        return size == kSample32 || size == kSample64 ? kResultTrue : kResultFalse;
    }
    tresult PLUGIN_API setBusArrangements(SpeakerArrangement*, int32 ni,
                                          SpeakerArrangement* out, int32 no) override {
        return ni == 0 && no == 1 && out && *out == SpeakerArr::kStereo ? kResultTrue : kResultFalse;
    }
    tresult PLUGIN_API process(ProcessData& d) override {
        // Keep the stack's audio mix unchanged, even with a dirty output buffer.
        if (d.outputs && d.numOutputs > 0) {
            auto& out = d.outputs[0];
            if (d.symbolicSampleSize == kSample64) silence(out, out.channelBuffers64, d.numSamples);
            else silence(out, out.channelBuffers32, d.numSamples);
        }
        bool changed = false;
        // Only the audio thread mutates notes. Discard old voices before
        // consuming new strikes, without sending note-offs to the DAW.
        if (session && session->wire) {
            const LONG request = session->wire->clearRequest;
            if (request != cleared) {
                cleared = request;
                notes.clearVoices();
                attacks.fill(0);
                changed = true;
            }
        }
        if (d.processContext && d.numSamples > 0) {
            const auto position = d.processContext->projectTimeSamples;
            const bool now = (d.processContext->state & ProcessContext::kPlaying) != 0;
            if (playing && (!now || (position != expected && position != previous))) {
                notes.reset(); // stop, loop wrap or seek; host chase events follow
                changed = true;
            }
            changed |= playing != now;
            playing = now;
            previous = position;
            expected = position + d.numSamples;
        }
        // VST3 delivers CCs as parameter queues. Merge their sample offsets with
        // the note list, including multiple pedal changes in the same block.
        Control points[queueCount];
        int count = 0;
        auto* parameters = d.inputParameterChanges;
        if (parameters) for (int i = 0; i < parameters->getParameterCount() && count < queueCount; ++i) {
            auto* q = parameters->getParameterData(i);
            if (!q || q->getParameterId() - midiBase >= ParamID(queueCount)) continue;
            points[count] = {q, int(q->getParameterId() - midiBase)};
            if (points[count].next()) ++count;
        }
        auto flush = [&](int limit) {
            while (count) {
                int first = 0;
                for (int i = 1; i < count; ++i)
                    if (points[i].offset < points[first].offset) first = i;
                if (points[first].offset > limit) break;
                apply(points[first]);
                changed = true;
                if (!points[first].next()) points[first] = points[--count];
            }
        };
        if (d.inputEvents) {
            const auto n = d.inputEvents->getEventCount();
            for (int i = 0; i < n; ++i) {
                Event event{};
                if (d.inputEvents->getEvent(i, event) != kResultOk) continue;
                flush(event.sampleOffset);
                accept(event);
                changed = true;
            }
        }
        flush(INT_MAX);
        if (changed) publish();
        return kResultOk;
    }

    IPlugView* PLUGIN_API createView(FIDString name) override {
        return session && name && std::strcmp(name, ViewType::kEditor) == 0
            ? createEditor(session, this) : nullptr;
    }
    tresult PLUGIN_API getState(IBStream* stream) override {
        if (!session || !stream) return kInvalidArgument;
        auto raw = session->save();
        uint32_t header[] = {0x314d4843u, uint32_t(session->width), uint32_t(session->height),
                             uint32_t(raw.size())};
        int32 written{};
        if (stream->write(header, sizeof(header), &written) != kResultOk ||
            written != sizeof(header)) return kResultFalse;
        if (!raw.empty() && (stream->write(raw.data(), int32(raw.size()), &written) != kResultOk ||
                             written != int32(raw.size()))) return kResultFalse;
        return kResultOk;
    }
    tresult PLUGIN_API setState(IBStream* stream) override {
        if (!session || !stream) return kInvalidArgument;
        uint32_t header[4]{};
        int32 got{};
        if (stream->read(header, sizeof(header), &got) != kResultOk || got != sizeof(header) ||
            header[0] != 0x314d4843u || header[3] > stateLimit) return kResultFalse;
        std::vector<char> raw(header[3]);
        if (!raw.empty() && (stream->read(raw.data(), int32(raw.size()), &got) != kResultOk ||
                             got != int32(raw.size()))) return kResultFalse;
        session->width = std::clamp(header[1], 940u, 6144u);
        session->height = std::clamp(header[2], 610u, 4096u);
        session->load(raw);
        return kResultOk;
    }
};
} // namespace chordior

BEGIN_FACTORY("Chordior", "", "", PFactoryInfo::kUnicode)
    DEF_CLASS2(INLINE_UID(0x49E71FB2, 0xBB7640C6, 0xBC88A245, 0xA210BE72),
               PClassInfo::kManyInstances, kVstAudioEffectClass, "Chordior Monitor",
               0, "Instrument|Tools", CHORDIOR_VERSION, kVstVersionString, chordior::Monitor::create)
END_FACTORY
