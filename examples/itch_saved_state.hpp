#pragma once

#include "gig/itch/sha256.hpp"
#include <algorithm>
#include <array>
#include <istream>
#include <ostream>
#include <type_traits>

namespace gig::itch::offline {
// The checkpoint pin is retained separately by the caller. Hash the same bytes
// that are parsed so a second read of mutable storage cannot change admission.
class SavedState {
    Sha256 hash_;
    std::istream* input_{};
    std::ostream* output_{};
public:
    explicit SavedState(std::istream& input): input_(&input) {}
    explicit SavedState(std::ostream& output): output_(&output) {}
    bool bytes(std::span<char> data) {
        if (input_ && !input_->read(data.data(), static_cast<std::streamsize>(data.size()))) return false;
        if (output_ && !output_->write(data.data(), static_cast<std::streamsize>(data.size()))) return false;
        return hash_.update(std::as_bytes(data));
    }
    template<class T> bool integer(T& value) {
        static_assert(std::is_unsigned_v<T>);
        std::array<char, sizeof(T)> data{};
        if (output_) {
            for (std::size_t i = 0; i < data.size(); ++i)
                data[data.size()-1-i] = static_cast<char>((static_cast<std::uint64_t>(value) >> (8*i)) & 255U);
        }
        if (!bytes(data)) return false;
        if (input_) {
            value = 0;
            for (const auto byte : data)
                value = static_cast<T>((static_cast<std::uint64_t>(value) << 8) | static_cast<unsigned char>(byte));
        }
        return true;
    }
    bool literal(std::string_view value) {
        if (value.size() > 64) return false;
        std::array<char,64> field{};
        std::copy(value.begin(), value.end(), field.begin());
        return bytes(std::span{field}.first(value.size())) &&
            std::equal(value.begin(), value.end(), field.begin());
    }
    auto digest() const noexcept { return hex_digest(hash_.finish()); }
};
}
