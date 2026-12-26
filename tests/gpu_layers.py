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
