// Bounded BinaryFILE structural scan. No orders, symbols or individual events are exported.
#include "gig/itch/binary_file.hpp"
#include "gig/itch/decoder.hpp"
#include "gig/itch/sha256.hpp"
#include "itch_selected_book.hpp"

#include <algorithm>
#include <array>
#include <iostream>
#include <string_view>

int main(int argc, char** argv) {
    using namespace gig::itch;
    constexpr std::uint64_t byte_limit=12ULL*1024*1024*1024;
    constexpr std::uint64_t frame_limit=400'000'000;
    if(argc<2||argc>4){
        std::cerr<<"Usage: gig_itch_frame_scan DECODED_SHA256 [STOCK_LOCATE|--all-locates [FRAME_COUNT]] < private.itch\n";
        return 2;
    }
    const std::string_view expected=argv[1];
    if(expected.size()!=64||expected.find_first_not_of("0123456789abcdef")!=std::string_view::npos)
        return 2;
    std::optional<offline::SelectedBook> book;
    std::optional<std::uint64_t> boundary;
    if(argc>=3){
        const std::string_view value=argv[2];
        std::uint16_t locate{};
        if(value!="--all-locates"){
            const auto parsed=std::from_chars(value.data(),value.data()+value.size(),locate);
            if(parsed.ec!=std::errc{}||parsed.ptr!=value.data()+value.size()||!locate)return 2;
        }
        book.emplace(locate);
    }
    if(argc==4){
        const std::string_view value=argv[3];
        std::uint64_t frames{};
        const auto parsed=std::from_chars(value.data(),value.data()+value.size(),frames);
        if(parsed.ec!=std::errc{}||parsed.ptr!=value.data()+value.size()||!frames||frames>frame_limit)return 2;
        boundary=frames;
    }
    auto framer=BinaryFileFramer::create({65535,65535,frame_limit,byte_limit});
    if(!framer) return 1;

    const auto reject=[](){
        std::cerr<<"Private ITCH frame scan refused.\n";
        return 1;
    };
    std::array<char,1024*1024> block{};
    std::array<std::uint64_t,256> counts{};
    std::uint64_t unknown_layouts=0,length_mismatches=0;
    Sha256 identity;
    bool ended=false;
    for(;;){
        std::cin.read(block.data(),static_cast<std::streamsize>(block.size()));
        auto bytes=std::as_bytes(std::span{block}.first(static_cast<std::size_t>(std::cin.gcount())));
        if(!identity.update(bytes))return reject();
        while(!bytes.empty()){
            const auto frame=framer.data->feed(bytes);
            if(frame.error||frame.consumed==0)return reject();
            bytes=bytes.subspan(frame.consumed);
            if(!frame.frame)continue;
            if(ended)return reject();
            const auto payload=frame.frame->payload;
            if(book&&(payload.front()==std::byte{'S'}||!boundary||framer.data->records()<=*boundary)){
                try {if(!book->apply(*frame.frame))return reject();}
                catch(const std::bad_alloc&){return reject();}
            }
            const auto type=std::to_integer<std::uint8_t>(payload.front());
            ++counts[type];
            const auto length=expected_length(type);
            if(!length)++unknown_layouts;
            else if(*length!=payload.size())++length_mismatches;
            ended=payload.size()==12&&payload.front()==std::byte{'S'}&&payload.back()==std::byte{'C'};
        }
        if(std::cin.bad())return reject();
        if(std::cin.eof())break;
        if(!std::cin)return reject();
    }
    // Some BinaryFILE copies end directly after the End of Messages event.
    const bool terminator=framer.data->terminated();
    const auto finished=framer.data->finish(terminator?EndKind::source_eof:EndKind::bounded_prefix);
    const auto hash=hex_digest(identity.finish());
    if(finished.error||finished.residual_bytes!=0||!ended||(book&&!book->ready())||
       (boundary&&*boundary>framer.data->records())||
       !std::equal(hash.begin(),hash.end(),expected.begin()))return reject();

    std::cout<<"{\"schema\":\"gig.itch.frame_scan.v1\",\"decoded_sha256\":\""<<expected
             <<"\",\"decoded_bytes\":"<<framer.data->position().value()
             <<",\"record_count\":"<<framer.data->records()
             <<",\"binaryfile_terminator\":"<<(terminator?"true":"false")
             <<",\"retained_layout_unknown_count\":"<<unknown_layouts
             <<",\"retained_layout_length_mismatch_count\":"<<length_mismatches
             <<",\"exchange_completeness\":false,\"l3_reconstructed\":false,\"type_byte_counts\":{";
    bool comma=false;
    for(std::size_t i=0;i<counts.size();++i){
        if(!counts[i])continue;
        if(comma)std::cout<<',';
        comma=true;
        std::cout<<'\"'<<i<<"\":"<<counts[i];
    }
    std::cout<<'}';
    if(book){
        const auto name=std::string_view(argv[2])=="--all-locates"?"market_book":"selected_book";
        std::cout<<",\""<<name<<"_frame_count\":"<<boundary.value_or(framer.data->records())
                 <<",\""<<name<<"\":";
        book->report(std::cout);
    }
    std::cout<<"}\n";
    return std::cout?0:1;
}
