#pragma once
#include "gig/itch/binary_file.hpp"
#include "gig/itch/decoder.hpp"
#include "gig/itch/sha256.hpp"
#include "gig/memory/tracked_resource.hpp"
#include "itch_saved_state.hpp"
#include <charconv>
#include <map>
#include <ostream>

namespace gig::itch::offline {
// Retain active orders only. Zero locate selects all directories. Source ordinals encode FIFO priority.
// No retired-ID uniqueness or external initialization claim is made.
class SelectedBook {
    struct RestingOrder { Side side; std::uint32_t price,shares; std::uint64_t priority; std::uint16_t locate; };
    TrackedResource memory_;
    std::pmr::map<std::uint64_t,RestingOrder> active_{&memory_};
    std::uint16_t locate_;
    std::pmr::map<std::uint16_t,Text<8>> directories_{&memory_};
    std::size_t order_cap_;
    bool started_{};
    std::uint64_t mutations_{};
public:
    explicit SelectedBook(std::uint16_t locate):
        memory_(std::pmr::get_default_resource(),locate?64U*1024U*1024U:1024U*1024U*1024U),
        locate_(locate),order_cap_(locate?500'000U:8'000'000U){}
    static constexpr std::size_t max_directories=65535;
    bool apply(const FrameView& frame) {
        const auto bytes=frame.payload;
        const auto type=std::to_integer<char>(bytes.front());
        if(type=='S'){
            auto record=decode(bytes,frame.location);
            if(!record||record.data->header.stock_locate.value()!=0)return false;
            const auto code=std::get<SystemEvent>(record.data->message).event_code;
            if(code=='O'){
                if(started_||frame.location.ordinal.value()!=0)return false;
                started_=true;
            }
            return started_;
        }
        if(bytes.size()<3)return false;
        const auto locate=static_cast<std::uint16_t>((std::to_integer<unsigned>(bytes[1])<<8U)|std::to_integer<unsigned>(bytes[2]));
        if(locate_&&locate!=locate_)return true;
        if(std::string_view("RAFECXDU").find(type)==std::string_view::npos)return true;
        auto decoded=decode(bytes,frame.location);
        if(!decoded||!started_)return false;
        const auto& message=decoded.data->message;
        if(type=='R'){
            return locate&&directories_.size()<max_directories&&
                directories_.emplace(locate,std::get<StockDirectory>(message).stock).second;
        }
        const auto directory=directories_.find(locate);
        if(directory==directories_.end())return false;
        const auto ordinal=frame.location.ordinal.value();
        if(type=='A'||type=='F'){
            const auto& order=type=='A'?std::get<AddOrder>(message):std::get<AddAttributedOrder>(message).order;
            if(order.stock!=directory->second||!order.order_reference.value()||!order.price.value()||
               !order.shares.value()||active_.size()==order_cap_)return false;
            if(!active_.emplace(order.order_reference.value(),RestingOrder{
                order.side,order.price.value(),order.shares.value(),ordinal,locate}).second)return false;
        } else if(type=='U'){
            const auto& replace=std::get<OrderReplace>(message);
            const auto old=active_.find(replace.original_reference.value());
            if(old==active_.end()||old->second.locate!=locate||!replace.new_reference.value()||!replace.price.value()||
               !replace.shares.value()||active_.contains(replace.new_reference.value()))return false;
            // Reuse the node, keeping peak storage bounded at the order cap.
            auto node=active_.extract(old);
            node.key()=replace.new_reference.value();
            node.mapped()={node.mapped().side,replace.price.value(),replace.shares.value(),ordinal,locate};
            active_.insert(std::move(node));
        } else {
            std::uint64_t reference{};
            std::uint32_t shares{};
            if(type=='E'||type=='C'){
                const auto& execution=type=='E'?std::get<OrderExecuted>(message):
                    std::get<OrderExecutedWithPrice>(message).execution;
                reference=execution.order_reference.value();
                shares=execution.executed_shares.value();
            } else if(type=='X'){
                const auto& cancel=std::get<OrderCancel>(message);
                reference=cancel.order_reference.value();
                shares=cancel.cancelled_shares.value();
            } else reference=std::get<OrderDelete>(message).order_reference.value();
            const auto found=active_.find(reference);
            if(found==active_.end()||found->second.locate!=locate||(type!='D'&&(!shares||shares>found->second.shares)))return false;
            if(type=='D'||shares==found->second.shares)active_.erase(found);
            else found->second.shares-=shares;
        }
        ++mutations_;
        return true;
    }
    bool ready() const noexcept{return started_&&!directories_.empty();}
    bool save(SavedState& out) const {
        auto directories = static_cast<std::uint32_t>(directories_.size());
        auto orders = static_cast<std::uint32_t>(active_.size());
        auto mutations = mutations_;
        if (!out.integer(directories) || !out.integer(orders) || !out.integer(mutations)) return false;
        for (const auto& [key, stock] : directories_) {
            auto locate = key;
            auto symbol = stock.bytes;
            if (!out.integer(locate) || !out.bytes(symbol)) return false;
        }
        for (const auto& [key, resting] : active_) {
            auto reference = key;
            auto order = resting;
            auto side = static_cast<std::uint8_t>(order.side);
            if (!out.integer(reference) || !out.integer(order.locate) || !out.integer(side) ||
                !out.integer(order.price) || !out.integer(order.shares) || !out.integer(order.priority)) return false;
        }
        return true;
    }
    bool restore(SavedState& in, std::uint64_t frames) {
        std::uint32_t directories{}, orders{};
        if (!in.integer(directories) || !in.integer(orders) || !in.integer(mutations_) ||
            !directories || directories > max_directories || orders > order_cap_ ||
            orders > mutations_ || directories >= frames || mutations_ >= frames - directories) return false;
        std::uint16_t previous_locate{};
        for (std::uint32_t i=0; i<directories; ++i) {
            std::uint16_t locate{};
            Text<8> stock;
            if (!in.integer(locate) || !in.bytes(stock.bytes) || locate <= previous_locate ||
                (locate_ && locate != locate_)) return false;
            directories_.emplace_hint(directories_.end(), locate, stock);
            previous_locate = locate;
        }
        std::uint64_t previous_ref{};
        for (std::uint32_t i=0; i<orders; ++i) {
            RestingOrder order{};
            std::uint64_t reference{};
            std::uint8_t side{};
            if (!in.integer(reference) || !in.integer(order.locate) || !in.integer(side) ||
                !in.integer(order.price) || !in.integer(order.shares) || !in.integer(order.priority) ||
                reference <= previous_ref || !directories_.contains(order.locate) ||
                (side != 'B' && side != 'S') || !order.price || !order.shares ||
                !order.priority || order.priority >= frames) return false;
            order.side = static_cast<Side>(side);
            active_.emplace_hint(active_.end(), reference, order);
            previous_ref = reference;
        }
        started_ = true;
        return true;
    }
    void report(std::ostream& out) const {
        Sha256 hash;
        for(const auto& [reference,order]:active_){
            // Canonical unsigned decimals: reference, wire side, price(4), shares, ordinal.
            std::array<char,96> line{};
            auto* cursor=line.data();
            const auto end=line.data()+line.size();
            const auto field=[&](auto value){
                if(cursor>=end-1) return false;
                const auto result=std::to_chars(cursor,end-1,value);
                if(result.ec!=std::errc{}) return false;
                cursor=result.ptr;
                *cursor++=',';
                return true;
            };
            if((!locate_&&!field(order.locate))||!field(reference)||end-cursor<3){
                out.setstate(std::ios::badbit);
                return;
            }
            *cursor++=static_cast<char>(order.side);*cursor++=',';
            if(!field(order.price)||!field(order.shares)||!field(order.priority)){
                out.setstate(std::ios::badbit);
                return;
            }
            cursor[-1]='\n';
            hash.update(std::as_bytes(std::span{line.data(),static_cast<std::size_t>(cursor-line.data())}));
        }
        const auto digest=hex_digest(hash.finish());
        out<<'{';
        if(locate_)out<<"\"stock_locate\":"<<locate_;
        else out<<"\"scope\":\"ALL_SUPPLIED_LOCATES\",\"directory_count\":"<<directories_.size();
        out<<",\"mutations\":"<<mutations_
           <<",\"active_orders\":"<<active_.size()<<",\"order_state_sha256\":\""
           <<std::string_view(digest.data(),digest.size())<<"\",\"order_cap\":"<<order_cap_
           <<",\"priority_basis\":\"SOURCE_FRAME_ORDINAL\",\"initialization\":\"INFERRED_FROM_SUPPLIED_START_EVENT\"}";
    }
};
}
