#pragma once
#include "arena_bot.hpp"
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <map>
#include <vector>

// Parser for the known, referee-generated UTF-8 observation schema.
namespace solo {
struct Json {
    double number = 0;
    std::string text;
    std::vector<Json> array;
    std::map<std::string, Json> object;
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
        }else if(c=='"') result.text=string();
        else if(c=='n') i+=3;
        else if(c=='t'){i+=3;result.number=1;}
        else if(c=='f') i+=4;
        else {
            const char* first=s.c_str()+i-1;
            char* end=nullptr;
            result.number=std::strtod(first,&end);
            if(end==first) throw std::runtime_error("bad number");
            i=static_cast<size_t>(end-s.c_str());
        }
        return result;
    }
};
struct Vec {double x,y;};
inline Vec point(const Json& v){return {v[0].number,v[1].number};}
inline std::string action(Vec move,Vec aim,const std::string& act){
    auto pair=[](Vec v){return "["+std::to_string(v.x)+","+std::to_string(v.y)+"]";};
    return "{\"move\":"+pair(move)+",\"aim\":"+pair(aim)+",\"act\":\""+act+"\"}";
}
}
