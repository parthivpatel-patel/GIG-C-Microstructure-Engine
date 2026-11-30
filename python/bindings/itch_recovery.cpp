#include "wire.hpp"
#include <algorithm>
#include "gig/itch/durable_checkpoint.hpp"
#include "gig/itch/source_recovery.hpp"
#include "gig/itch/completion_capsule.hpp"
#include "gig/itch/input_adapter.hpp"
#include "gig/memory/tracked_resource.hpp"
namespace gig::python {
namespace {
std::span<const std::byte> blob(py::handle h,std::size_t limit){
 if(!PyBytes_CheckExact(h.ptr()))bad(ErrorCode::malformed,"itch.bytes_required");
 const auto n=PyBytes_GET_SIZE(h.ptr());if(n<0||static_cast<std::size_t>(n)>limit)bad(ErrorCode::capacity,"itch.byte_budget");
 return {reinterpret_cast<const std::byte*>(PyBytes_AS_STRING(h.ptr())),static_cast<std::size_t>(n)};
}
itch::Sha256Digest digest(py::handle h){auto s=text(h,64);if(s.size()!=64)bad(ErrorCode::malformed,"itch.digest");itch::Sha256Digest out{};
 const auto nibble=[](char c){return c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:-1;};
 for(std::size_t n=0;n<32;++n){auto a=nibble(s[n*2]),b=nibble(s[n*2+1]);if(a<0||b<0)bad(ErrorCode::malformed,"itch.digest");out[n]=static_cast<std::byte>(a*16+b);}return out;
}
itch::SourceIdentity capture_id(py::handle h){auto v=itch::SourceIdentity::make(text(h,128));if(!v)bad(ErrorCode::malformed,"itch.capture_identity");return *v.data;}

py::dict inspect_observed_binary(py::handle payload,py::handle metadata) {
 const auto raw=blob(payload,32U*1024U*1024U);
 const auto manifest=object(metadata,{"source","session","provider","dataset","acquisition",
    "permission_reference","redistribution_reference","initial_state_reference","session_date",
    "source_sha256","first_frame","first_ordinal","known_gaps","initial_claim","profile","complete_input"});
 auto* copied=PyDict_Copy(manifest.ptr());
 if(!copied)throw py::error_already_set();
 auto sealed_manifest=py::reinterpret_steal<py::dict>(copied);
 const auto hash=digest(manifest["source_sha256"]);
 const auto source=capture_id(manifest["source"]);
 const auto start=read<std::uint64_t>(manifest["first_frame"]);
 const auto ordinal=read<std::uint64_t>(manifest["first_ordinal"]);
 const auto claim=read<unsigned>(manifest["initial_claim"]);
 const auto profile=read<unsigned>(manifest["profile"]);
 const auto complete=read<bool>(manifest["complete_input"]);
 if(claim>static_cast<unsigned>(itch::InitialClaim::incomplete)||
    profile>static_cast<unsigned>(itch::DecodeProfile::retained_2023_auctions_v4))
  bad(ErrorCode::unsupported,"itch.observed_profile");
 if(raw.empty()||start>UINT64_MAX-std::max(std::size_t{2},raw.size()))
  bad(ErrorCode::invalid_range,"itch.observed_boundary");
 std::optional<itch::Text<10>> date;
 if(!manifest["session_date"].is_none()){
  const auto s=text(manifest["session_date"],10);
  if(s.size()!=10)bad(ErrorCode::malformed,"itch.observed_session_date");
  date.emplace();
  std::copy(s.begin(),s.end(),date->bytes.begin());
 }
 itch::ContextPolicy policy;
 policy.first_location={itch::ByteOffset{start},itch::ByteOffset{start+2},itch::RecordOrdinal{ordinal}};
 policy.decode_profile=static_cast<itch::DecodeProfile>(profile);
 itch::DatasetContract dataset{capture_id(manifest["provider"]),capture_id(manifest["dataset"]),
    capture_id(manifest["acquisition"]),capture_id(manifest["permission_reference"]),
    capture_id(manifest["redistribution_reference"]),capture_id(manifest["initial_state_reference"]),date,
    itch::ByteOffset{start},itch::ByteOffset{start+raw.size()},read<bool>(manifest["known_gaps"])};
 itch::InputAdapterConfig config{dataset,
    {source,capture_id(manifest["session"]),{itch::Origin::observed,source,hash,{}},itch::Initialization::unknown},
    policy,{65535,65535,100000,raw.size()},static_cast<itch::InitialClaim>(claim),std::nullopt};
 struct Observation {itch::Location location;itch::Header header;std::uint8_t type{};};
 std::array<Observation,64> recent{};
 itch::AdapterSummary summary;
 itch::ContextSummary context;
 {
  py::gil_scoped_release release;
  if(itch::sha256(raw)!=hash)bad(ErrorCode::identity_mismatch,"itch.observed_input_digest");
  TrackedResource memory(std::pmr::get_default_resource(),8U*1024U*1024U);
  auto adapter=take(itch::BinarySourceAdapter::create(config,&memory));
  auto tail=raw;
  std::size_t accepted=0;
  while(!tail.empty()){
   const auto step=adapter.feed(tail);
   if(step.normalized){
    const auto& record=step.normalized->source;
    recent[accepted++%recent.size()]={record.location,record.header,record.type};
   }
   if(step.error||step.consumed==0)break;
   tail=tail.subspan(step.consumed);
  }
  summary=adapter.finish(complete?itch::EndKind::source_eof:itch::EndKind::bounded_prefix);
  context=adapter.context().summary();
 }
 py::dict out;
 out["schema"]="gig.itch.observed_context.v1";
 out["source"]=std::move(sealed_manifest);
 out["capture_bytes"]=write(raw.size());
 out["accepted_records"]=write(summary.accepted);
 out["framed_records"]=write(summary.records);
 out["consumed_bytes"]=write(summary.bytes);
 const auto prefix_hash=itch::hex_digest(summary.input_sha256);
 out["consumed_sha256"]=py::str(prefix_hash.data(),prefix_hash.size());
 out["input_complete"]=summary.input_complete;
 out["session_complete"]=summary.session_complete;
 out["initialization_incomplete"]=context.initialization_incomplete;
 out["full_l3_complete"]=false;
 out["native_replay_eligible"]=false;
 out["directories"]=write(context.directories);
 out["lifetime_orders"]=write(context.lifetime_orders);
 out["matches"]=write(context.matches);
 if(summary.error){
  const auto& frame=summary.error.framing;
  const auto& semantic=summary.error.context;
  py::dict error;
  error["adapter_code"]=write(static_cast<unsigned>(summary.error.code));
  error["field"]=py::str(summary.error.field);
  error["framing_code"]=write(static_cast<unsigned>(frame.code));
  const auto& source_error=frame?frame:semantic.source_error;
  const auto field=source_error?source_error.field:semantic.field;
  error["detail"]=field.empty()?py::str(""):py::str(field);
  error["context_code"]=write(static_cast<unsigned>(semantic.code));
  error["decode_code"]=write(static_cast<unsigned>(semantic.source_error.code));
  error["offset"]=write(summary.error.code==itch::AdapterCode::context
     ?semantic.location.frame_offset.value():frame?frame.offset.value():start+summary.bytes);
  out["error"]=std::move(error);
 }else out["error"]=py::none();
 py::list rows;
 const auto begin=summary.accepted>recent.size()?summary.accepted-recent.size():0;
 for(auto index=begin;index<summary.accepted;++index){
  const auto& record=recent[index%recent.size()];
  const auto type=static_cast<char>(record.type);
  py::dict row;
  row["message_type"]=py::str(&type,1);
  row["frame_offset"]=write(record.location.frame_offset.value());
  row["ordinal"]=write(record.location.ordinal.value());
  row["stock_locate"]=write(record.header.stock_locate.value());
  row["tracking_number"]=write(record.header.tracking_number.value());
  row["source_timestamp_ns"]=write(record.header.timestamp.value());
  rows.append(std::move(row));
 }
 out["recent_records"]=std::move(rows);
 return out;
}
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
py::tuple decode_observed_gzip(py::handle payload,py::handle expected,bool concatenate,bool retain_boundaries=false){
 constexpr std::size_t maximum=32U*1024U*1024U;
 const auto raw=blob(payload,maximum);
 const auto trusted=digest(expected);
 TrackedResource memory(std::pmr::get_default_resource(),64U*1024U*1024U);
 std::pmr::vector<std::byte> decoded(&memory);
 itch::GzipContainerReceipt receipt;
 {
  py::gil_scoped_release release;
  if(raw.empty()||itch::sha256(raw)!=trusted)bad(ErrorCode::identity_mismatch,"itch.observed_gzip_digest");
  itch::GzipLimits limits;
  limits.max_compressed_bytes=raw.size();
  limits.max_decompressed_bytes=maximum;
  const auto append=[](void* state,std::span<const std::byte> output) noexcept -> Error {
   auto& bytes=*static_cast<std::pmr::vector<std::byte>*>(state);
   try{bytes.insert(bytes.end(),output.begin(),output.end());}
   catch(const std::bad_alloc&){return {ErrorCode::resource_exhausted,"itch.observed_gzip_storage"};}
   return {};
  };
  const auto end=itch::visit_gzip_container(raw,limits,concatenate?itch::max_gzip_container_members:1,
                                           append,&decoded,&memory);
  if(!end){
   const auto field=end.error.field;
   if(field=="gzip.container_member_budget")bad(end.error.code,"itch.observed_gzip_members");
   if(field=="gzip.container_integrity")bad(end.error.code,"itch.observed_gzip_integrity");
   if(field=="gzip.container_expansion_budget")bad(end.error.code,"itch.observed_gzip_expansion");
   if(field=="gzip.container_truncated")bad(end.error.code,"itch.observed_gzip_truncated");
   if(field=="gzip.container_trailing_data")bad(end.error.code,"itch.observed_gzip_trailing_data");
   bad(end.error.code,field);
  }
  receipt=*end.data;
  if(decoded.empty())bad(ErrorCode::malformed,"itch.observed_gzip_empty");
 }
 auto bytes=py::bytes(reinterpret_cast<const char*>(decoded.data()),decoded.size());
 if(!retain_boundaries)return py::make_tuple(std::move(bytes),write(receipt.members));
 py::list boundaries;
 for(std::size_t i=0;i<receipt.members;++i){
  py::dict member;
  member["compressed_end"]=write(receipt.boundaries[i].compressed_end);
  member["decompressed_end"]=write(receipt.boundaries[i].decompressed_end);
  boundaries.append(std::move(member));
 }
 return py::make_tuple(std::move(bytes),write(receipt.members),std::move(boundaries));
}
itch::SyntheticReconstructor bound_source_owner(std::span<const std::byte> checkpoint,
    const itch::DurableAdmission& admission,std::span<const std::byte> source,
    const itch::SourceRecoveryAdmission& spec,itch::SourceRecoveryBoundary& boundary,TrackedResource& memory){
 auto result=take(itch::resume_source_with_boundary(checkpoint,admission,source,spec,&memory));
 boundary=result.boundary;
 return std::move(result.owner);
}
itch::SyntheticReconstructor partial_source_owner(std::span<const std::byte> checkpoint,
    const itch::DurableAdmission& admission,std::span<const std::byte> source,
    const itch::SourceRecoveryAdmission& spec,itch::PartialBinaryTail& tail,TrackedResource& memory){
 auto result=take(itch::resume_partial_binary_source(checkpoint,admission,source,spec,&memory));
 tail=result.tail;
 return std::move(result.owner);
}
itch::SyntheticReconstructor partial_source_owner(std::span<const std::byte> checkpoint,
    const itch::DurableAdmission& admission,std::span<const std::byte> source,
    const itch::SourceRecoveryAdmission& spec,itch::PartialGzipTail& tail,TrackedResource& memory){
 auto result=take(itch::resume_partial_gzip_source(checkpoint,admission,source,spec,&memory));
 tail=result.tail;
 return std::move(result.owner);
}
itch::SyntheticReconstructor partial_capsule_owner(std::span<const std::byte> bytes,
    const itch::PartialSourceCapsuleAdmission& admission,itch::PartialSourceTail& tail,
    TrackedResource& memory){
 auto restored=take(itch::restore_partial_source_capsule(bytes,admission,&memory));
 tail=restored.tail;
 return std::move(restored.owner);
}
template<class Tail>
py::dict partial_receipt(const Tail& tail){
 const auto hash=itch::hex_digest(tail.residual_sha256);
 py::dict receipt;
 if constexpr(std::is_same_v<Tail,itch::PartialBinaryTail>){
  receipt["source_offset"]=write(tail.source_offset);
 }else{
  receipt["decompressed_offset"]=write(tail.decompressed_offset);
  const auto decompressed=itch::hex_digest(tail.decompressed_sha256);
  receipt["decompressed_sha256"]=py::str(decompressed.data(),decompressed.size());
 }
 receipt["residual_bytes"]=write(tail.residual_bytes);
 receipt["next_frame"]=write(tail.next_location.frame_offset.value());
 receipt["next_ordinal"]=write(tail.next_location.ordinal.value());
 receipt["residual_sha256"]=py::str(hash.data(),hash.size());
 return receipt;
}
#endif
class ItchRecovery {
 TrackedResource memory_;
 itch::DurableAdmission admission_;
 itch::SyntheticReconstructor engine_;
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
 struct PendingTail {itch::Location next;std::size_t bytes;itch::Sha256Digest digest;};
 std::optional<PendingTail> pending_tail_;
 bool require_capsule_tail_{false};
#endif
 void require_checkpoint_boundary()const{
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
  if(require_capsule_tail_&&pending_tail_)bad(ErrorCode::identity_mismatch,"itch.partial_capsule_pending_frame");
#endif
 }
public:
 ItchRecovery(std::span<const std::byte>b,itch::DurableAdmission a,std::size_t budget):memory_(std::pmr::get_default_resource(),budget),admission_(a),engine_(take(itch::restore_durable_checkpoint(b,a,&memory_))){}
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
 ItchRecovery(std::span<const std::byte>b,itch::DurableAdmission a,std::size_t budget,std::span<const std::byte>s,const itch::SourceRecoveryAdmission&source,bool complete=false):memory_(std::pmr::get_default_resource(),budget),admission_(a),engine_(take(complete?itch::resume_complete_source(b,a,s,source,&memory_):itch::resume_hot_source(b,a,s,source,&memory_))){}
 ItchRecovery(std::span<const std::byte> checkpoint,itch::DurableAdmission admission,std::size_t budget,
              std::span<const std::byte> source,const itch::SourceRecoveryAdmission& spec,
              itch::SourceRecoveryBoundary& boundary)
 :memory_(std::pmr::get_default_resource(),budget),admission_(admission),
  engine_(bound_source_owner(checkpoint,admission,source,spec,boundary,memory_)) {}
 template<class Tail>
 ItchRecovery(std::span<const std::byte>b,itch::DurableAdmission admission,std::size_t budget,
              std::span<const std::byte> source,const itch::SourceRecoveryAdmission& spec,
              Tail& tail)
 :memory_(std::pmr::get_default_resource(),budget),admission_(admission),
  engine_(partial_source_owner(b,admission,source,spec,tail,memory_)),
  pending_tail_(PendingTail{tail.next_location,tail.residual_bytes,tail.residual_sha256}) {}
#endif
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
 ItchRecovery(std::span<const std::byte>b,const itch::CompletionCapsuleAdmission&a,std::size_t budget):memory_(std::pmr::get_default_resource(),budget),admission_(a.checkpoint),engine_(take(itch::restore_completion_capsule(b,a,&memory_))){}
 ItchRecovery(std::span<const std::byte> bytes,const itch::PartialSourceCapsuleAdmission& admission,
             std::size_t budget,itch::PartialSourceTail& tail)
 :memory_(std::pmr::get_default_resource(),budget),admission_(admission.checkpoint),
  engine_(partial_capsule_owner(bytes,admission,tail,memory_)),
  pending_tail_(std::visit([](const auto& retained){
   return PendingTail{retained.next_location,retained.residual_bytes,retained.residual_sha256};
  },tail)),require_capsule_tail_(true) {}
#endif
 py::dict status(){return api([&](){
  const auto cursor=engine_.context().next_location();
  const auto& summary=engine_.summary();
  const auto memory=memory_.stats();
  py::dict out;
  out["source_records"]=write(summary.context_committed);
  out["native_records"]=write(summary.native_committed);
  out["external_records"]=write(summary.external_observations);
  out["next_frame"]=write(cursor.frame_offset.value());
  out["next_ordinal"]=write(cursor.ordinal.value());
  out["generation"]=write(admission_.generation);
  out["capture"]=py::str(admission_.capture.view());
  out["pmr_live_bytes"]=write(memory.live_bytes);
  out["pmr_peak_bytes"]=write(memory.peak_bytes);
  return out;
 });}
 py::dict completion(){return api([&](){const auto&s=engine_.summary();const auto&c=engine_.context().summary();py::dict out;out["source_records"]=write(s.context_committed);out["native_records"]=write(s.native_committed);out["external_records"]=write(s.external_observations);out["finished"]=s.finished;out["input_complete"]=s.input_complete;out["session_incomplete"]=c.session_incomplete;return out;});}
 py::dict canonical(){return api([&](){py::list out;for(std::size_t n=0;n<engine_.config().book_count;++n){auto c=take(engine_.engine(n)->canonical());out.append(py::str(c.data(),c.size()));}return out;});}
 py::dict checkpoint(){return api([&]()->py::object{require_checkpoint_boundary();auto state=take(engine_.hot_checkpoint(&memory_));auto b=take(itch::encode_hot_checkpoint(state,admission_.capture,admission_.generation,admission_.implementation_sha256,&memory_));return py::bytes(reinterpret_cast<const char*>(b.data()),b.size());});}
 py::dict describe(){return api([&](){const auto&c=engine_.config();py::dict out;out["source"]=py::str(c.source.source.view());out["session"]=py::str(c.source.session.view());out["run_id"]=py::str(c.run_id.view());out["seeded"]=c.seed_sha256.has_value();out["fixture_sha256"]=py::str(c.initialization.fixture_sha256.view());out["generator_seed"]=write(c.initialization.seed);out["source_price_quantum"]=write(c.context_policy.price_quantum);out["source_lot_size"]=write(c.context_policy.lot_size);out["initial_frame"]=write(c.context_policy.first_location.frame_offset.value());out["initial_ordinal"]=write(c.context_policy.first_location.ordinal.value());py::list books;for(std::size_t n=0;n<c.book_count;++n){const auto&b=*c.bindings[n];py::dict row;row["index"]=write(n);row["stock"]=py::str(b.stock.view());row["locate"]=write(b.locate.value());row["rules"]=write(b.rules);row["limits"]=write(b.limits);books.append(row);}out["books"]=books;return out;});}
 py::dict book(py::handle index,py::handle depth){return api([&](){
  const auto book_index=read<std::size_t>(index);
  if(book_index>=engine_.config().book_count)bad(ErrorCode::invalid_range,"itch.book_index");
  const auto count=read<std::size_t>(depth);
  const auto* native=engine_.engine(book_index);
  const auto snapshot=take(native->depth(count));
  py::dict out;
  out["snapshot"]=snapshot_wire(snapshot);
  out["metrics"]=book_metrics_wire(take(analytics::calculate(snapshot,count)));
  out["journal_size"]=write(native->journal_size());
  return out;
 });}
 py::dict recent_executions(py::handle index,py::handle limit,py::handle before_record){return api([&](){
  const auto book_index=read<std::size_t>(index),count=read<std::size_t>(limit);
  if(book_index>=engine_.config().book_count||count==0||count>64)bad(ErrorCode::invalid_range,"itch.execution_receipt_scope");
  const auto locate=engine_.config().bindings[book_index]->locate;
  const auto receipts=engine_.receipts();
  const bool paged=!before_record.is_none();
  const auto before=paged?read<std::size_t>(before_record):receipts.size();
  if(before>receipts.size() || (paged && before==0))bad(ErrorCode::invalid_range,"itch.execution_receipt_boundary");
  const auto scan=std::min(before,std::size_t{256});
  py::list rows;
  std::size_t accepted=0,scanned=0;
  for(;scanned<scan&&accepted<count;++scanned){
   const auto& receipt=receipts[before-scanned-1];
   const auto& record=receipt.source;
   const bool unassigned_break=record.type=='B'&&record.header.stock_locate.value()==0;
   if(!unassigned_break&&record.header.stock_locate!=locate)continue;
   std::uint64_t match=0;
   std::optional<std::uint64_t> shares,order_reference;
   std::optional<std::uint32_t> price;
   std::optional<char> printable,side,cross;
   if(const auto* executed=std::get_if<itch::OrderExecuted>(&record.message)){
    match=executed->match_number.value();shares=executed->executed_shares.value();order_reference=executed->order_reference.value();
   }else if(const auto* priced=std::get_if<itch::OrderExecutedWithPrice>(&record.message)){
    const auto& details=priced->execution;
    match=details.match_number.value();shares=details.executed_shares.value();order_reference=details.order_reference.value();
    printable=priced->printable;price=priced->execution_price.value();
   }else if(const auto* trade=std::get_if<itch::Trade>(&record.message)){
    match=trade->match_number.value();shares=trade->shares.value();price=trade->price.value();
    order_reference=trade->order_reference.value();side=static_cast<char>(trade->side);
   }else if(const auto* cross_trade=std::get_if<itch::CrossTrade>(&record.message)){
    match=cross_trade->match_number.value();shares=cross_trade->shares.value();
    price=cross_trade->cross_price.value();cross=cross_trade->cross_type;
   }else if(const auto* broken=std::get_if<itch::BrokenTrade>(&record.message)){
    match=broken->match_number.value();
   }else continue;
   const auto character=[](std::optional<char> value)->py::object{
    if(!value)return py::none();
    return py::str(&*value,1);
   };
   const auto type=static_cast<char>(record.type);
   py::dict row;row["message_type"]=py::str(&type,1);row["match_number"]=write(match);
   row["stock_locate"]=write(record.header.stock_locate.value());
   row["ordinal"]=write(record.location.ordinal.value());row["frame_offset"]=write(record.location.frame_offset.value());
   row["source_timestamp_ns"]=write(record.header.timestamp.value());
   row["shares"]=write(shares);row["order_reference"]=write(order_reference);row["price4"]=write(price);
   row["printable"]=character(printable);row["reported_side"]=character(side);row["cross_type"]=character(cross);
   row["book_attribution"]=unassigned_break?"SESSION_UNASSIGNED":"SELECTED_LOCATE";
   row["native_book_committed"]=receipt.disposition==itch::SourceDisposition::native_committed;
   rows.append(std::move(row));++accepted;
  }
  py::dict out;out["rows"]=std::move(rows);out["scanned_records"]=write(paged?scanned:scan);
  out["source_records"]=write(receipts.size());out["selected_locate"]=write(locate.value());
  if(paged){
   out["before_record"]=write(before);
   out["next_before_record"]=before==scanned?py::none():write(before-scanned);
  }
  return out;
 });}
 py::dict rebind(py::handle target){return api([&]()->py::object{require_checkpoint_boundary();const auto code=read<Digest>(target);auto state=take(engine_.hot_checkpoint(&memory_));auto b=take(itch::encode_hot_checkpoint(state,admission_.capture,admission_.generation,code,&memory_));return py::bytes(reinterpret_cast<const char*>(b.data()),b.size());});}
 py::dict process(py::handle payload,py::handle offset,py::handle ordinal){return api([&](){
  const auto bytes=blob(payload,65535);
  const auto frame=read<std::uint64_t>(offset);
  if(frame>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
  const itch::Location location{itch::ByteOffset{frame},itch::ByteOffset{frame+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}};
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
  if(pending_tail_&&(location!=pending_tail_->next||
     !itch::matches_partial_frame_prefix(bytes,pending_tail_->bytes,pending_tail_->digest)))
   bad(ErrorCode::identity_mismatch,"itch.partial_tail_identity");
#endif
  const auto step=engine_.process(bytes,location);
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
  if(step.committed)pending_tail_.reset();
#endif
  py::dict out;
  out["committed"]=step.committed;
  out["disposition"]=write(static_cast<unsigned>(step.disposition));
  out["context_code"]=write(static_cast<unsigned>(step.context_error.code));
  out["native_code"]=write(static_cast<unsigned>(step.native_error.code));
  return out;
 });}
};
}
void bind_itch_recovery(py::module_&m){
 m.def("inspect_observed_itch_binary",[](py::handle payload,py::handle metadata){
  return api([&](){return inspect_observed_binary(payload,metadata);});
 });
 py::class_<ItchRecovery>(m,"_ItchRecovery").def("describe",&ItchRecovery::describe).def("book",&ItchRecovery::book)
  .def("recent_executions",&ItchRecovery::recent_executions,py::arg("index"),py::arg("limit"),py::arg("before_record")=py::none())
  .def("rebind",&ItchRecovery::rebind).def("status",&ItchRecovery::status).def("completion",&ItchRecovery::completion)
  .def("canonical",&ItchRecovery::canonical).def("checkpoint",&ItchRecovery::checkpoint).def("process",&ItchRecovery::process);
 m.def("restore_itch_checkpoint",[](py::handle bytes,py::handle artifact,py::handle contract,py::handle code,py::handle capture,py::handle generation,py::handle budget){return api([&](){auto n=read<std::size_t>(budget);if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};return py::cast(std::make_unique<ItchRecovery>(blob(bytes,itch::durable_max_bytes),a,n));});});
#ifdef GIG_PYTHON_ITCH_SOURCE_RECOVERY
 m.def("resume_itch_source",[](py::handle bytes,py::handle artifact,py::handle contract,py::handle code,py::handle capture,py::handle generation,py::handle budget,py::handle source,py::handle source_hash,py::handle container,py::handle frame,py::handle ordinal){return api([&](){
  auto n=read<std::size_t>(budget);if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
  itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};
  const auto kind=read<unsigned>(container);if(kind>static_cast<unsigned>(itch::RecoveryContainer::gzip_members))bad(ErrorCode::unsupported,"itch.source_container");
  const auto offset=read<std::uint64_t>(frame);if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
  itch::SourceRecoveryAdmission s{static_cast<itch::RecoveryContainer>(kind),digest(source_hash),a.capture,a.generation,{itch::ByteOffset{offset},itch::ByteOffset{offset+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
  return py::cast(std::make_unique<ItchRecovery>(blob(bytes,itch::durable_max_bytes),a,n,blob(source,32U*1024U*1024U),s));
 });});
 m.def("resume_bound_itch_source",[](py::handle bytes,py::handle artifact,py::handle contract,py::handle code,py::handle capture,py::handle generation,py::handle budget,py::handle source,py::handle source_hash,py::handle container,py::handle frame,py::handle ordinal){return api([&](){
  auto n=read<std::size_t>(budget);if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
  itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};
  const auto kind=read<unsigned>(container);if(kind>static_cast<unsigned>(itch::RecoveryContainer::gzip_members))bad(ErrorCode::unsupported,"itch.source_container");
  const auto offset=read<std::uint64_t>(frame);if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
  itch::SourceRecoveryAdmission s{static_cast<itch::RecoveryContainer>(kind),digest(source_hash),a.capture,a.generation,{itch::ByteOffset{offset},itch::ByteOffset{offset+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
  itch::SourceRecoveryBoundary boundary{};
  auto owner=std::make_unique<ItchRecovery>(blob(bytes,itch::durable_max_bytes),a,n,
                                            blob(source,32U*1024U*1024U),s,boundary);
  const auto hash=itch::hex_digest(boundary.decoded_sha256);
  return py::make_tuple(py::cast(std::move(owner)),write(boundary.decoded_bytes),py::str(hash.data(),hash.size()));
 });});
 m.def("decode_observed_itch_gzip",[](py::handle bytes,py::handle expected){return api([&](){
  auto result=decode_observed_gzip(bytes,expected,false);
  return py::reinterpret_borrow<py::object>(PyTuple_GET_ITEM(result.ptr(),0));
 });});
 m.def("decode_observed_itch_gzip_members",[](py::handle bytes,py::handle expected){return api([&](){
  return decode_observed_gzip(bytes,expected,true);
 });});
 m.def("decode_observed_itch_gzip_boundaries",[](py::handle bytes,py::handle expected,bool concatenate){return api([&](){
  return decode_observed_gzip(bytes,expected,concatenate,true);
 });});
 const auto bind_partial=[&m]<class Tail>(const char* name,itch::RecoveryContainer container){
  m.def(name,[container](py::handle bytes,py::handle artifact,py::handle contract,
       py::handle code,py::handle capture,py::handle generation,py::handle budget,py::handle source,
       py::handle source_hash,py::handle frame,py::handle ordinal){return api([&](){
   const auto limit=read<std::size_t>(budget);
   if(limit==0||limit>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
   const itch::DurableAdmission admission{digest(artifact),digest(contract),read<Digest>(code),
       capture_id(capture),read<std::uint64_t>(generation)};
   const auto offset=read<std::uint64_t>(frame);
   if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
   const itch::SourceRecoveryAdmission spec{container,digest(source_hash),admission.capture,
       admission.generation,{itch::ByteOffset{offset},itch::ByteOffset{offset+2},
                              itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
   Tail tail{};
   auto owner=std::make_unique<ItchRecovery>(blob(bytes,itch::durable_max_bytes),admission,limit,
       blob(source,32U*1024U*1024U),spec,tail);
   return py::make_tuple(py::cast(std::move(owner)),partial_receipt(tail));
  });});
 };
 bind_partial.operator()<itch::PartialBinaryTail>("resume_itch_partial_binary_source",itch::RecoveryContainer::binary_file);
 bind_partial.operator()<itch::PartialGzipTail>("resume_itch_partial_gzip_source",itch::RecoveryContainer::single_gzip);
 bind_partial.operator()<itch::PartialGzipTail>("resume_itch_partial_gzip_members",itch::RecoveryContainer::gzip_members);
 m.def("complete_itch_source",[](py::handle bytes,py::handle artifact,py::handle contract,py::handle code,py::handle capture,py::handle generation,py::handle budget,py::handle source,py::handle source_hash,py::handle container,py::handle frame,py::handle ordinal){return api([&](){
  auto n=read<std::size_t>(budget);if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
  itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};
  const auto kind=read<unsigned>(container);if(kind>static_cast<unsigned>(itch::RecoveryContainer::gzip_members))bad(ErrorCode::unsupported,"itch.source_container");
  const auto offset=read<std::uint64_t>(frame);if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
  itch::SourceRecoveryAdmission s{static_cast<itch::RecoveryContainer>(kind),digest(source_hash),a.capture,a.generation,{itch::ByteOffset{offset},itch::ByteOffset{offset+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
  return py::cast(std::make_unique<ItchRecovery>(blob(bytes,itch::durable_max_bytes),a,n,blob(source,32U*1024U*1024U),s,true));
 });});
 const auto bind_capsules=[&m](bool partial){
  m.def(partial?"encode_itch_partial_capsule":"encode_itch_completion_capsule",
   [partial](py::handle bytes,py::handle artifact,py::handle contract,py::handle code,
    py::handle capture,py::handle generation,py::handle budget,py::handle source,
    py::handle source_hash,py::handle container,py::handle frame,py::handle ordinal){return api([&](){
   const auto n=read<std::size_t>(budget);
   if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
   const itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};
   const auto kind=read<unsigned>(container);
   if(kind>static_cast<unsigned>(itch::RecoveryContainer::gzip_members))bad(ErrorCode::unsupported,"itch.source_container");
   const auto offset=read<std::uint64_t>(frame);
   if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
   const itch::SourceRecoveryAdmission spec{static_cast<itch::RecoveryContainer>(kind),digest(source_hash),a.capture,a.generation,
    {itch::ByteOffset{offset},itch::ByteOffset{offset+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
   TrackedResource memory(std::pmr::get_default_resource(),n);
   const auto image=blob(bytes,itch::durable_max_bytes),original=blob(source,32U*1024U*1024U);
   const auto result=take(partial?itch::encode_partial_source_capsule(image,a,original,spec,&memory)
                                  :itch::encode_completion_capsule(image,a,original,spec,&memory));
   return py::bytes(reinterpret_cast<const char*>(result.data()),result.size());
  });});
  m.def(partial?"restore_itch_partial_capsule":"restore_itch_completion_capsule",
   [partial](py::handle bytes,py::handle capsule_hash,py::handle artifact,py::handle contract,
    py::handle code,py::handle capture,py::handle generation,py::handle budget,py::handle source_hash,
    py::handle container,py::handle frame,py::handle ordinal){return api([&]()->py::object{
   const auto n=read<std::size_t>(budget);
   if(n==0||n>256U*1024U*1024U)bad(ErrorCode::capacity,"itch.resource_budget");
   const itch::DurableAdmission a{digest(artifact),digest(contract),read<Digest>(code),capture_id(capture),read<std::uint64_t>(generation)};
   const auto kind=read<unsigned>(container);
   if(kind>static_cast<unsigned>(itch::RecoveryContainer::gzip_members))bad(ErrorCode::unsupported,"itch.source_container");
   const auto offset=read<std::uint64_t>(frame);
   if(offset>UINT64_MAX-2)bad(ErrorCode::overflow,"itch.source_position");
   const itch::SourceRecoveryAdmission spec{static_cast<itch::RecoveryContainer>(kind),digest(source_hash),a.capture,a.generation,
    {itch::ByteOffset{offset},itch::ByteOffset{offset+2},itch::RecordOrdinal{read<std::uint64_t>(ordinal)}}};
   const auto image=blob(bytes,itch::completion_capsule_max_bytes);
   const auto expected=digest(capsule_hash);
   if(!partial)return py::cast(std::make_unique<ItchRecovery>(image,itch::CompletionCapsuleAdmission{expected,a,spec},n));
   itch::PartialSourceTail tail;
   auto owner=std::make_unique<ItchRecovery>(image,itch::PartialSourceCapsuleAdmission{expected,a,spec},n,tail);
   return py::make_tuple(py::cast(std::move(owner)),std::visit([](const auto& retained){return partial_receipt(retained);},tail));
  });});
 };
 bind_capsules(false);
 bind_capsules(true);
#endif
}
}
