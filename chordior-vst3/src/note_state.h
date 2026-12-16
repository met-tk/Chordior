#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace chordior {

// Owned by the processor thread. Only the two 128-byte snapshots cross over
// to the editor. All storage is fixed, including overlaps without a note ID.
class NoteState {
public:
    enum Flag : std::uint8_t { Held = 1, Sustained = 2, Live = 4, Playback = 8 };

    // Clear is local to the monitor. Keep the actual pedal position for
    // subsequent strikes even if the player has not lifted it yet.
    void clearVoices() noexcept {
        count_ = 0;
        tails_.fill({});
    }
    void reset() noexcept {
        clearVoices();
        pedal_.fill(false);
    }

    void noteOn(int channel, int pitch, int noteId, float velocity, bool live) noexcept {
        if (!valid(channel, pitch) || !(velocity >= 0.f)) return;
        if (velocity == 0.f) {
            noteOff(channel, pitch, noteId, live);
            return;
        }
        const int value = velocity >= 1.f ? 127 : static_cast<int>(velocity * 127.f + .5f);
        const Voice voice{noteId, static_cast<std::uint8_t>(channel),
                          static_cast<std::uint8_t>(pitch),
                          static_cast<std::uint8_t>(value > 0 ? value : 1),
                          live ? Live : Playback};
        if (noteId != -1) {
            for (int i = 0; i < count_; ++i) {
                const auto& v = held_[i];
                if (v.channel == channel && v.pitch == pitch && v.id == noteId) {
                    held_[i] = voice; // Duplicate/retrigger on a known voice.
                    return;
                }
            }
        }
        // In a malformed stream without any note-offs, retain recent notes.
        if (count_ == capacity) remove(0);
        held_[count_++] = voice;
    }

    void noteOff(int channel, int pitch, int noteId, bool live) noexcept {
        if (!valid(channel, pitch)) return;
        const auto source = live ? Live : Playback;
        int match = -1;
        for (int i = 0; i < count_; ++i) {
            const auto& v = held_[i];
            if (v.channel != channel || v.pitch != pitch) continue;
            // A known ID wins even if a host omitted kIsLive on the release.
            // Never let a stale ID cut off an unrelated identified voice.
            if (noteId != -1 && v.id != -1) {
                if (v.id != noteId) continue;
                match = i;
                break;
            }
            // Without matched IDs use FIFO, preferring the same source.
            if (match == -1 || (held_[match].source != source && v.source == source))
                match = i;
        }
        if (match == -1) return;
        if (pedal_[channel]) {
            const auto& v = held_[match];
            // Sustained strikes share a release point. Collapse them so a long
            // pedal trill never consumes the slots reserved for pressed keys.
            auto& tail = tails_[channel][pitch];
            merge(tail.velocity, tail.flags, v.velocity, v.source | Sustained);
        }
        remove(match);
    }

    void sustain(int channel, bool down) noexcept {
        if (!validChannel(channel) || pedal_[channel] == down) return;
        pedal_[channel] = down;
        if (!down) tails_[channel].fill({});
    }

    void allOff(int channel) noexcept {
        if (!validChannel(channel)) return;
        sustain(channel, false);
        int kept = 0;
        for (int i = 0; i < count_; ++i)
            if (held_[i].channel != channel) held_[kept++] = held_[i];
        count_ = kept;
    }

    void snapshot(std::uint8_t* velocity, std::uint8_t* flags) const noexcept {
        std::fill_n(velocity, 128, std::uint8_t{});
        std::fill_n(flags, 128, std::uint8_t{});
        for (int i = 0; i < count_; ++i) {
            const auto& v = held_[i];
            merge(velocity[v.pitch], flags[v.pitch], v.velocity, v.source | Held);
        }
        for (int ch = 0; ch < 16; ++ch) {
            if (!pedal_[ch]) continue;
            for (int pitch = 0; pitch < 128; ++pitch) {
                const auto& tail = tails_[ch][pitch];
                merge(velocity[pitch], flags[pitch], tail.velocity, tail.flags);
            }
        }
    }

private:
    struct Voice {
        int id;
        std::uint8_t channel, pitch, velocity, source;
    };
    struct Tail {
        std::uint8_t velocity, flags;
    };
    static constexpr int capacity = 4096;
    std::array<Voice, capacity> held_{};
    std::array<std::array<Tail, 128>, 16> tails_{};
    std::array<bool, 16> pedal_{};
    int count_ = 0;

    static bool validChannel(int channel) noexcept { return channel >= 0 && channel < 16; }
    static bool valid(int channel, int pitch) noexcept {
        return validChannel(channel) && pitch >= 0 && pitch < 128;
    }
    static void merge(std::uint8_t& velocity, std::uint8_t& flags,
                      std::uint8_t value, int bits) noexcept {
        if (value > velocity) velocity = value;
        flags |= static_cast<std::uint8_t>(bits);
    }
    void remove(int index) noexcept {
        --count_;
        for (int i = index; i < count_; ++i) held_[i] = held_[i + 1];
    }
};

} // namespace chordior
