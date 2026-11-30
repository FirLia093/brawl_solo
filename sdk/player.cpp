#include "solo.hpp"
struct Player {
    solo::Vec center;
    void init(int, std::string_view raw){
        auto root=solo::Reader(raw).value();
        const auto& rows=root["data"]["rows"].array;
        center={rows.at(0).text.size()/2.0,rows.size()/2.0};
    }
    std::string decide(int, std::string_view raw){
        auto o=solo::Reader(raw).value();
        auto pos=solo::point(o["me"]["pos"]);
        auto aim=center;
        const auto& enemies=o["seen"]["enemies"].array;
        const auto& boxes=o["seen"]["boxes"].array;
        const auto& targets=enemies.empty()?boxes:enemies;
        double best=1e9;
        for(const auto& target:targets){
            auto q=solo::point(target["pos"]);
            double d=std::hypot(q.x-pos.x,q.y-pos.y);
            if(d<best){best=d;aim=q;}
        }
        return solo::action({aim.x-pos.x,aim.y-pos.y},aim,targets.empty()?"none":"attack");
    }
};
int main(){Player player;return arena::run(player);}
