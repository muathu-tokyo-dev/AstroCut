"""Standalone D3D11 layer checks, called by gpu_hardware.py with its generated fixtures."""
import numpy as np

from editor import effects, gpu_preview, render
from editor.model import Clip, MASK_DEFAULT, Project, default_tracks


def verify_layers(fixtures, window, destroy, pixels):
    from types import SimpleNamespace
    from editor.gpu_composite import Mixer

    for count in range(1, 5):
        project = Project(width=1920, height=1080, fps=60, tracks=default_tracks(4, 2))
        for i, track in enumerate(list(project.visual_tracks_bottom_up())[:count]):
            m = fixtures[i % len(fixtures)]
            project.media[m.path] = m
            clip = Clip("video", track.id, 0., 1.8, path=m.path, in_point=.05*i, opacity=.58 if i else 1.)
            project.clips.append(clip)
        clip.mask = dict(MASK_DEFAULT, rotation=23., expansion=.01)
        clip.keyframes["mask:x"] = [[0., .3], [1.7, .71]]
        clip.keyframes["opacity"] = [[0., .84], [1.7, .45]]
        blur = effects.new_effect("gaussian_blur", "b")
        blur["mask"] = dict(MASK_DEFAULT, shape="rect", invert=True, rotation=-12.)
        clip.effects = [effects.new_effect("gamma", "g"), blur]
        clip.effects[0]["params"]["gamma"] = 1.25
        size = (960, 540)
        hwnd = window()
        streams = [gpu_preview.Stream() for _ in project.clips]
        renderer = render.Renderer()
        mix = None
        errors = []
        try:
            blur["params"]["blurriness"] = 32.
            assert gpu_preview.scene(renderer, project, 0., size) is None
            for i, frame in enumerate((0, 1, 2, 7, 11, 17, 20, 25, 31, 36, 38, 42)):
                t = frame / 60
                clip.mask.update(invert=bool(i%2), shape="rect" if i%3 == 0 else "ellipse")
                blur["params"].update(dimensions=("both", "h", "v")[i%3], repeat_edges=bool(i%2),
                                      blurriness=(0., 8., 20., 24.)[i%4])
                layers = gpu_preview.scene(renderer, project, t, size)
                assert len(layers) == count
                for j, (stream, layer) in enumerate(zip(streams, layers)):
                    stream.prepare(layer.media, layer.index, hwnd if j == 0 else None, size)
                    stream.presenter.convert(stream.frame, layer.curve)
                if mix is None:
                    mix = Mixer([s.presenter for s in streams])
                mix.draw(layers)
                p = mix.dest
                result = pixels(SimpleNamespace(dev=p.dev, ctx=p.ctx, copy=p.copy, width=p.width,
                                                height=p.height, output=mix.result))
                # Compare blending against the same decoded pixels, independently
                # of differences introduced by GPU vs CPU YUV resampling.
                expected = np.zeros_like(result, dtype=np.float32)
                expected[:, :, 3] = 255
                for stream, layer in zip(streams, layers):
                    raw = image = pixels(stream.presenter)
                    if layer.sigma >= .3:
                        params = dict(blurriness=2*layer.sigma, dimensions=layer.axes, repeat_edges=layer.repeat)
                        image = effects.gaussian_blur(raw, params, 1.)
                        if layer.blur_mask:
                            image = effects.blend_mask(raw, image, render.mask_alpha(*size, layer.blur_mask))
                    a = layer.opacity
                    if layer.mask:
                        a = a * render.mask_alpha(*size, layer.mask)[:, :, None].astype(np.float32)/255
                    expected = np.rint(image*a + expected*(1-image[:, :, 3:4]*(a/255)))
                diff = np.abs(result.astype(np.float32)-expected)
                assert diff.max() <= 4 and diff.mean() < .45 and result[:, :, 3].min() == 255, (
                    count, i, layer.sigma, diff.max(), diff.mean())
                q, cpu = renderer.render(project, t, *size)
                mae = np.abs(result[:, :, :3].astype(float)-cpu[:, :, 2::-1]).mean()
                assert mae < 3., (count, i, mae)
                errors.append((diff.max(), diff.mean(), mae))
            print("layers", count, "max delta, MAE, end-to-end MAE", np.max(errors, axis=0), flush=True)
        finally:
            for stream in streams:
                stream.close()
            renderer.clear()
            destroy(hwnd)


