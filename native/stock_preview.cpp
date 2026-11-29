// Local stock-board preview. Software rasterizer with a perspective camera and a depth buffer.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <vector>

struct Vec3 {
    float x, y, z;
};
struct Vertex {
    Vec3 position, normal;
    float u, v;
};
struct Texture {
    const std::uint8_t* pixels;
    int width, height;
};
struct Section {
    const Vertex* vertices;
    const std::uint32_t* indices;
    int vertexCount, indexCount;
    Texture color;
};
struct GlassOptics {
    Vec3 tint;
    float tintStrength, haze, roughness, reflection;
    int frosted;
};
struct Projected {
    float x, y, z, reciprocalDepth;
    Vec3 position, normal;
    float u, v;
};

static Vec3 multiply(Vec3 a, float n) { return {a.x*n,a.y*n,a.z*n}; }
static Vec3 add(Vec3 a, Vec3 b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
static float dot(Vec3 a, Vec3 b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
static Vec3 normalized(Vec3 a) { return multiply(a, 1.f/std::sqrt(std::max(dot(a,a),.000001f))); }
static float sat(float v) { return std::clamp(v,0.f,1.f); }
static float wrap(float v) { return v-std::floor(v); }
static float edge(float x0,float y0,float x1,float y1,float x,float y) {
    return (x-x0)*(y1-y0)-(y-y0)*(x1-x0);
}

template<class Callback>
static void raster(const Projected& a,const Projected& b,const Projected& c,int width,int height,
        Callback pixel) {
    const float area=edge(a.x,a.y,b.x,b.y,c.x,c.y);
    if(std::abs(area)<.0001f) return;
    const float inv=1.f/area;
    const int x0=std::max(0,int(std::floor(std::min({a.x,b.x,c.x}))));
    const int x1=std::min(width-1,int(std::ceil(std::max({a.x,b.x,c.x}))));
    const int y0=std::max(0,int(std::floor(std::min({a.y,b.y,c.y}))));
    const int y1=std::min(height-1,int(std::ceil(std::max({a.y,b.y,c.y}))));
    for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
        const float u=edge(b.x,b.y,c.x,c.y,x+.5f,y+.5f)*inv;
        const float v=edge(c.x,c.y,a.x,a.y,x+.5f,y+.5f)*inv;
        const float w=1.f-u-v;
        if(u>=-.00001f&&v>=-.00001f&&w>=-.00001f) pixel(x,y,u,v,w);
    }
}

static Vec3 sample(Texture texture,float u,float v,Vec3 fallback) {
    if(!texture.pixels||texture.width<1||texture.height<1) return fallback;
    const float sx=sat(u)*(texture.width-1),sy=sat(v)*(texture.height-1);
    const int x0=int(sx),y0=int(sy);
    const float xf=sx-x0,yf=sy-y0;
    const int x1=std::min(x0+1,texture.width-1),y1=std::min(y0+1,texture.height-1);
    const auto get=[&](int x,int y){
        const auto* rgb=texture.pixels+(y*texture.width+x)*3;
        return Vec3{float(rgb[0]),float(rgb[1]),float(rgb[2])};
    };
    const auto top=add(multiply(get(x0,y0),1-xf),multiply(get(x1,y0),xf));
    const auto bottom=add(multiply(get(x0,y1),1-xf),multiply(get(x1,y1),xf));
    return add(multiply(top,1-yf),multiply(bottom,yf));
}

static int render_board(const Section* meshes,Texture artwork,
        int width,int height,float yaw,float pitch,float framing,float centerX,float centerY,int lights,
        std::uint8_t* output,const Section* glass,const GlassOptics* optics) noexcept try {
    if(!meshes||!output||width<1||height<1||width>1600||height>1600||
        !std::isfinite(yaw)||!std::isfinite(pitch)||framing<=0||framing>1.6f) return 0;
    for(int i=0;i<4;i++) {
        if(!meshes[i].vertices||!meshes[i].indices||meshes[i].vertexCount<1||meshes[i].indexCount<3||
            meshes[i].indexCount%3!=0) return 0;
        for(int j=0;j<meshes[i].indexCount;j++)
            if(meshes[i].indices[j]>=std::uint32_t(meshes[i].vertexCount)) return 0;
    }
    constexpr float far=3.f;
    const float s1=std::sin(yaw),c1=std::cos(yaw),s2=std::sin(pitch),c2=std::cos(pitch);
    const auto rotate=[&](Vec3 point) {
        const float x=c1*point.x+s1*point.z;
        const float z=c1*point.z-s1*point.x;
        return Vec3{x,c2*point.y-s2*z,s2*point.y+c2*z};
    };
    const Vec3 light=normalized({-.48f,.53f,.86f});
    const Vec3 fill=normalized({.72f,-.22f,.46f});
    const float scale=std::min(height*framing,width*2.9f);
    const auto project=[&](const Vertex& v) {
        const auto p=rotate(v.position);
        const float reciprocal=1.f/(far-p.z);
        return Projected{width*centerX+p.x*scale*far*reciprocal,
            height*centerY-p.y*scale*far*reciprocal,p.z,reciprocal,p,rotate(v.normal),v.u,v.v};
    };
    constexpr int shadowSize=384;
    std::vector<float> shadow(shadowSize*shadowSize,-std::numeric_limits<float>::infinity());
    const auto shadow_point=[&](Vec3 p) {
        constexpr float middle=shadowSize*.5f,ratio=shadowSize*.64f;
        return Projected{middle+(p.x*light.z-p.z*light.x)*ratio,
            middle+(p.y*light.z-p.z*light.y)*ratio,dot(p,light),1,p,{},0,0};
    };
    std::vector<Projected> positions[4];
    std::vector<Projected> casters[4];
    for(int i=0;i<4;i++) {
        if(glass&&(i==1||i==2)) continue;
        const auto& mesh=meshes[i];
        positions[i].reserve(mesh.vertexCount);
        for(int j=0;j<mesh.vertexCount;j++){
            const auto& v=mesh.vertices[j];
            positions[i].push_back(project(v));
            if(lights&&(i==0||i==3)) casters[i].push_back(shadow_point(positions[i].back().position));
        }
        if(casters[i].empty()) continue;
        for(int j=0;j<mesh.indexCount;j+=3){
            const auto& a=casters[i][mesh.indices[j]];
            const auto& b=casters[i][mesh.indices[j+1]];
            const auto& c=casters[i][mesh.indices[j+2]];
            raster(a,b,c,shadowSize,shadowSize,[&](int x,int y,float u,float v,float w){
                auto& texel=shadow[y*shadowSize+x];
                texel=std::max(texel,u*a.z+v*b.z+w*c.z);
            });
        }
    }
    const auto visibility=[&](Vec3 position) {
        const auto projected=shadow_point(position);
        const int sx=int(projected.x),sy=int(projected.y);
        if(sx<4||sy<4||sx>=shadowSize-4||sy>=shadowSize-4) return 1.f;
        constexpr float weights[]={1.f,2.f,1.f};
        float coverage=0.f;
        for(int dy=-1;dy<=1;dy++) for(int dx=-1;dx<=1;dx++) {
            if(shadow[(sy+dy*3)*shadowSize+sx+dx*3]>projected.z+.0027f)
                coverage+=weights[dy+1]*weights[dx+1];
        }
        return 1.f-.40f*(coverage/16.f);
    };
    std::vector<float> depth(width*height,-std::numeric_limits<float>::infinity());
    std::fill_n(output,std::size_t(width)*height*4,0);
    constexpr Vec3 colors[]={{200,181,151},{145,103,68},{37,36,34},{153,150,145}};
    for(int i=0;i<4;i++){
        if(glass&&(i==1||i==2)) continue;
        const auto& mesh=meshes[i];
        for(int j=0;j<mesh.indexCount;j+=3){
            const auto ia=mesh.indices[j],ib=mesh.indices[j+1],ic=mesh.indices[j+2];
            const auto& a=positions[i][ia];
            const auto& b=positions[i][ib];
            const auto& c=positions[i][ic];
            const bool useArt=i==1&&artwork.pixels&&
                (mesh.vertices[ia].normal.z+mesh.vertices[ib].normal.z+mesh.vertices[ic].normal.z)>.95f;
            raster(a,b,c,width,height,[&](int x,int y,float u,float v,float w){
                u*=a.reciprocalDepth;v*=b.reciprocalDepth;w*=c.reciprocalDepth;
                const auto weight=1.f/(u+v+w);
                u*=weight;v*=weight;w*=weight;
                const float z=a.z*u+b.z*v+c.z*w;
                const auto id=y*width+x;
                if(z<=depth[id]) return;
                depth[id]=z;
                const float s=a.u*u+b.u*v+c.u*w,t=a.v*u+b.v*v+c.v*w;
                Vec3 color=useArt?sample(artwork,wrap(2*s),wrap(t),colors[i]):
                    sample(mesh.color,wrap(s),wrap(t),colors[i]);
                if(lights) {
                    const Vec3 n=normalized(add(add(multiply(a.normal,u),multiply(b.normal,v)),multiply(c.normal,w)));
                    const Vec3 position=add(add(multiply(a.position,u),multiply(b.position,v)),multiply(c.position,w));
                    const float visible=(i==1||i==2)?visibility(position):1.f;
                    // The existing SDEC preview already supplies the effect's view response.
                    // Shared stock lighting is applied to the hardware and shadowed onto the deck.
                    const float shade=useArt?(.93f*visible+.07f):
                        (.48f+.47f*sat(dot(n,light))*visible+.18f*sat(dot(n,fill)));
                    const Vec3 eye=normalized({-position.x,-position.y,far-position.z});
                    const Vec3 halfway=normalized(add(light,eye));
                    const float gloss=useArt?0.f:std::pow(sat(dot(n,halfway)),i==3?27.f:58.f)*(i==3?38.f:15.f);
                    color=add(multiply(color,shade),{gloss,gloss*.97f,gloss*.91f});
                    if(i==0) color={color.x*1.19f,color.y*1.06f,color.z*.86f};
                    if(i==3) color=multiply(color,.90f);
                }
                auto* rgba=output+id*4;
                rgba[0]=std::uint8_t(std::clamp(color.x,0.f,255.f));
                rgba[1]=std::uint8_t(std::clamp(color.y,0.f,255.f));
                rgba[2]=std::uint8_t(std::clamp(color.z,0.f,255.f));
                rgba[3]=255;
            });
        }
    }
    if(!glass) return 1;

    const auto blend=[](std::uint8_t* dest,Vec3 rgb,float alpha) {
        const float old=dest[3]/255.f*(1-alpha);
        const float total=alpha+old;
        if(total<=0.f) return;
        const float channels[]={rgb.x,rgb.y,rgb.z};
        for(int c=0;c<3;c++) dest[c]=std::uint8_t(std::clamp((channels[c]*alpha+dest[c]*old)/total,0.f,255.f));
        dest[3]=std::uint8_t(total*255.f);
    };
    const auto surface=[&](const Section& section,auto pixel) {
        std::vector<Projected> projected;
        projected.reserve(section.vertexCount);
        for(int i=0;i<section.vertexCount;i++) projected.push_back(project(section.vertices[i]));
        for(int j=0;j<section.indexCount;j+=3) {
            const auto& a=projected[section.indices[j]];
            const auto& b=projected[section.indices[j+1]];
            const auto& c=projected[section.indices[j+2]];
            raster(a,b,c,width,height,[&](int x,int y,float u,float v,float w){
                const float au=u*a.reciprocalDepth, bv=v*b.reciprocalDepth, cw=w*c.reciprocalDepth;
                const float inv=1.f/(au+bv+cw);
                u=au*inv; v=bv*inv; w=cw*inv;
                const auto position=add(add(multiply(a.position,u),multiply(b.position,v)),multiply(c.position,w));
                const auto normal=normalized(add(add(multiply(a.normal,u),multiply(b.normal,v)),multiply(c.normal,w)));
                pixel(y*width+x,position,normal,a.u*u+b.u*v+c.u*w,a.v*u+b.v*v+c.v*w);
            });
        }
    };
    std::vector<float> shellDepth(depth.size(),-std::numeric_limits<float>::infinity());
    std::vector<std::uint8_t> shellPixels(depth.size()*4);
    const auto shell=[&](int id,Vec3 position,Vec3 normal,float,float) {
        if(position.z<=depth[id]||position.z<=shellDepth[id]) return;
        shellDepth[id]=position.z;
        const auto eye=normalized(Vec3{-position.x,-position.y,far-position.z});
        if(dot(eye,normal)<0) normal=multiply(normal,-1.f);
        const float facing=sat(dot(eye,normal));
        const float fresnel=std::pow(1.f-facing,3.f);
        const auto reflect=add(multiply(normal,2.f*facing),multiply(eye,-1.f));
        const float width=.12f+.38f*optics->roughness;
        const float strip=(reflect.x+.26f)/width;
        const float length=(reflect.y-.29f)/(.30f+.30f*optics->roughness);
        const float highlight=lights ? sat(optics->reflection*std::exp(-strip*strip-length*length)
            *(.72f-.40f*optics->roughness))*visibility(position) : 0.f;
        const float tint=optics->tintStrength;
        const float frost=optics->frosted ? optics->haze : .65f*optics->haze;
        const float alpha=sat(.13f+.66f*frost+.72f*fresnel+.40f*highlight);
        const float base=58.f+96.f*frost+100.f*fresnel+140.f*highlight;
        auto* pixel=shellPixels.data()+id*4;
        const float channels[]={optics->tint.x,optics->tint.y,optics->tint.z};
        for(int c=0;c<3;c++) pixel[c]=std::uint8_t(std::clamp(base*(1-.45f*tint*(1-channels[c])),0.f,255.f));
        pixel[3]=std::uint8_t(alpha*255.f);
    };
    surface(glass[0],shell);
    surface(glass[1],shell);

    if(artwork.pixels) {
        std::vector<float> insertDepth(depth);
        const Texture alphaTexture=glass[2].color;
        surface(glass[2],[&](int id,Vec3 position,Vec3,float u,float v){
            if(position.z<=insertDepth[id]||position.z>shellDepth[id]+.0005f) return;
            const float alpha=sample(alphaTexture,u,v,{255,255,255}).x/255.f;
            if(alpha<=0.f) return;
            insertDepth[id]=position.z;
            auto color=multiply(sample(artwork,u,v,{0,0,0}),1.f/alpha);
            if(lights) color=multiply(color,.23f+.77f*visibility(position));
            const float tint=optics->tintStrength*.32f;
            color={color.x*(1-tint*(1-optics->tint.x)),
                   color.y*(1-tint*(1-optics->tint.y)),
                   color.z*(1-tint*(1-optics->tint.z))};
            blend(output+id*4,color,alpha);
        });
    }
    for(std::size_t i=0;i<depth.size();i++) {
        const auto* pixel=shellPixels.data()+i*4;
        if(pixel[3]) blend(output+i*4,{float(pixel[0]),float(pixel[1]),float(pixel[2])},pixel[3]/255.f);
    }
    return 1;
} catch (...) { return 0; }

extern "C" __declspec(dllexport) int render_stock_board(const Section* meshes,Texture artwork,
        int width,int height,float yaw,float pitch,float framing,float centerX,float centerY,int lights,
        std::uint8_t* output) noexcept {
    return render_board(meshes,artwork,width,height,yaw,pitch,framing,centerX,centerY,lights,output,nullptr,nullptr);
}

extern "C" __declspec(dllexport) int render_glass_board(const Section* meshes,Texture artwork,
        int width,int height,float yaw,float pitch,float framing,float centerX,float centerY,int lights,
        std::uint8_t* output,const Section* glass,const GlassOptics* optics) noexcept {
    if(!glass||!optics) return 0;
    return render_board(meshes,artwork,width,height,yaw,pitch,framing,centerX,centerY,lights,output,glass,optics);
}
