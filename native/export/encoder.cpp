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
#define UTIL(F) F(avutil_version) F(av_mallocz) F(av_hwdevice_ctx_create) F(av_hwdevice_ctx_alloc) F(av_hwdevice_ctx_init) \
    F(av_hwdevice_ctx_create_derived) F(av_hwframe_ctx_alloc) F(av_hwframe_ctx_init) \
    F(av_hwframe_ctx_create_derived) F(av_hwframe_get_buffer) F(av_hwframe_map) F(av_buffer_ref) F(av_buffer_unref) \
    F(av_frame_alloc) F(av_frame_free) F(av_frame_unref) F(av_opt_set)
#define CODEC(F) F(avcodec_version) F(avcodec_get_hw_frames_parameters) F(avcodec_find_decoder_by_name) F(avcodec_flush_buffers) \
    F(avcodec_send_packet) F(avcodec_receive_frame) F(av_new_packet) F(avcodec_find_encoder_by_name) F(avcodec_alloc_context3) \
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
    AVCodecContext *codec_ctx;
    AVPacket *packet;
    AVFrame *frame, *mapped;
    int width, height;
    bool qsv, ten;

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
        if (length) {
            CHECK(gpu->CreateComputeShader(code, length, nullptr, &shader));
            D3D11_TEXTURE2D_DESC tex = {};
            tex.Width = width;
            tex.Height = height;
            tex.MipLevels = tex.ArraySize = tex.SampleDesc.Count = 1;
            tex.Format = ten ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
            tex.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
            CHECK(gpu->CreateTexture2D(&tex, nullptr, &nv12));
            for (int i = 0; i < 2; ++i) {
                D3D11_UNORDERED_ACCESS_VIEW_DESC desc = {};
                desc.ViewDimension = D3D11_UAV_DIMENSION_TEXTURE2D;
                desc.Format = ten ? (i ? DXGI_FORMAT_R16G16_UNORM : DXGI_FORMAT_R16_UNORM)
                                  : (i ? DXGI_FORMAT_R8G8_UNORM : DXGI_FORMAT_R8_UNORM);
                CHECK(gpu->CreateUnorderedAccessView(nv12, &desc, &planes[i]));
            }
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
        pool->sw_format = ten ? AV_PIX_FMT_P010 : AV_PIX_FMT_NV12;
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

    int submit(ID3D11ShaderResourceView *source, int64_t pts,
               ID3D11Texture2D *original = nullptr, UINT index = 0) {
        if (!source && !original) return avcodec_send_frame(codec_ctx, nullptr);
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

        D3D11_BOX box = {0, 0, 0, UINT(width), UINT(height), 1};
        UINT slice = UINT(reinterpret_cast<uintptr_t>(target->data[1]));
        if (original) {
            D3D11_TEXTURE2D_DESC desc;
            original->GetDesc(&desc);
            const DXGI_FORMAT expected = ten ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
            if (desc.Format != expected || desc.MipLevels != 1 || desc.Width < UINT(width) ||
                desc.Height < UINT(height) || index >= desc.ArraySize) return -12;
            context->CopySubresourceRegion(dest, slice, 0, 0, 0, original, index, &box);
        } else {
            context->CSSetShader(shader, nullptr, 0);
            context->CSSetShaderResources(0, 1, &source);
            context->CSSetUnorderedAccessViews(0, 2, planes, nullptr);
            context->Dispatch((width + 31) / 32, (height + 31) / 32, 1);
            ID3D11UnorderedAccessView *empty[2] = {};
            context->CSSetUnorderedAccessViews(0, 2, empty, nullptr);
            source = nullptr;
            context->CSSetShaderResources(0, 1, &source);
            context->CopySubresourceRegion(dest, slice, 0, 0, 0, nv12, 0, &box);
        }
        av_frame_unref(mapped);
        frame->pts = pts;
        frame->color_trc = codec_ctx->color_trc;
        frame->color_primaries = codec_ctx->color_primaries;
        frame->colorspace = codec_ctx->colorspace;
        frame->color_range = codec_ctx->color_range;
        frame->width = width;
        frame->height = height;
        return avcodec_send_frame(codec_ctx, frame);
    }

    void clear() {
        if (packet) av_packet_free(&packet);
        if (codec_ctx) avcodec_free_context(&codec_ctx);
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

EXPORT int astro_open_v2(Session **out, HMODULE util, HMODULE codec, ID3D11Device *gpu,
                      const void *shader, size_t length, const char *name,
                      int w, int h, int num, int den, const char **options, int bframes, int depth, int trc) {
    Session *s = *out = static_cast<Session *>(calloc(1, sizeof(Session)));
    if (!s) return -7;
    CHECK(s->bind(util, codec));
    s->width = w;
    s->height = h;
    s->ten = depth == 10;
    s->qsv = strstr(name, "_qsv") != nullptr;
    auto impl = s->avcodec_find_encoder_by_name(name);
    if (!impl) return -8;
    CHECK(s->surfaces(gpu, shader, length));
    auto enc = s->codec_ctx = s->avcodec_alloc_context3(impl);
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
    enc->max_b_frames = bframes;
    if (s->ten && !trc) {
        enc->color_range = AVCOL_RANGE_MPEG;
        enc->color_trc = AVCOL_TRC_BT709;
        enc->colorspace = AVCOL_SPC_BT709;
        enc->color_primaries = AVCOL_PRI_BT709;
    }
    if (trc) {
        enc->color_range = AVCOL_RANGE_MPEG;
        enc->color_trc = static_cast<AVColorTransferCharacteristic>(trc);
        enc->colorspace = AVCOL_SPC_BT2020_NCL;
        enc->color_primaries = AVCOL_PRI_BT2020;
    }
    for (; *options; options += 2)
        CHECK(s->av_opt_set(enc, options[0], options[1], AV_OPT_SEARCH_CHILDREN));
    return s->avcodec_open2(enc, impl, nullptr);
}

EXPORT int astro_send(Session *s, ID3D11ShaderResourceView *view, int64_t pts) {
    return s->submit(view, pts);
}

EXPORT int astro_copy10(Session *s, ID3D11Texture2D *texture, int slice, int64_t pts) {
    if (!s->ten || !texture || slice < 0) return -12;
    return s->submit(nullptr, pts, texture, slice);
}

EXPORT int astro_copy8(Session *s, ID3D11Texture2D *texture, int slice, int64_t pts) {
    if (s->ten || !texture || slice < 0) return -12;
    return s->submit(nullptr, pts, texture, slice);
}

EXPORT int astro_receive_v2(Session *s, uint8_t **data, int64_t *pts, int64_t *dts, int *key) {
    s->av_packet_unref(s->packet);
    int rc = s->avcodec_receive_packet(s->codec_ctx, s->packet);
    if (rc == AVERROR(EAGAIN)) return 0;
    if (rc < 0) return rc;
    *data = s->packet->data;
    *pts = s->packet->pts;
    *dts = s->packet->dts;
    *key = !!(s->packet->flags & AV_PKT_FLAG_KEY);
    return s->packet->size;
}

EXPORT void astro_close(Session *s) {
    if (s) {
        s->clear();
        free(s);
    }
}


// One AVHWDeviceContext per export. Demux stays with PyAV and passes compressed
// packets by value. Each decoder owns a frame until its next receive/seek.
static AVPixelFormat choose_surface(AVCodecContext *, const AVPixelFormat *formats) {
    for (; *formats != AV_PIX_FMT_NONE; ++formats)
        if (*formats == AV_PIX_FMT_D3D11) return *formats;
    return AV_PIX_FMT_NONE;
}

EXPORT int astro_device(Session **out, HMODULE util, HMODULE codec, ID3D11Device **gpu) {
    Session *s = *out = static_cast<Session *>(calloc(1, sizeof(Session)));
    if (!s) return -7;
    CHECK(s->bind(util, codec));
    CHECK(s->av_hwdevice_ctx_create(&s->device, AV_HWDEVICE_TYPE_D3D11VA, nullptr, nullptr, 0));
    auto hw = reinterpret_cast<AVHWDeviceContext *>(s->device->data);
    *gpu = static_cast<AVD3D11VADeviceContext *>(hw->hwctx)->device;
    return *gpu ? 0 : -13;
}

EXPORT int astro_decoder(Session **out, Session *host, const char *name,
                         const uint8_t *extra, int size, int num, int den, int w, int h) {
    if (size < 0 || size > 16777216 || num <= 0 || den <= 0) return -14;
    auto impl = host->avcodec_find_decoder_by_name(name);
    if (!impl) return -8;
    Session *s = *out = static_cast<Session *>(calloc(1, sizeof(Session)));
    if (!s) return -7;
#define INHERIT(f) s->f = host->f;
    UTIL(INHERIT)
    CODEC(INHERIT)
    auto dec = s->codec_ctx = s->avcodec_alloc_context3(impl);
    s->packet = s->av_packet_alloc();
    s->frame = s->av_frame_alloc();
    if (!dec || !s->packet || !s->frame) return -9;
    dec->hw_device_ctx = s->av_buffer_ref(host->device);
    if (!dec->hw_device_ctx) return -10;
    dec->get_format = choose_surface;
    dec->thread_count = 1;
    dec->pkt_timebase = {num, den};
    dec->width = w;
    dec->height = h;
    if (size) {
        dec->extradata = static_cast<uint8_t *>(s->av_mallocz(size + AV_INPUT_BUFFER_PADDING_SIZE));
        if (!dec->extradata) return -9;
        memcpy(dec->extradata, extra, size);
        dec->extradata_size = size;
    }
    return s->avcodec_open2(dec, impl, nullptr);
}

// Single-threaded preview owns only the current picture. It submits the
// D3D copy before the next receive, which unreferences that picture. Let
// libavcodec size its own DPB plus work surface, without the extra three
// downstream queue surfaces that automatic device setup normally adds.
// Export retains the default pool, including for delayed encoder input.
static AVPixelFormat preview_surface(AVCodecContext *ctx, const AVPixelFormat *formats) {
    AVPixelFormat fmt = choose_surface(ctx, formats);
    if (fmt != AV_PIX_FMT_D3D11 || !ctx->hw_device_ctx || ctx->hw_frames_ctx) return fmt;
    auto s = static_cast<Session *>(ctx->opaque);
    AVBufferRef *frames = nullptr;
    if (s && s->avcodec_get_hw_frames_parameters(ctx, ctx->hw_device_ctx, fmt, &frames) >= 0) {
        if (s->av_hwframe_ctx_init(frames) >= 0)
            ctx->hw_frames_ctx = frames;
        else
            s->av_buffer_unref(&frames);  // let the default allocator retry
    }
    return fmt;
}

// Called once after open and before submitting the first packet.
EXPORT void astro_preview_pool(Session *s) {
    s->codec_ctx->opaque = s;
    s->codec_ctx->get_format = preview_surface;
}

EXPORT int astro_feed(Session *s, const uint8_t *data, int size, int64_t pts, int64_t dts) {
    if (!size) return s->avcodec_send_packet(s->codec_ctx, nullptr);
    s->av_packet_unref(s->packet);
    CHECK(s->av_new_packet(s->packet, size));
    memcpy(s->packet->data, data, size);
    s->packet->pts = pts;
    s->packet->dts = dts;
    return s->avcodec_send_packet(s->codec_ctx, s->packet);
}

EXPORT int astro_decode(Session *s, int64_t *out) {
    AVFrame *f = s->frame;
    int rc = s->avcodec_receive_frame(s->codec_ctx, f);
    if (rc == AVERROR(EAGAIN)) return 0;
    if (rc < 0) return rc;
    if (f->format != AV_PIX_FMT_D3D11 || !f->hw_frames_ctx ||
        (f->flags & (AV_FRAME_FLAG_CORRUPT | AV_FRAME_FLAG_INTERLACED)) ||
        f->decode_error_flags || f->crop_left || f->crop_top) return -15;
    auto pool = reinterpret_cast<AVHWFramesContext *>(f->hw_frames_ctx->data);
    if (pool->sw_format != AV_PIX_FMT_NV12 && pool->sw_format != AV_PIX_FMT_P010) return -16;
    out[0] = reinterpret_cast<intptr_t>(f->data[0]);
    out[1] = reinterpret_cast<intptr_t>(f->data[1]);
    out[2] = f->best_effort_timestamp;
    out[3] = f->width;
    out[4] = f->height;
    out[5] = f->colorspace;
    out[6] = f->color_range;
    out[7] = f->color_trc;
    out[8] = f->color_primaries;
    out[9] = pool->sw_format == AV_PIX_FMT_P010 ? 10 : 8;
    return 1;
}

EXPORT void astro_flush(Session *s) {
    s->av_frame_unref(s->frame);
    s->avcodec_flush_buffers(s->codec_ctx);
}