def verify_program(media, window, destroy, pixels, drain):
    """Test color on identical input pixels, then compare full composites."""
    from types import SimpleNamespace
    import cv2
    from editor import color
    from editor.gpu_composite import Mixer
    from editor.gpu_scopes import ScopeReader

    project = Project(width=1920, height=1080, fps=60)
    project.media[media.path] = media
    clip = Clip("video", project.tracks_of("video")[-1].id, 0., 1.8, path=media.path)
    project.clips.append(clip)
    renderer, stream = render.Renderer(), gpu_preview.Stream()
    size, hwnd = (960, 540), window()
    reader = None
    try:
        grades = [dict(exposure=.5, contrast=16, temperature=30, highlights=-14, shadows=33,
                       whites=9, blacks=-9, tint=3),
                  dict(curve_master=[[0,0],[.35,.5],[1,1]], wheel_midtones=[.04,-.02,.03]),
                  dict(saturation=70, vibrance=25, exposure=.1)]
        errors = []
        for frame in range(0, 60, 5):
            t = frame/60
            stream.prepare(media, frame, hwnd, size)
            p = stream.presenter
            p.convert(stream.frame, gpu_preview.IDENTITY)
            raw = pixels(p)[:, :, 2::-1].copy()
            for j, grade in enumerate(grades):
                clip.lumetri = grade
                layer = gpu_preview.scene(renderer, project, t, size)[0]
                p.convert(stream.frame, layer.curve)
                ref = color.apply_lumetri(raw, grade)
                diff = np.abs(pixels(p)[:, :, 2::-1].astype(np.int16) - ref)
                if j < 2:
                    assert diff.max() == 0
                else:
                    errors.append((float(diff.mean()), int(diff.max())))
        print("Lumetri max frame MAE and peak channel delta", np.max(errors, axis=0), flush=True)
        assert max(e[0] for e in errors) < 1 and max(e[1] for e in errors) <= 2

        clip.trans_in = dict(type="cross", dur=.5)
        clip.keyframes = {"rotation":[[0.,-18.], [1.,12.]], "pos_x":[[0.,.3], [1.,.7]]}
        clip.anchor_y, clip.scale = .44, .76
        clip.mask = dict(MASK_DEFAULT, rotation=12.)
        clip.effects = [effects.new_effect("gaussian_blur", "blur")]
        mix = Mixer([p])
        reader = ScopeReader(p, 4, True)
        errors = []
        for frame in (0, 1, 10, 15, 29, 30, 31, 40, 55):
            t = frame/60
            layers = gpu_preview.scene(renderer, project, t, size)
            stream.prepare(media, frame, hwnd, size)
            p.convert(stream.frame, layers[0].curve)
            mix.draw(layers)
            reader.submit(mix.result_view)
            drain(p)
            counts, image = reader.poll()
            output = pixels(SimpleNamespace(dev=p.dev, ctx=p.ctx, copy=p.copy,
                                            width=p.width, height=p.height, output=mix.result))
            reduced = cv2.resize(output[:, :, 2::-1], (360, reader.height), interpolation=cv2.INTER_AREA)
            assert np.max(np.abs(image[:, :, :3].astype(int) - reduced)) <= 1
            _check_counts(image[:, :, :3].copy(), counts)
            q, cpu = renderer.render(project, t, *size)
            errors.append(float(np.abs(output[:, :, :3].astype(float)-cpu[:, :, 2::-1]).mean()))
        print("Motion + Cross Dissolve + Lumetri + blur + mask + all scopes, max MAE", max(errors))
        assert max(errors) < 3.
    finally:
        if reader:
            reader.close()
        stream.close()
        renderer.clear()
        destroy(hwnd)


