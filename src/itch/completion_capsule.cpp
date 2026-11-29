#include "gig/itch/completion_capsule.hpp"
#include <algorithm>
#include <array>
namespace gig::itch {
namespace {
constexpr std::size_t header=24;
using Magic=std::array<std::byte,8>;
using Encoded=gig::Result<std::pmr::vector<std::byte>>;
constexpr Magic complete_magic{std::byte{'G'},std::byte{'I'},std::byte{'G'},std::byte{'S'},std::byte{'C'},std::byte{'A'},std::byte{'P'},std::byte{'1'}};
constexpr Magic partial_magic{std::byte{'G'},std::byte{'I'},std::byte{'G'},std::byte{'P'},std::byte{'C'},std::byte{'A'},std::byte{'P'},std::byte{'1'}};
std::uint64_t length(std::span<const std::byte> bytes,std::size_t offset)noexcept {
 std::uint64_t out=0;for(std::size_t n=0;n<8;++n)out|=std::uint64_t(std::to_integer<unsigned>(bytes[offset+n]))<<(n*8U);return out;
}
bool fits(std::span<const std::byte> image,std::span<const std::byte> source,std::pmr::memory_resource* resource) noexcept {
 return resource&&image.size()<=completion_capsule_max_bytes-header&&source.size()<=completion_capsule_max_bytes-header-image.size();
}
Encoded pack(const Magic& magic,std::span<const std::byte> image,std::span<const std::byte> source,
             std::pmr::memory_resource* resource) noexcept {
 try {
  std::pmr::vector<std::byte> out(resource);
  out.reserve(header+image.size()+source.size());
  out.insert(out.end(),magic.begin(),magic.end());
  for(const auto size:{image.size(),source.size()})
   for(std::size_t n=0;n<8;++n)out.push_back(static_cast<std::byte>((static_cast<std::uint64_t>(size)>>(n*8U))&255U));
  out.insert(out.end(),image.begin(),image.end());
  out.insert(out.end(),source.begin(),source.end());
  return Encoded::success(std::move(out));
 }catch(const std::bad_alloc&){return Encoded::failure(gig::ErrorCode::resource_exhausted,"completion_capsule.output");}
}
struct Contents {std::span<const std::byte> image,source;};
gig::Result<Contents> unpack(std::span<const std::byte> bytes,const Magic& magic,
    const Sha256Digest& expected,std::size_t minimum_source,std::pmr::memory_resource* resource) noexcept {
 using R=gig::Result<Contents>;
 if(!resource||bytes.size()>completion_capsule_max_bytes)return R::failure(gig::ErrorCode::capacity,"completion_capsule.budget");
 if(sha256(bytes)!=expected)return R::failure(gig::ErrorCode::identity_mismatch,"completion_capsule.digest");
 if(bytes.size()<header||!std::equal(magic.begin(),magic.end(),bytes.begin()))return R::failure(gig::ErrorCode::unsupported,"completion_capsule.version");
 const auto image=length(bytes,8),source=length(bytes,16),remaining=bytes.size()-header;
 if(image<56||image>remaining||source!=remaining-image||source<minimum_source)return R::failure(gig::ErrorCode::malformed,"completion_capsule.lengths");
 const auto offset=static_cast<std::size_t>(image);
 return R::success({bytes.subspan(header,offset),bytes.subspan(header+offset)});
}
gig::Result<PartialSourceCapsuleRecovery> partial_recovery(std::span<const std::byte> image,
    const DurableAdmission& trusted,std::span<const std::byte> source,const SourceRecoveryAdmission& admission,
    std::pmr::memory_resource* resource) noexcept {
 using R=gig::Result<PartialSourceCapsuleRecovery>;
 if(admission.container==RecoveryContainer::binary_file){
  auto recovered=resume_partial_binary_source(image,trusted,source,admission,resource);
  if(!recovered)return R::failure(recovered.error.code,recovered.error.field,recovered.error.index);
  return R::success({std::move(recovered.data->owner),recovered.data->tail});
 }
 auto recovered=resume_partial_gzip_source(image,trusted,source,admission,resource);
 if(!recovered)return R::failure(recovered.error.code,recovered.error.field,recovered.error.index);
 return R::success({std::move(recovered.data->owner),recovered.data->tail});
}
}
gig::Result<std::pmr::vector<std::byte>> encode_completion_capsule(std::span<const std::byte> image,const DurableAdmission&trusted,std::span<const std::byte> source,const SourceRecoveryAdmission&a,std::pmr::memory_resource*r)noexcept {
 if(!fits(image,source,r))return Encoded::failure(gig::ErrorCode::capacity,"completion_capsule.budget");
 // Release the temporary replay owner before allocating capsule bytes.
 {auto completed=resume_complete_source(image,trusted,source,a,r);if(!completed)return Encoded::failure(completed.error.code,completed.error.field);}
 return pack(complete_magic,image,source,r);
}
gig::Result<SyntheticReconstructor> restore_completion_capsule(std::span<const std::byte> bytes,const CompletionCapsuleAdmission&a,std::pmr::memory_resource*r)noexcept {
 const auto contents=unpack(bytes,complete_magic,a.capsule_sha256,2,r);
 if(!contents)return gig::Result<SyntheticReconstructor>::failure(contents.error.code,contents.error.field);
 return resume_complete_source(contents.data->image,a.checkpoint,contents.data->source,a.source,r);
}
gig::Result<std::pmr::vector<std::byte>> encode_partial_source_capsule(std::span<const std::byte> image,
    const DurableAdmission& trusted,std::span<const std::byte> source,const SourceRecoveryAdmission& admission,
    std::pmr::memory_resource* resource) noexcept {
 if(!fits(image,source,resource))return Encoded::failure(gig::ErrorCode::capacity,"partial_capsule.budget");
 {
  const auto admitted=partial_recovery(image,trusted,source,admission,resource);
  if(!admitted)return Encoded::failure(admitted.error.code,admitted.error.field,admitted.error.index);
 }
 return pack(partial_magic,image,source,resource);
}
gig::Result<PartialSourceCapsuleRecovery> restore_partial_source_capsule(std::span<const std::byte> bytes,
    const PartialSourceCapsuleAdmission& admission,std::pmr::memory_resource* resource) noexcept {
 const auto contents=unpack(bytes,partial_magic,admission.capsule_sha256,1,resource);
 if(!contents)return gig::Result<PartialSourceCapsuleRecovery>::failure(contents.error.code,contents.error.field);
 return partial_recovery(contents.data->image,admission.checkpoint,contents.data->source,admission.source,resource);
}
ReconstructionStep PartialSourceCapsuleRecovery::continue_frame(std::span<const std::byte> payload,
    Location location,Provenance provenance) noexcept {
 if(tail_pending&&!std::visit([&](const auto& retained){
  return location==retained.next_location&&matches_partial_frame_prefix(payload,retained.residual_bytes,retained.residual_sha256);
 },tail)){
  ReconstructionStep refused;
  refused.disposition=SourceDisposition::pending_identity_mismatch;
  refused.native_error={gig::ErrorCode::identity_mismatch,"partial_capsule.tail"};
  return refused;
 }
 auto step=owner.process(payload,location,provenance);
 if(step.committed)tail_pending=false;
 return step;
}
}
