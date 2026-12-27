// D3D11 compute -> hardware AVFrame -> compressed packets. No raw CPU frames.
// FFmpeg is already loaded by PyAV. Resolve only against those exact modules.
#include <windows.h>
#include <d3d11.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext_d3d11va.h>
#include <libavutil/opt.h>
}

#define EXPORT extern "C" __declspec(dllexport)
#define UTIL(F) F(avutil_version) F(av_hwdevice_ctx_alloc) F(av_hwdevice_ctx_init) \
    F(av_hwdevice_ctx_create_derived) F(av_hwframe_ctx_alloc) F(av_hwframe_ctx_init) \
    F(av_hwframe_ctx_create_derived) F(av_hwframe_get_buffer) F(av_hwframe_map) F(av_buffer_ref) F(av_buffer_unref) \
    F(av_frame_alloc) F(av_frame_free) F(av_frame_unref) F(av_opt_set)
#define CODEC(F) F(avcodec_version) F(avcodec_find_encoder_by_name) F(avcodec_alloc_context3) \
    F(avcodec_open2) F(avcodec_send_frame) F(avcodec_receive_packet) \
    F(av_packet_alloc) F(av_packet_unref) F(av_packet_free) F(avcodec_free_context)
#define CHECK(expression) do { int rc = (expression); if (rc < 0) return rc; } while (0)

struct Session {
#define DECLARE(f) decltype(&::f) f;
    UTIL(DECLARE)
    CODEC(DECLARE)
    ID3D11DeviceContext *context;
    ID3D11Texture2D *nv12;
    ID3D11UnorderedAccessView *planes[2];
    ID3D11ComputeShader *shader;
    AVBufferRef *device, *derived, *frames, *input;
    AVCodecContext *encoder;
    AVPacket *packet;
    AVFrame *frame, *mapped;
    int width, height;
    bool qsv;

    int bind(HMODULE util, HMODULE codec) {
#define GET(mod, f) if (!(f = reinterpret_cast<decltype(f)>(GetProcAddress(mod, #f)))) return -1;
#define U(f) GET(util, f)
#define C(f) GET(codec, f)
        UTIL(U)
        CODEC(C)
        if (avcodec_version() >> 16 != LIBAVCODEC_VERSION_MAJOR ||
            avutil_version() >> 16 != LIBAVUTIL_VERSION_MAJOR ||
            (avcodec_version() >> 8) < (LIBAVCODEC_VERSION_INT >> 8) ||
            (avutil_version() >> 8) < (LIBAVUTIL_VERSION_INT >> 8)) return -2;
        return 0;
    }

    int surfaces(ID3D11Device *gpu, const void *code, size_t length) {
        gpu->GetImmediateContext(&context);
        CHECK(gpu->CreateComputeShader(code, length, nullptr, &shader));
        D3D11_TEXTURE2D_DESC tex = {};
        tex.Width = width;
        tex.Height = height;
        tex.MipLevels = tex.ArraySize = tex.SampleDesc.Count = 1;
        tex.Format = DXGI_FORMAT_NV12;
        tex.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
        CHECK(gpu->CreateTexture2D(&tex, nullptr, &nv12));
        for (int i = 0; i < 2; ++i) {
            D3D11_UNORDERED_ACCESS_VIEW_DESC desc = {};
            desc.ViewDimension = D3D11_UAV_DIMENSION_TEXTURE2D;
            desc.Format = i ? DXGI_FORMAT_R8G8_UNORM : DXGI_FORMAT_R8_UNORM;
            CHECK(gpu->CreateUnorderedAccessView(nv12, &desc, &planes[i]));
        }

        device = av_hwdevice_ctx_alloc(AV_HWDEVICE_TYPE_D3D11VA);
        if (!device) return -3;
        auto hw = reinterpret_cast<AVHWDeviceContext *>(device->data);
        gpu->AddRef();
        static_cast<AVD3D11VADeviceContext *>(hw->hwctx)->device = gpu;
        CHECK(av_hwdevice_ctx_init(device));
        if (qsv) {
            CHECK(av_hwdevice_ctx_create_derived(&derived, AV_HWDEVICE_TYPE_QSV, device, 0));
        }
        frames = av_hwframe_ctx_alloc(device);
        if (!frames) return -4;
        auto pool = reinterpret_cast<AVHWFramesContext *>(frames->data);
        pool->format = AV_PIX_FMT_D3D11;
        pool->sw_format = AV_PIX_FMT_NV12;
        pool->width = qsv ? (width + 31) & ~31 : width;
        pool->height = qsv ? (height + 31) & ~31 : height;
        pool->initial_pool_size = qsv ? 16 : 0;
        // Intel drivers can reject arrays of NV12 render targets. Allocate
        // decoder-bound slices and derive the QSV views on the same device.
        if (qsv) static_cast<AVD3D11VAFramesContext *>(pool->hwctx)->BindFlags = D3D11_BIND_DECODER;
        CHECK(av_hwframe_ctx_init(frames));
        if (qsv) {
            input = frames;
            frames = nullptr;
            CHECK(av_hwframe_ctx_create_derived(&frames, AV_PIX_FMT_QSV, derived, input, AV_HWFRAME_MAP_READ));
        }
        return 0;
    }