def verify_graphics(media, window, destroy, pixels, folder):
    """Compare with identical decoded input. Include a transparent still and caption."""
    import cv2
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QApplication
    from editor import color, ffmpeg_utils as fu
    from editor.gpu_composite import Mixer
    from editor.model import Track

    app = QApplication.instance() or QApplication([])
    size = 960, 540
    project = Project(width=1920, height=1080, fps=60, tracks=default_tracks(3, 2))
    project.media[media.path] = media
    base, logo, title = list(project.visual_tracks_bottom_up())[:3]
    cap = Track("caption", "C1")
    project.tracks.insert(0, cap)
    png = str(folder / "alpha.png")
    alpha = np.zeros((128, 256, 4), np.uint8)
    alpha[10:90, 30:210] = (12, 128, 250, 130)
    cv2.imencode(".png", alpha)[1].tofile(png)
    project.media[png] = fu.probe(png)
    video = Clip("video", base.id, 0., 1., path=media.path)
    project.clips = [video, Clip("image", logo.id, 0., 1., path=png, fit=False, pos_x=.3),
                     Clip("text", title.id, 0., 1., text="Title", pos_y=.3, font_size=96),
                     Clip("text", cap.id, 0., 1., text="Ph\u1ee5 \u0111\u1ec1", pos_y=.85, bg_enabled=True)]
    cube = folder / "grade.cube"
    cube.write_text("LUT_3D_SIZE 2\n" + "".join(f"{g} {b} {r}\n" for b,g,r in np.ndindex(2,2,2)))
    renderer, stream = render.Renderer(), gpu_preview.Stream()
    hwnd = window()
    try:
        stream.prepare(media, 0, hwnd, size)
        p = stream.presenter
        p.convert(stream.frame, gpu_preview.IDENTITY)
        raw = pixels(p)[:, :, 2::-1].copy()
        for grade in [dict(lut=str(cube)), dict(vignette=-60.),
                      dict(lut=str(cube), lut_intensity=64., contrast=14., vignette=48.)]:
            video.lumetri = grade
            layer, = gpu_preview.scene(renderer, project, 0., size)
            p.convert(stream.frame, layer.curve)
            expected = color.apply_lumetri(raw, grade)
            delta = np.abs(pixels(p)[:, :, 2::-1].astype(np.int16)-expected)
            assert delta.max() <= (0 if len(grade) == 1 and "lut" in grade else 2)
        video.lumetri = {}
        p.convert(stream.frame, gpu_preview.IDENTITY)
        previous = None
        for i in range(4):
            if i == 2:
                project.clips[-1].text = "Next cue"
            layers = gpu_preview.scene(renderer, project, 0., size)
            assert len(layers) == 1 and len(layers[0].overlays) == 3
            mix = Mixer([p])
            mix.draw(layers, renderer, project)
            out = pixels(SimpleNamespace(dev=p.dev, ctx=p.ctx, copy=p.copy, width=p.width,
                                         height=p.height, output=mix.result))
            img = render.np_to_qimage(raw).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            painter = QPainter(img)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            try:
                for clip in project.clips[1:]:
                    renderer._draw_clip(painter, project, clip, 0., 0., *size, 1., render.Mods())
            finally:
                painter.end()
            diff = np.abs(out[:, :, 2::-1].astype(np.int16)-render.image_view(img)[:, :, :3])
            assert diff.max() <= 3, diff.max()
            if previous is not None:
                assert p.pool.misses == previous + int(i == 2)
            previous = p.pool.misses
            mix.close()
        print("GPU graphics, alpha, cue change, LUT and vignette OK. Pool", p.pool.stats())
    finally:
        stream.close()
        renderer.clear()
        destroy(hwnd)
    assert not p.pool.fixed and not p.pool.inputs and not p.pool.used


