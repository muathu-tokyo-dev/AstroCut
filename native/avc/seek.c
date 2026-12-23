/* Private software decode bridge. No AV structs cross the DLL boundary.
 * The caller owns demuxing, validation, cancellation and BGR conversion.
 * Each Seek instance belongs to one serial reader. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <mimalloc.h>
#include <libavutil/intreadwrite.h>
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>

#define API __declspec(dllexport)
typedef struct {
    AVCodecContext *ctx;
    AVPacket *packet;
    AVFrame *frame;
    int width, height;
} Seek;

API void seek_trim(void)
{
    mi_collect(true);
}

API void seek_close(Seek *s)
{
    if (s) {
        av_frame_free(&s->frame);
        av_packet_free(&s->packet);
        avcodec_free_context(&s->ctx);
        free(s);
    }
}

API Seek *seek_open(const uint8_t *config, int size, int width, int height, int threads)
{
    const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_H264);
    if (!codec || !config || size < 7 || size > 1048576 || width <= 0 || height <= 0 ||
        ((width | height) & 1) || (int64_t)width * height > 2560 * 1440 ||
        threads < 1 || threads > 16)
        return NULL;
    Seek *s = calloc(1, sizeof(*s));
    if (!s)
        return NULL;
    s->ctx = avcodec_alloc_context3(codec);
    s->frame = av_frame_alloc();
    s->packet = av_packet_alloc();
    if (!s->ctx || !s->frame || !s->packet)
        goto fail;
    AVCodecContext *c = s->ctx;
    c->extradata = av_mallocz(size + AV_INPUT_BUFFER_PADDING_SIZE);
    if (!c->extradata)
        goto fail;
    memcpy(c->extradata, config, size);
    c->extradata_size = size;
    c->width = s->width = width;
    c->height = s->height = height;
    c->max_pixels = 4096 * 2160;
    c->thread_count = threads;
    c->thread_type = FF_THREAD_FRAME;
    if (avcodec_open2(c, codec, NULL) < 0)
        goto fail;
    return s;
fail:
    seek_close(s);
    return NULL;
}

API void seek_reset(Seek *s)
{
    av_frame_unref(s->frame);
    avcodec_flush_buffers(s->ctx);
}

/* Accept one complete access unit starting at macroblock zero. Keep
 * multi-slice sources, parameter changes and uncommon NALs on PyAV. */
static int single_slice(const uint8_t *data, int size)
{
    int slices = 0;
    while (size >= 5) {
        uint32_t len = AV_RB32(data);
        if (!len || len > (uint32_t)(size - 4) || (data[4] & 128))
            return 0;
        switch (data[4] & 31) {
        case 1: case 5:
            if (len < 2 || !(data[5] & 128) || ++slices != 1)
                return 0;
            break;
        case 6: case 9: case 12:
            break;
        default:
            return 0;
        }
        data += len + 4;
        size -= len + 4;
    }
    return !size && slices == 1;
}

static int seek_send(Seek *s, const uint8_t *data, int size, int64_t pts, int64_t dts)
{
    if (!size)
        return avcodec_send_packet(s->ctx, NULL);
    AVPacket *p = s->packet;
    if (!data || size < 0 || size > 67108864 ||
        !single_slice(data, size) || av_new_packet(p, size) < 0)
        return -1;
    memcpy(p->data, data, size);
    p->pts = pts;
    p->dts = dts;
    int rc = avcodec_send_packet(s->ctx, p);
    av_packet_unref(p);
    return rc;
}

/* 0 requires another packet, 1 exposes a frame until the next receive/reset. */
API int seek_receive(Seek *s, int64_t *pts, int *color)
{
    AVFrame *f = s->frame;
    int rc = avcodec_receive_frame(s->ctx, f);
    if (rc == AVERROR(EAGAIN) || rc == AVERROR_EOF)
        return 0;
    if (rc < 0 || f->pts == AV_NOPTS_VALUE || f->format != AV_PIX_FMT_YUV420P ||
        f->width != s->width || f->height != s->height || f->decode_error_flags ||
        (f->flags & (AV_FRAME_FLAG_CORRUPT | AV_FRAME_FLAG_INTERLACED)) ||
        av_frame_get_side_data(f, AV_FRAME_DATA_DISPLAYMATRIX))
        return -1;
    *pts = f->pts;
    color[0] = f->colorspace;
    color[1] = f->color_range;
    return 1;
}

/* One FFI call per packet during the walk from the IDR. */
API int seek_feed(Seek *s, const uint8_t *data, int size, int64_t pts,
                  int64_t dts, int64_t target, int64_t *out, int *color)
{
    if (seek_send(s, data, size, pts, dts) < 0)
        return -1;
    int rc;
    do {
        rc = seek_receive(s, out, color);
    } while (rc > 0 && *out < target);
    return rc;
}

/* Copy only requested frames. Frame threads may still hold the source. */
API int seek_copy(Seek *s, uint8_t **dst, const int *stride)
{
    if (!s->frame->data[0])
        return -1;
    for (int i = 0; i < 3; i++) {
        const int width = s->width >> !!i, height = s->height >> !!i;
        if (!dst[i] || stride[i] < width)
            return -1;
        av_image_copy_plane(dst[i], stride[i], s->frame->data[i],
                            s->frame->linesize[i], width, height);
    }
    return 0;
}
