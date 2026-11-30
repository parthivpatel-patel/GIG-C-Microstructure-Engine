#pragma once
#include "gig/itch/source_recovery.hpp"
#include <variant>
namespace gig::itch {
// Separate replay capsule;not a changed durable v1 image or opaque terminal state.
// Layout:GIGSCAP1 (8bytes),u64le image length,u64le source length,original image,source.
// Independent admission authenticates both embedded originals and this entire capsule.
inline constexpr std::size_t completion_capsule_max_bytes=32U*1024U*1024U;
struct CompletionCapsuleAdmission {
    Sha256Digest capsule_sha256;
    DurableAdmission checkpoint;
    SourceRecoveryAdmission source;
};
gig::Result<std::pmr::vector<std::byte>> encode_completion_capsule(
    std::span<const std::byte> checkpoint,const DurableAdmission&,
    std::span<const std::byte> source,const SourceRecoveryAdmission&,
    std::pmr::memory_resource* =std::pmr::get_default_resource()) noexcept;
gig::Result<SyntheticReconstructor> restore_completion_capsule(
    std::span<const std::byte>,const CompletionCapsuleAdmission&,
    std::pmr::memory_resource* =std::pmr::get_default_resource()) noexcept;
// Partial recovery replays original bytes to a committed prefix with an
// unfinished BinaryFile frame. GIGPCAP1 has the same length framing as the
// completion capsule, but admission cannot substitute one kind for the other.
using PartialSourceTail = std::variant<PartialBinaryTail,PartialGzipTail>;
struct PartialSourceCapsuleAdmission {
    Sha256Digest capsule_sha256;
    DurableAdmission checkpoint;
    SourceRecoveryAdmission source;
};
struct PartialSourceCapsuleRecovery {
    SyntheticReconstructor owner;
    PartialSourceTail tail;
    bool tail_pending{true};
    ReconstructionStep continue_frame(std::span<const std::byte>,Location,Provenance={}) noexcept;
};
gig::Result<std::pmr::vector<std::byte>> encode_partial_source_capsule(
    std::span<const std::byte> checkpoint,const DurableAdmission&,
    std::span<const std::byte> source,const SourceRecoveryAdmission&,
    std::pmr::memory_resource* =std::pmr::get_default_resource()) noexcept;
gig::Result<PartialSourceCapsuleRecovery> restore_partial_source_capsule(
    std::span<const std::byte>,const PartialSourceCapsuleAdmission&,
    std::pmr::memory_resource* =std::pmr::get_default_resource()) noexcept;
}
