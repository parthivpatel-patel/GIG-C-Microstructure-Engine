// Bounded BinaryFILE scan. Order-level checkpoint data stays in the private local file.
#include "gig/itch/binary_file.hpp"
#include "gig/itch/decoder.hpp"
#include "gig/itch/sha256.hpp"
#include "itch_selected_book.hpp"

#include <algorithm>
#include <array>
#include <iostream>
#include <fstream>
#include <string>
#if defined(__unix__) || defined(__APPLE__)
#include <cerrno>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
#include <string_view>

namespace {
bool valid_pin(std::string_view pin) {
    return pin.size()==64 && pin.find_first_not_of("0123456789abcdef")==std::string_view::npos;
}
#if defined(__unix__) || defined(__APPLE__)
class CheckpointInput : public std::streambuf {
    int fd_{-1};
    std::array<char,64*1024> buffer_{};
    bool failed_{};
protected:
    int_type underflow() override {
        if (gptr()!=egptr()) return traits_type::to_int_type(*gptr());
        ssize_t count{};
        do {
            count=::read(fd_,buffer_.data(),buffer_.size());
        } while (count<0 && errno==EINTR);
        if (count<0) failed_=true;
        if (count<=0) return traits_type::eof();
        setg(buffer_.data(),buffer_.data(),buffer_.data()+count);
        return traits_type::to_int_type(*gptr());
    }
public:
    explicit CheckpointInput(const char* path) {
        const auto fd=::open(path,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
        if (fd<0) return;
        struct stat info{};
        // Header, directory rows and active order rows at the supported market caps.
        constexpr std::uint64_t byte_limit=160+65535ULL*10+8'000'000ULL*27;
        if (::fstat(fd,&info)==0 && S_ISREG(info.st_mode) && info.st_size>0 &&
            static_cast<std::uint64_t>(info.st_size)<=byte_limit) {
            fd_=fd;
        } else {
            ::close(fd);
        }
    }
    ~CheckpointInput() override { if(fd_>=0) ::close(fd_); }
    bool ready() const noexcept { return fd_>=0 && !failed_; }
};

bool save_checkpoint(const std::string& path, std::string_view source, std::uint64_t frames,
                     const gig::itch::offline::SelectedBook& book, std::array<char,64>& pin,
                     std::string_view prefix = {}) {
    auto staging = path + ".partial.XXXXXX";
    if (!::mkdtemp(staging.data())) return false;
    const auto temporary = staging + "/checkpoint";
    const auto fd = ::open(temporary.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd < 0) {
        ::rmdir(staging.c_str());
        return false;
    }
    std::ofstream file(temporary, std::ios::binary | std::ios::trunc);
    gig::itch::offline::SavedState state(file);
    const bool written = state.literal(prefix.empty()?"GIGITCH1":"GIGITCH2") && state.literal(source) &&
        state.integer(frames) && (prefix.empty()||state.literal(prefix)) && book.save(state);
    file.close();
    const bool synced = written && file && ::fsync(fd)==0;
    const bool closed = ::close(fd)==0;
    const bool published = synced && closed && ::link(temporary.c_str(), path.c_str())==0;
    ::unlink(temporary.c_str());
    ::rmdir(staging.c_str());
    if (!published) return false;
    const auto separator = path.find_last_of('/');
    const auto parent = separator==std::string::npos ? "." : path.substr(0, separator+1);
    const auto directory = ::open(parent.c_str(), O_RDONLY | O_DIRECTORY);
    if (directory < 0) return false;
    const bool durable = ::fsync(directory)==0;
    const bool directory_closed = ::close(directory)==0;
    if (!durable || !directory_closed) return false;
    pin = state.digest();
    return true;
}
#endif
}

int main(int argc, char** argv) {
    using namespace gig::itch;
    constexpr std::uint64_t byte_limit=12ULL*1024*1024*1024;
    constexpr std::uint64_t frame_limit=400'000'000;
    if(argc<2||argc>6){
        std::cerr<<"Usage: gig_itch_frame_scan DECODED_SHA256 [STOCK_LOCATE|--all-locates [FRAME_COUNT]] < private.itch\n"
                 <<"       gig_itch_frame_scan DECODED_SHA256 --all-locates --save PATH FRAME_COUNT < private.itch\n"
                 <<"       gig_itch_frame_scan DECODED_SHA256 --all-locates --save-prefix PATH FRAME_COUNT < private.itch\n"
                 <<"       gig_itch_frame_scan DECODED_SHA256 --all-locates --resume PATH CHECKPOINT_SHA256 < private.itch\n";
        return 2;
    }
    const std::string_view expected=argv[1];
    if(!valid_pin(expected)) return 2;
    const bool prefix_only=argc==6 && std::string_view(argv[3])=="--save-prefix";
    const bool saving=prefix_only || (argc==6 && std::string_view(argv[3])=="--save");
    const bool resuming=argc==6 && std::string_view(argv[3])=="--resume";
    if(argc>4 && ((!saving&&!resuming)||std::string_view(argv[2])!="--all-locates")) return 2;
#if !defined(__unix__) && !defined(__APPLE__)
    if(saving) return 2;
#endif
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
    if(argc==4||saving){
        const std::string_view value=argv[saving?5:3];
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
    std::uint64_t restored_frames{};
    std::array<char,64> retained_prefix{};
    bool verify_prefix=false;
    if(resuming){
        const std::string_view pin=argv[5];
        if(!valid_pin(pin)) return 2;
#if defined(__unix__) || defined(__APPLE__)
        CheckpointInput input(argv[4]);
        if(!input.ready()) return reject();
        std::istream file(&input);
#else
        std::ifstream file(argv[4], std::ios::binary);
#endif
        offline::SavedState state(file);
        try {
            std::array<char,8> magic{};
            if(!state.bytes(magic)) return reject();
            const std::string_view version(magic.data(),magic.size());
            verify_prefix=version=="GIGITCH2";
            if((!verify_prefix&&version!="GIGITCH1")||!state.literal(expected)||!state.integer(restored_frames)||
               (verify_prefix&&(!state.bytes(retained_prefix)||
                   !valid_pin(std::string_view(retained_prefix.data(),retained_prefix.size()))))||
               !restored_frames||restored_frames>frame_limit||!book->restore(state,restored_frames)||
               file.peek()!=std::char_traits<char>::eof()||file.bad()) return reject();
        } catch(const std::bad_alloc&){return reject();}
#if defined(__unix__) || defined(__APPLE__)
        if(!input.ready()) return reject();
#endif
        const auto digest=state.digest();
        if(!std::equal(digest.begin(),digest.end(),pin.begin())) return reject();
    }
    std::array<char,1024*1024> block{};
    std::array<std::uint64_t,256> counts{};
    std::uint64_t unknown_layouts=0,length_mismatches=0;
    Sha256 identity, prefix_identity;
    bool ended=false;
    for(;;){
        std::cin.read(block.data(),static_cast<std::streamsize>(block.size()));
        auto bytes=std::as_bytes(std::span{block}.first(static_cast<std::size_t>(std::cin.gcount())));
        if(!identity.update(bytes))return reject();
        while(!bytes.empty()){
            const auto frame=framer.data->feed(bytes);
            if(frame.error||frame.consumed==0)return reject();
            if(prefix_only || (verify_prefix&&framer.data->records()<=restored_frames))
                if(!prefix_identity.update(bytes.first(frame.consumed))) return reject();
            bytes=bytes.subspan(frame.consumed);
            if(!frame.frame)continue;
            if(ended)return reject();
            if(verify_prefix&&framer.data->records()==restored_frames){
                if(hex_digest(prefix_identity.finish())!=retained_prefix) return reject();
                verify_prefix=false;
            }
            const auto payload=frame.frame->payload;
            if(book&&framer.data->records()>restored_frames&&(payload.front()==std::byte{'S'}||!boundary||framer.data->records()<=*boundary)){
                try {if(!book->apply(*frame.frame))return reject();}
                catch(const std::bad_alloc&){return reject();}
            }
            const auto type=std::to_integer<std::uint8_t>(payload.front());
            ++counts[type];
            const auto length=expected_length(type);
            if(!length)++unknown_layouts;
            else if(*length!=payload.size())++length_mismatches;
            ended=payload.size()==12&&payload.front()==std::byte{'S'}&&payload.back()==std::byte{'C'};
#if defined(__unix__) || defined(__APPLE__)
            if(prefix_only&&framer.data->records()==*boundary){
                const auto prefix=hex_digest(prefix_identity.finish());
                std::array<char,64> pin{};
                if(!book->ready()||!save_checkpoint(argv[4],expected,*boundary,*book,pin,
                    std::string_view(prefix.data(),prefix.size()))) return reject();
                std::cout<<"{\"schema\":\"gig.itch.prefix_checkpoint.v1\",\"expected_decoded_sha256\":\""
                         <<expected<<"\",\"prefix_sha256\":\""<<std::string_view(prefix.data(),prefix.size())
                         <<"\",\"frame_count\":"<<*boundary<<",\"checkpoint_sha256\":\""
                         <<std::string_view(pin.data(),pin.size())<<"\",\"whole_source_verified\":false}\n";
                return std::cout?0:1;
            }
#endif
        }
        if(std::cin.bad())return reject();
        if(std::cin.eof())break;
        if(!std::cin)return reject();
    }
    // Some BinaryFILE copies end directly after the End of Messages event.
    const bool terminator=framer.data->terminated();
    const auto finished=framer.data->finish(terminator?EndKind::source_eof:EndKind::bounded_prefix);
    const auto hash=hex_digest(identity.finish());
    if(prefix_only||verify_prefix||finished.error||finished.residual_bytes!=0||!ended||(book&&!book->ready())||
       restored_frames>framer.data->records()||(boundary&&*boundary>framer.data->records())||
       !std::equal(hash.begin(),hash.end(),expected.begin()))return reject();

    std::array<char,64> checkpoint_pin{};
#if defined(__unix__) || defined(__APPLE__)
    if(saving&&!save_checkpoint(argv[4],expected,*boundary,*book,checkpoint_pin)) return reject();
#endif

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
    if(saving) std::cout<<",\"checkpoint_sha256\":\""<<std::string_view(checkpoint_pin.data(),checkpoint_pin.size())<<"\"";
    if(resuming) std::cout<<",\"restored_frame_count\":"<<restored_frames;
    if(book){
        const auto name=std::string_view(argv[2])=="--all-locates"?"market_book":"selected_book";
        std::cout<<",\""<<name<<"_frame_count\":"<<boundary.value_or(framer.data->records())
                 <<",\""<<name<<"\":";
        book->report(std::cout);
    }
    std::cout<<"}\n";
    return std::cout?0:1;
}
