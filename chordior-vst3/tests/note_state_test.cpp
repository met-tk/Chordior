#include "../src/note_state.h"

#include <array>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <limits>

namespace {

using chordior::NoteState;
using Bytes = std::array<std::uint8_t, 128>;

struct Expected {
    int pitch, velocity, flags;
};

void check(const NoteState& state, std::initializer_list<Expected> notes, int line) {
    Bytes velocity, flags, expectedVelocity{}, expectedFlags{};
    velocity.fill(255);
    flags.fill(255);
    state.snapshot(velocity.data(), flags.data());
    for (const auto& item : notes) {
        expectedVelocity[item.pitch] = static_cast<std::uint8_t>(item.velocity);
        expectedFlags[item.pitch] = static_cast<std::uint8_t>(item.flags);
    }
    for (int pitch = 0; pitch < 128; ++pitch) {
        if (velocity[pitch] == expectedVelocity[pitch] && flags[pitch] == expectedFlags[pitch])
            continue;
        std::fprintf(stderr, "line %d pitch %d: got %d/%d, expected %d/%d\n",
                     line, pitch, velocity[pitch], flags[pitch],
                     expectedVelocity[pitch], expectedFlags[pitch]);
        std::exit(1);
    }
}

#define EXPECT_NOTES(...) check(state, {__VA_ARGS__}, __LINE__)

void boundaries() {
    NoteState state;
    EXPECT_NOTES();
    state.noteOn(-1, 60, 1, 1.f, true);
    state.noteOn(16, 60, 1, 1.f, true);
    state.noteOn(0, -1, 1, 1.f, true);
    state.noteOn(0, 128, 1, 1.f, true);
    state.noteOn(0, 65, 1, std::numeric_limits<float>::quiet_NaN(), true);
    state.noteOn(0, 64, 1, -.1f, true);
    state.sustain(-1, true);
    state.allOff(16);
    state.noteOff(0, 128, 1, false);
    EXPECT_NOTES();
    state.noteOn(0, 0, 1, .0001f, true);
    state.noteOn(15, 127, 1, 1.2f, false);
    EXPECT_NOTES({0, 1, 5}, {127, 127, 9});
    state.noteOn(0, 0, 1, 0.f, true);
    state.noteOff(15, 127, 1, false);
    EXPECT_NOTES();
}

void identifiedOverlaps() {
    NoteState state;
    state.noteOn(1, 60, 8, 1.f, true);
    state.noteOn(1, 60, 9, .5f, false);
    state.noteOn(1, 60, 8, .75f, true);
    EXPECT_NOTES({60, 95, 13});
    state.noteOff(1, 60, 99, true);
    state.noteOff(0, 60, 8, true);
    EXPECT_NOTES({60, 95, 13});
    state.noteOff(1, 60, 8, false);
    state.noteOff(1, 60, 8, false);
    EXPECT_NOTES({60, 64, 9});
    state.noteOff(1, 60, -1, false);
    EXPECT_NOTES();
}

void anonymousOverlaps() {
    NoteState state;
    state.noteOn(0, 64, -1, 1.f, false);
    state.noteOn(0, 64, -1, .5f, true);
    state.noteOn(0, 64, -1, .25f, false);
    EXPECT_NOTES({64, 127, 13});
    state.noteOff(0, 64, -1, true);
    EXPECT_NOTES({64, 127, 9});
    state.noteOff(0, 64, -1, false);
    EXPECT_NOTES({64, 32, 9});
    state.noteOff(0, 64, -1, true);
    EXPECT_NOTES();
}

void pedalAndChannels() {
    NoteState state;
    state.sustain(0, true);
    state.noteOn(0, 60, 10, 1.f, true);
    state.noteOn(1, 60, 10, .5f, false);
    state.noteOn(1, 67, -1, .75f, true);
    state.noteOff(0, 60, 10, true);
    state.noteOff(1, 67, -1, true);
    EXPECT_NOTES({60, 127, 15});
    state.sustain(0, false);
    EXPECT_NOTES({60, 64, 9});
    state.sustain(1, true);
    state.noteOff(1, 60, 10, false);
    state.sustain(1, true);
    EXPECT_NOTES({60, 64, 10});
    state.noteOn(1, 60, 11, 1.f, true);
    state.noteOn(2, 72, 11, .5f, false);
    EXPECT_NOTES({60, 127, 15}, {72, 64, 9});
    state.allOff(1);
    EXPECT_NOTES({72, 64, 9});
    state.noteOn(1, 60, 22, 1.f, true);
    state.noteOff(1, 60, 22, true);
    EXPECT_NOTES({72, 64, 9});
}

void clearDuringPerformance() {
    NoteState state;
    state.sustain(3, true);
    state.noteOn(3, 60, 1, 1.f, true);
    state.noteOff(3, 60, 1, true);
    state.noteOn(3, 64, 2, 1.f, true);
    state.noteOn(8, 69, -1, .5f, false);
    state.clearVoices();
    EXPECT_NOTES();
    state.noteOn(3, 64, 3, .5f, true);
    state.noteOff(3, 64, 2, true);
    state.noteOff(8, 69, -1, false);
    EXPECT_NOTES({64, 64, 5});
    state.noteOff(3, 64, 3, true);
    EXPECT_NOTES({64, 64, 6});
    state.sustain(3, false);
    EXPECT_NOTES();
}

void longPedalAndTransportReset() {
    NoteState state;
    state.noteOn(3, 36, -1, .5f, false);
    state.sustain(2, true);
    for (int i = 0; i < 10000; ++i) {
        state.noteOn(2, 72, i, 1.f, (i & 1) != 0);
        state.noteOff(2, 72, i, false);
    }
    EXPECT_NOTES({36, 64, 9}, {72, 127, 14});
    state.reset();
    EXPECT_NOTES();
    state.noteOn(2, 72, -1, 1.f, true);
    state.noteOff(2, 72, -1, true);
    EXPECT_NOTES();
    for (int i = 0; i < 5000; ++i) state.noteOn(2, 60, i, .5f, false);
    for (int i = 0; i < 5000; ++i) state.noteOff(2, 60, i, false);
    EXPECT_NOTES();
}
} // namespace

int main() {
    boundaries();
    identifiedOverlaps();
    anonymousOverlaps();
    pedalAndChannels();
    clearDuringPerformance();
    longPedalAndTransportReset();
    std::puts("NoteState: all checks passed");
}
