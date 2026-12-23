// Optional Direct3D 11 compute. One object per calling thread and raster size.
#define NOMINMAX
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstring>
#include <new>
#include "api.hpp"

namespace {
using Microsoft::WRL::ComPtr;
constexpr char shader[] = R"(
StructuredBuffer<uint> source : register(t0);
StructuredBuffer<uint> matte : register(t1);
RWStructuredBuffer<uint> dest : register(u0);
cbuffer Params : register(b0) { uint count, flags, pad1, pad2; };
[numthreads(256,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    uint i = id.x;
    if (i >= count) return;
    uint v = matte[i];
    uint a = (flags & 1) ? (19*(v&255) + 183*((v>>8)&255) +
                             54*((v>>16)&255) + 128)>>8 : v>>24;
    if (flags & 2) a = 255-a;
    uint4 shift = uint4(0,8,16,24);
    uint4 px = (((source[i] >> shift) & 255)*a+127)/255;
    dest[i] = px.x | (px.y<<8) | (px.z<<16) | (px.w<<24);
}
)";

struct Matte {
    ComPtr<ID3D11Device> dev;
    ComPtr<ID3D11DeviceContext> ctx;
    ComPtr<ID3D11ComputeShader> program;
    ComPtr<ID3D11Buffer> src, key, out, readback, params;
    ComPtr<ID3D11ShaderResourceView> a, b;
    ComPtr<ID3D11UnorderedAccessView> target;
    UINT count = 0;

    bool init(UINT n) {
        count = n;
        D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
        if (FAILED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0,
                   &level, 1, D3D11_SDK_VERSION, &dev, nullptr, &ctx))) return false;
        ComPtr<ID3DBlob> code;
        if (FAILED(D3DCompile(shader, sizeof(shader)-1, nullptr, nullptr, nullptr,
                   "main", "cs_5_0", D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &code, nullptr)) ||
            FAILED(dev->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(),
                                            nullptr, &program))) return false;
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth = n*4;
        desc.Usage = D3D11_USAGE_DEFAULT;
        desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        desc.MiscFlags = D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        desc.StructureByteStride = 4;
        if (FAILED(dev->CreateBuffer(&desc,nullptr,&src)) ||
            FAILED(dev->CreateBuffer(&desc,nullptr,&key)) ||
            FAILED(dev->CreateShaderResourceView(src.Get(),nullptr,&a)) ||
            FAILED(dev->CreateShaderResourceView(key.Get(),nullptr,&b))) return false;
        desc.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
        if (FAILED(dev->CreateBuffer(&desc,nullptr,&out)) ||
            FAILED(dev->CreateUnorderedAccessView(out.Get(),nullptr,&target))) return false;
        desc = {};
        desc.ByteWidth = n*4;
        desc.Usage = D3D11_USAGE_STAGING;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (FAILED(dev->CreateBuffer(&desc,nullptr,&readback))) return false;
        desc = {};
        desc.ByteWidth = 16;
        desc.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        if (FAILED(dev->CreateBuffer(&desc,nullptr,&params))) return false;
        ID3D11ShaderResourceView* inputs[] = {a.Get(),b.Get()};
        ctx->CSSetShader(program.Get(),nullptr,0);
        ctx->CSSetShaderResources(0,2,inputs);
        ctx->CSSetUnorderedAccessViews(0,1,target.GetAddressOf(),nullptr);
        ctx->CSSetConstantBuffers(0,1,params.GetAddressOf());
        return true;
    }
};
}

AC_API Matte* ac_gpu_open(UINT n) noexcept {
    if (!n || n > 4096*2160) return nullptr;
    auto* m = new(std::nothrow) Matte;
    if (m && m->init(n)) return m;
    delete m;
    return nullptr;
}

AC_API int ac_gpu_run(Matte* m, Byte* dst, const Byte* key, UINT n, UINT flags) noexcept {
    if (!m || !dst || !key || n != m->count || flags > 3) return 0;
    auto* ctx = m->ctx.Get();
    UINT data[] = {n,flags,0,0};
    ctx->UpdateSubresource(m->params.Get(),0,nullptr,data,0,0);
    ctx->UpdateSubresource(m->src.Get(),0,nullptr,dst,0,0);
    ctx->UpdateSubresource(m->key.Get(),0,nullptr,key,0,0);
    ctx->Dispatch((n+255)/256,1,1);
    ctx->CopyResource(m->readback.Get(),m->out.Get());
    D3D11_MAPPED_SUBRESOURCE map{};
    if (FAILED(ctx->Map(m->readback.Get(),0,D3D11_MAP_READ,0,&map))) return 0;
    // Commit only after successful readback. A failed call can retry on CPU.
    bool ok = SUCCEEDED(m->dev->GetDeviceRemovedReason());
    if (ok) std::memcpy(dst,map.pData,n*4);
    ctx->Unmap(m->readback.Get(),0);
    return ok;
}

AC_API void ac_gpu_close(Matte* m) noexcept { delete m; }