    int submit(ID3D11ShaderResourceView *source, int64_t pts) {
        if (!source) return avcodec_send_frame(encoder, nullptr);
        av_frame_unref(mapped);
        av_frame_unref(frame);
        AVFrame *target = qsv ? mapped : frame;
        CHECK(av_hwframe_get_buffer(qsv ? input : frames, target, 0));
        if (qsv) {
            frame->format = AV_PIX_FMT_QSV;
            frame->hw_frames_ctx = av_buffer_ref(frames);
            if (!frame->hw_frames_ctx) return -11;
            CHECK(av_hwframe_map(frame, mapped, AV_HWFRAME_MAP_READ));
        }
        auto dest = reinterpret_cast<ID3D11Texture2D *>(target->data[0]);
        if (!dest) return -5;
        ID3D11Device *a, *b;
        dest->GetDevice(&a);
        context->GetDevice(&b);
        bool same = a == b;
        a->Release();
        b->Release();
        if (!same) return -6;

        context->CSSetShader(shader, nullptr, 0);
        context->CSSetShaderResources(0, 1, &source);
        context->CSSetUnorderedAccessViews(0, 2, planes, nullptr);
        context->Dispatch((width + 31) / 32, (height + 31) / 32, 1);
        ID3D11UnorderedAccessView *empty[2] = {};
        context->CSSetUnorderedAccessViews(0, 2, empty, nullptr);
        source = nullptr;
        context->CSSetShaderResources(0, 1, &source);
        D3D11_BOX box = {0, 0, 0, UINT(width), UINT(height), 1};
        UINT slice = UINT(reinterpret_cast<uintptr_t>(target->data[1]));
        context->CopySubresourceRegion(dest, slice, 0, 0, 0, nv12, 0, &box);
        av_frame_unref(mapped);
        frame->pts = pts;
        frame->width = width;
        frame->height = height;
        return avcodec_send_frame(encoder, frame);
    }

    void clear() {
        if (packet) av_packet_free(&packet);
        if (encoder) avcodec_free_context(&encoder);
        if (mapped) av_frame_free(&mapped);
        if (frame) av_frame_free(&frame);
        if (frames) av_buffer_unref(&frames);
        if (input) av_buffer_unref(&input);
        if (derived) av_buffer_unref(&derived);
        if (device) av_buffer_unref(&device);
        for (auto p : planes) if (p) p->Release();
        if (nv12) nv12->Release();
        if (shader) shader->Release();
        if (context) context->Release();
    }
};

EXPORT int astro_open(Session **out, HMODULE util, HMODULE codec, ID3D11Device *gpu,
                      const void *shader, size_t length, const char *name,
                      int w, int h, int num, int den, const char **options) {
    Session *s = *out = static_cast<Session *>(calloc(1, sizeof(Session)));
    if (!s) return -7;
    CHECK(s->bind(util, codec));
    s->width = w;
    s->height = h;
    s->qsv = strstr(name, "_qsv") != nullptr;
    auto impl = s->avcodec_find_encoder_by_name(name);
    if (!impl) return -8;
    CHECK(s->surfaces(gpu, shader, length));
    auto enc = s->encoder = s->avcodec_alloc_context3(impl);
    s->packet = s->av_packet_alloc();
    s->frame = s->av_frame_alloc();
    s->mapped = s->av_frame_alloc();
    if (!enc || !s->packet || !s->frame || !s->mapped) return -9;
    enc->width = w;
    enc->height = h;
    enc->framerate = {num, den};
    enc->time_base = {den, num};
    enc->pix_fmt = s->qsv ? AV_PIX_FMT_QSV : AV_PIX_FMT_D3D11;
    enc->hw_frames_ctx = s->av_buffer_ref(s->frames);
    if (!enc->hw_frames_ctx) return -10;
    enc->max_b_frames = 0;  // elementary stream is muxed in presentation order
    for (; *options; options += 2)
        CHECK(s->av_opt_set(enc, options[0], options[1], AV_OPT_SEARCH_CHILDREN));
    return s->avcodec_open2(enc, impl, nullptr);
}

EXPORT int astro_send(Session *s, ID3D11ShaderResourceView *view, int64_t pts) {
    return s->submit(view, pts);
}

EXPORT int astro_receive(Session *s, uint8_t **data, int64_t *pts, int *key) {
    s->av_packet_unref(s->packet);
    int rc = s->avcodec_receive_packet(s->encoder, s->packet);
    if (rc == AVERROR(EAGAIN)) return 0;
    if (rc < 0) return rc;
    *data = s->packet->data;
    *pts = s->packet->pts;
    *key = !!(s->packet->flags & AV_PKT_FLAG_KEY);
    return s->packet->size;
}

EXPORT void astro_close(Session *s) {
    if (s) {
        s->clear();
        free(s);
    }
}
