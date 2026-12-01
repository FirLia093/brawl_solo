#pragma once
#include "arena_bot.hpp"
#include "solo_sim.hpp"
#include "solo_cpu.hpp"
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <map>
#include <vector>

// Parser for the known, referee-generated UTF-8 observation schema.
namespace solo {
// Stable IDs carried by hero and heroes in the referee protocol.
enum HeroId : int {
    Gunslinger = 0,
    Shotgunner = 1,
    Grenadier = 2,
    Assassin = 3,
    LongbowArcher = 4,
};

struct Json {
    enum class Type { null, number, boolean, string, array, object };
    double number = 0;
    std::string text;
    std::vector<Json> array;
    std::map<std::string, Json> object;
    Type type = Type::null;
    const Json& operator[](const std::string& k) const { return object.at(k); }
    const Json& operator[](size_t i) const { return array.at(i); }
};
class Reader {
    std::string s;
    size_t i=0;
    void ws(){while(i<s.size() && std::isspace(static_cast<unsigned char>(s[i]))) ++i;}
    char take(){return s.at(i++);}
    std::string string(){
        std::string out;
        char c;
        while((c=take())!='"'){
            if(c=='\\') c=take();
            out+=c;
        }
        return out;
    }
public:
    explicit Reader(std::string_view input):s(input){}
    Json value(){
        ws();
        char c=take();
        Json result;
        if(c=='{' || c=='['){
            result.type = c=='{' ? Json::Type::object : Json::Type::array;
            const char close=c=='{'?'}':']';
            ws();
            if(s.at(i)==close){++i;return result;}
            while(true){
                if(c=='{'){
                    if(take()!='"') throw std::runtime_error("bad key");
                    auto key=string();ws();
                    if(take()!=':') throw std::runtime_error("bad member");
                    result.object[key]=value();
                }else result.array.push_back(value());
                ws();
                char sep=take();
                if(sep==close) break;
                if(sep!=',') throw std::runtime_error("bad separator");
                ws();
            }
        }else if(c=='"') {result.type=Json::Type::string;result.text=string();}
        else if(c=='n') i+=3;
        else if(c=='t'){i+=3;result.type=Json::Type::boolean;result.number=1;}
        else if(c=='f'){i+=4;result.type=Json::Type::boolean;}
        else {
            result.type = Json::Type::number;
            const char* first=s.c_str()+i-1;
            const auto parsed = std::from_chars(first, s.c_str() + s.size(), result.number);
            if (parsed.ec != std::errc{}) throw std::runtime_error("bad number");
            i = static_cast<size_t>(parsed.ptr - s.c_str());
        }
        return result;
    }
};
inline Vec point(const Json& v){return {v[0].number,v[1].number};}
inline std::string action(Vec move,Vec aim,const std::string& act){
    auto pair=[](Vec v){return "["+std::to_string(v.x)+","+std::to_string(v.y)+"]";};
    return "{\"move\":"+pair(move)+",\"aim\":"+pair(aim)+",\"act\":\""+act+"\"}";
}

inline Ability ability(std::string_view name) {
    const auto found = std::find(ability_names.begin(), ability_names.end(), name);
    if (found == ability_names.end()) throw std::invalid_argument("unknown ability");
    return static_cast<Ability>(found - ability_names.begin());
}

inline std::string action(const Action& a) {
    if (!valid_action(a)) throw std::invalid_argument("invalid action");
    const auto number = [](double x) {
        char buf[32];
        const auto converted = std::to_chars(buf, buf + sizeof(buf), x);
        if (converted.ec != std::errc{}) throw std::runtime_error("unable to encode action");
        return std::string(buf, converted.ptr);
    };
    return "{\"move\":[" + number(a.move.x) + "," + number(a.move.y) + "],\"aim\":["
        + number(a.aim.x) + "," + number(a.aim.y) + "],\"act\":\"" + std::string(ability_names[int(a.act)]) + "\"}";
}
}

#include "solo_observation.hpp"