def verify_effects(media, window, destroy, pixels, folder):
    """Use identical input bytes for the D3D11 compositor and the Qt/CPU oracle."""
    from types import SimpleNamespace
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import QApplication
    from editor import color, track_matte, ffmpeg_utils as fu
    from editor.gpu_composite import BLENDS, Mixer

    app = QApplication.instance() or QApplication([])
    size = 960, 540
    pr = Project(width=1920, height=1080, fps=60, tracks=default_tracks(4, 2))
    base, top, key, adj = list(pr.visual_tracks_bottom_up())[:4]
    pr.media[media.path] = media
    a, b, m = [Clip("video", tr.id, 0., 1., path=media.path) for tr in (base, top, key)]
    m.opacity = .65
    b.opacity = .75
    change = Clip("adjust", adj.id, 0., 1., opacity=.625)
    r, hwnd = render.Renderer(), window()
    streams = [gpu_preview.Stream() for _ in range(3)]
    mix = None
    results = {}

    def draw():
        layers = gpu_preview.scene(r, pr, 0., size)
        mix.draw(layers, r, pr)
        out = pixels(SimpleNamespace(dev=p.dev, ctx=p.ctx, copy=p.copy, width=p.width,
                                     height=p.height, output=mix.result))
        assert out[:, :, 3].min() == 255
        return out[:, :, 2::-1]

    def check(label, actual, expected, mean=1., peak=5):
        delta = np.abs(actual.astype(np.int16)-expected[:, :, :3])
        values = round(float(delta.mean()), 4), int(delta.max())
        results[label] = values
        assert values[0] <= mean and values[1] <= peak, (label, values)

    def image(data):
        return render.np_to_qimage(data).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    def paint(dst, src, opacity, mode="normal"):
        painter = QPainter(dst)
        try:
            painter.setOpacity(opacity)
            if mode != "normal":
                painter.setCompositionMode(render.BLEND_QT[mode])
            painter.drawImage(0, 0, src)
        finally:
            painter.end()

    try:
        for i, stream in enumerate(streams):
            stream.prepare(media, 0, hwnd if not i else None, size)
            stream.presenter.convert(stream.frame, gpu_preview.IDENTITY)
        p = streams[0].presenter
        raw = pixels(p)[:, :, 2::-1].copy()
        hsl = dict(hsl_width=94., hsl_hue=352., hsl_hue_shift=-58., hsl_soft=45.,
                   hsl_saturation=126., hsl_exposure=-.35, hsl_sat_min=19.,
                   hsl_lum_min=11., hsl_lum_max=87.)
        pr.clips = [a]
        for j, grade in enumerate((hsl, dict(hsl, hsl_show_mask=1.), dict(hsl, hsl_soft=0.),
                                   dict(hsl, hsl_hue=120., contrast=8., vignette=36.))):
            a.lumetri = grade
            layer, = gpu_preview.scene(r, pr, 0., size)
            p.convert(streams[0].frame, layer.curve)
            check("HSL"+str(j), pixels(p)[:, :, 2::-1], color.apply_lumetri(raw, grade), .5, 3)
        a.lumetri = {}
        # Cross all 256x256 byte pairs including burn/dodge singularities.
        y, x = np.indices(size[::-1], dtype=np.uint8)
        frames = []
        for stream, values in zip(streams, [(x,y,255-x), (y,x,255-y), (x,255-y,y)]):
            rgba = np.dstack((*values, np.full_like(x, 255)))
            dst = stream.presenter
            dst.update(dst.output, 0, None, rgba.ctypes.data, rgba.strides[0], 0)
            frames.append(rgba[:, :, 2::-1].copy())
        mix = Mixer([s.presenter for s in streams])
        pr.clips = [a, b]
        for mode in BLENDS:
            b.blend = mode
            cpu = image(frames[0])
            paint(cpu, image(frames[1]), b.opacity, mode)
            check(mode, draw(), render.image_view(cpu))
        b.blend = "screen"
        pr.clips = [a, b, m]
        for i in range(5):
            key.hidden = i == 4
            b.track_matte = dict(track=key.id, luma=bool(i&1), reverse=bool(i&2))
            cpu = image(frames[0])
            plane, matte = image(frames[1]), image(frames[2])
            plane.fill(0)
            matte.fill(0)
            paint(plane, image(frames[1]), b.opacity)
            if not key.hidden:
                paint(matte, image(frames[2]), m.opacity)
            track_matte.apply(render.image_view(plane), render.image_view(matte), b.track_matte)
            paint(cpu, plane, 1., b.blend)
            check("key"+str(i), draw(), render.image_view(cpu))
        key.hidden = False
        png = str(folder / "alpha.png")
        pr.media[png] = fu.probe(png)
        pr.clips = [a, b, Clip("image", key.id, 0., 1., path=png, fit=False, rotation=15.)]
        b.track_matte = dict(track=key.id, reverse=True, luma=True)
        plane.fill(0)
        paint(plane, image(frames[1]), b.opacity)
        matte = r._isolated(pr, pr.clips[-1], 0., 0., *size, 1., render.Mods())
        track_matte.apply(render.image_view(plane), render.image_view(matte), b.track_matte)
        cpu = image(frames[0])
        paint(cpu, plane, 1., b.blend)
        check("PNG key", draw(), render.image_view(cpu), .5, 8)
        pr.clips = [a, change]
        change.lumetri = dict(hsl, lut=str(folder / "grade.cube"), lut_intensity=65., contrast=12.)
        for j in range(3):
            if j == 1:
                change.effects = [effects.new_effect("invert", "i")]
            if j == 2:
                change.effects.append(effects.new_effect("gaussian_blur", "b"))
                change.effects[-1]["params"].update(blurriness=8., repeat_edges=True)
            cpu = color.apply_lumetri(frames[0], change.lumetri, change.opacity)
            if change.effects:
                buf = np.dstack((cpu, np.full_like(x, 255)))
                filtered = effects.apply_stack(buf.copy(), change, 0., .5)
                render.composite_adjustment(buf, filtered, change.opacity)
                cpu = buf[:, :, :3]
            check("adjust"+str(j), draw(), cpu, .6, 4)
        print("GPU effects mean and peak byte difference", results)
    finally:
        if mix:
            mix.close()
        for stream in streams:
            stream.close()
        r.clear()
        destroy(hwnd)


def _check_counts(image, counts):
    import cv2

    def wave(ch):
        index = ch.astype(int) + 256*np.arange(360)
        return np.bincount(index.ravel(), minlength=360*256).reshape(360, 256).T[::-1]

    assert np.array_equal(counts[0], wave(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)))
    for i, ch in enumerate((2, 1, 0)):
        assert np.array_equal(counts[1][i], wave(image[:, :, ch]))
        assert np.array_equal(counts[2][i], np.bincount(image[:, :, ch].ravel(), minlength=256))
    _, cr, cb = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb))
    indices = ((255-cr.astype(int))*256 + cb).ravel()
    assert np.array_equal(counts[3].ravel(), np.bincount(indices, minlength=65536))
