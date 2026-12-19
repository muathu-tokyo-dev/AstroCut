"""Opt-in SDR Rec.709, square working pixels and field-aware source sampling."""
from fractions import Fraction


def enabled(pr):
    return bool(pr.settings.get("sdr709")) and pr.settings.get("color_space","Rec. 709") == "Rec. 709"


def par(pr):
    if not enabled(pr):
        return Fraction(1)
    key = pr.settings.get("par","").split(" (")[0]
    return {"D1/DV NTSC": Fraction(10,11), "D1/DV NTSC Widescreen 16:9": Fraction(40,33),
            "D1/DV PAL": Fraction(1094,1000), "D1/DV PAL Widescreen 16:9": Fraction(14587,10000),
            "Anamorphic 2:1": Fraction(2), "HD Anamorphic 1080": Fraction(4,3),
            "DVCPRO HD": Fraction(3,2)}.get(key, Fraction(1))


def source_par(m):
    try:
        value = Fraction(m.video_format.get("sample_aspect_ratio","1:1").replace(":","/"))
        return float(value) if .1 <= value <= 10 else 1.
    except (ValueError, ZeroDivisionError, AttributeError):
        return 1.


def fields(m):
    if m.field_mode != "None":
        return "tff" if m.field_mode.startswith("Upper") else "bff"
    return {"tt":"tff","bt":"tff","bb":"bff","tb":"bff"}.get(m.video_format.get("field_order"))


def reader(m):
    from .render import PipeReader
    order = fields(m)
    tags = m.video_format
    matrix = {"bt470bg":"bt601","smpte170m":"bt601","bt709":"bt709"}.get(tags.get("color_space"),"bt709")
    rng = "full" if tags.get("color_range") == "pc" else "limited"
    rate = (m.native_fps or m.fps) * (2 if order else 1)
    obj = PipeReader(m.path,m.width,m.height,rate,None)
    obj.filters = (f"bwdif=mode=send_field:parity={order}:deint=all," if order else "")
    obj.filters += f"fps={rate},scale={obj.w}:{obj.h}:in_color_matrix={matrix}:in_range={rng}:out_range=full"
    return obj


def output(pr, fmt, rate, hw, height):
    if not enabled(pr):
        return [], [], None
    if fmt not in ("mp4_h264","mov_prores","mp4_hevc"):
        raise ValueError("Choose H.264, HEVC or ProRes for managed SDR output.")
    order = {"Upper Field First":"tff","Lower Field First":"bff"}.get(pr.settings.get("fields"))
    vf = [f"setsar={par(pr)}:max=10000"]
    args = ["-colorspace","bt709","-color_trc","bt709","-color_primaries","bt709","-color_range","tv"]
    if order:
        if hw or fmt != "mp4_h264" or abs(rate-pr.clock.fps)>.001 or height%4:
            raise ValueError("Interlaced SDR requires software H.264, sequence frame rate and height divisible by four.")
        vf.append("setfield="+order)
        args.extend(["-flags","+ilme+ildct","-x264-params",order+"=1"])
    vf.append("scale=iw:ih:in_range=full:out_range=limited:out_color_matrix=bt709"
              + (":interl=1" if order else ""))
    vf.append("setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=limited")
    return vf,args,order
