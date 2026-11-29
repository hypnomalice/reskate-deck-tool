"""Author and preview the Disc Tattoo atlas consumed by SDEC."""
import math
import operator

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

import cd_finish
import image_placement
from disc_optics import (BRIGHT_BAND_ART_TAG, DISC_COLOURS, FINISHES, FOCUSED_SOURCE_TAG,
                         HIGH_CONTRAST_TAG, HUB_STYLES, REFLECTION_ONLY_ROW, REFLECTION_ONLY_TAG,
                         normalized, render)
from layer_atlas import encode_linear

CHOICES = {
    'optical_response': {'original': 'Original', 'high_contrast': 'High contrast',
                         'focused_reflections': 'Focused Reflections'},
    'artwork_visibility': {'faint': 'Faintly visible', 'reflection': 'Reflections only'},
    'layout': {'full': 'Full disc', 'corner': 'Corner disc'},
    'depth_mode': {'flat': 'Flat artwork', 'mask': 'Depth mask'},
    'foreground': {'white': 'White is foreground', 'black': 'Black is foreground'},
    'colour': {'silver': 'Silver', 'gunmetal': 'Dark metallic grey', 'blue': 'Blue', 'red': 'Red', 'blue-black': 'Blue-black'},
    'hub': {'clear': 'Clear', 'smoked': 'Smoked', 'mirror': 'Mirror'},
}
RANGES = {'depth_mm': (24, 50), 'softness': (0, 8), 'foil_strength': (100, 100)}
DEFAULTS = {'optical_response': 'focused_reflections', 'artwork_visibility': 'reflection'}


def settings(value=None, *, has_depth=False):
    value = value or {}
    result = {key: value.get(key, DEFAULTS.get(key, next(iter(choices)))) for key, choices in CHOICES.items()}
    if 'depth_mode' not in value and 'depth_strength' in value and has_depth:
        result['depth_mode'] = 'mask' if value['depth_strength'] else 'flat'
    for key, choices in CHOICES.items():
        if result[key] not in choices:
            raise ValueError('Invalid Disc Tattoo ' + key.replace('_', ' ') + '.')
    for key, (default, maximum) in RANGES.items():
        number = float(value.get(key, default))
        if not math.isfinite(number) or not 0 <= number <= maximum:
            raise ValueError('Invalid Disc Tattoo ' + key.replace('_', ' ') + '.')
        result[key] = number
    result['foil_mask'] = value.get('foil_mask') or ''
    result['groove_detail'] = bool(value.get('groove_detail', True))
    result['invert_artwork'] = bool(value.get('invert_artwork', False))
    return result


def project_settings(project):
    return settings(project.get('cd'), has_depth=bool(project['images'][1]))


def waiting_for_depth(project):
    return project['mode'] == 'cd' and not project['images'][1] and project_settings(project)['depth_mode'] == 'mask'


def frame_mask(project, cfg):
    if not cfg['foil_mask']:
        return Image.new('L', (512, 2048), 255)
    return image_placement.frame(cfg['foil_mask'], project.get('fit', 'Stretch'), '#000000',
                                 (project.get('placement') or [{}])[0]).convert('L')


def pack(artwork, depth, cfg, foil_mask):
    if cfg['depth_mode'] == 'mask' and depth is None:
        raise ValueError('Choose a depth mask for Disc Tattoo or select Flat artwork.')
    # The legacy CD header is still the native material selector. Disc Tattoo
    # uses its own secondary headers and independent fill, foil and depth lanes.
    depth_mm = cfg['depth_mm'] if cfg['depth_mode'] == 'mask' else 0
    art = artwork.convert('RGB').resize((512, 1984), Image.Resampling.LANCZOS)
    if cfg['invert_artwork']:
        art = ImageOps.invert(art)
    art = art.filter(ImageFilter.GaussianBlur(cfg['softness'])) if cfg['softness'] else art
    height = depth if depth_mm else Image.new('L', art.size, 128)
    atlas = cd_finish.pack(art, height, {'layout': cfg['layout'], 'enabled': True})
    y = np.asarray(art.convert('L').resize((512, 992), Image.Resampling.LANCZOS), dtype=np.float32) / 255
    t = np.clip((y - .26) / .49, 0, 1)
    fill = np.asarray([encode_linear(n / 255) for n in range(256)], dtype=np.uint8)[
        np.rint(t * t * (3 - 2 * t) * 255).astype(np.uint8)]
    foil = foil_mask.resize((512, 992), Image.Resampling.LANCZOS).point(
        [encode_linear(n * cfg['foil_strength'] / 25500) for n in range(256)])
    lanes = np.stack((fill, np.full_like(fill, 188), np.asarray(foil)), axis=-1)
    atlas.paste(Image.fromarray(np.pad(lanes, ((16, 16), (0, 0), (0, 0)), mode='edge')), (0, 2048))
    draw = ImageDraw.Draw(atlas)

    def stamp(column, row, values, *, inset_top=0):
        draw.rectangle((128 * column, row + inset_top, 128 * column + 127, row + 7),
                       fill=tuple(encode_linear(x) for x in values) + (255,))

    stamp(0, 8, (.13, .67, .91))
    stamp(1, 8, (.79, .23, .57))
    stamp(2, 8, (.2 if cfg['layout'] == 'full' else .8, depth_mm / 50, 0))
    stamp(3, 8, (.875 if cfg['foreground'] == 'black' else .825, .285, .815))
    if cfg['artwork_visibility'] == 'reflection':
        stamp(0, REFLECTION_ONLY_ROW, REFLECTION_ONLY_TAG)
    response = cfg['optical_response']
    if response in ('high_contrast', 'focused_reflections'):
        stamp(1, REFLECTION_ONLY_ROW, HIGH_CONTRAST_TAG)
    if response == 'focused_reflections':
        stamp(2, REFLECTION_ONLY_ROW, BRIGHT_BAND_ART_TAG)
        stamp(3, REFLECTION_ONLY_ROW, FOCUSED_SOURCE_TAG, inset_top=2)
    stamp(2, 36, DISC_COLOURS[cfg['colour']])
    hub = .285 if cfg['hub'] == 'clear' and cfg['groove_detail'] else HUB_STYLES[cfg['hub']]
    stamp(3, 36, (hub, .433, .709))
    return atlas


class NumpyOps:
    add = staticmethod(operator.add)
    sub = staticmethod(operator.sub)
    mul = staticmethod(operator.mul)
    div = staticmethod(operator.truediv)
    abs = staticmethod(np.abs)
    exp2 = staticmethod(np.exp2)
    sqrt = staticmethod(np.sqrt)
    maximum = staticmethod(np.maximum)
    minimum = staticmethod(np.minimum)
    lt = staticmethod(operator.lt)
    both = staticmethod(np.logical_and)
    select = staticmethod(np.where)

    @staticmethod
    def rsqrt(value):
        return 1 / np.sqrt(value)

    @staticmethod
    def sat(value):
        return np.clip(value, 0, 1)


def preview(atlas, angle, u, v, view_pose=None):
    tag = atlas.sample(.125, 12 / 4096)
    if not np.allclose(tag, (.13, .67, .91), atol=.012):
        return cd_finish.render(atlas, angle, u, v)
    corner, depth, _ = atlas.sample(.625, 12 / 4096)
    polarity = -1 if atlas.sample(.875, 12 / 4096)[0] > .85 else 1
    tint = tuple(atlas.sample(.625, 40 / 4096))
    hub = atlas.sample(.875, 40 / 4096)[0]
    style_row = (REFLECTION_ONLY_ROW + 4) / 4096
    reflection_only = np.allclose(atlas.sample(.125, style_row), REFLECTION_ONLY_TAG, atol=.014)
    high_contrast = np.allclose(atlas.sample(.375, style_row), HIGH_CONTRAST_TAG, atol=.014)
    bright_band_art = True if np.allclose(atlas.sample(.625, style_row), BRIGHT_BAND_ART_TAG, atol=.014) else None
    focused_source = True if np.allclose(atlas.sample(.875, style_row), FOCUSED_SOURCE_TAG, atol=.014) else None
    op = NumpyOps()
    if view_pose is None:
        ray = (angle * .9, 0, 1)
    else:
        yaw, pitch = map(math.radians, view_pose)
        # Approximate the steeper sweep at turned angles, bounded at grazing views.
        sweep = -math.sin(yaw) * .9 / (math.sin(math.radians(70)) * max(.82, math.cos(yaw)))
        ray = (sweep, -.28 * math.sin(pitch), 1)
    view = normalized(op, ray)
    height = atlas.sample_alpha(u, (64.5 + v * 1983) / 4096)
    edge = np.clip(np.minimum(np.minimum(u, 1 - u) * 4, np.minimum(v, 1 - v) * 10), 0, 1)
    offset = polarity * (height * 255 - 176) / 96 * depth * .050 * edge / np.maximum(view[2], .45)
    au = np.clip(u + view[0] * offset / .205, .5 / 512, 511.5 / 512)
    av = np.clip(v + view[1] * offset / .794, 0, 1)
    art = atlas.sample(au, (64.5 + av * 1983) / 4096)
    fill, _, coverage = np.moveaxis(atlas.sample(au, (2064.5 + av * 991) / 4096), -1, 0)
    ink = 1 - np.sqrt(np.clip(art @ [.2126, .7152, .0722], 0, 1))
    slopes = (atlas.sample(u, (3072.5 + v * 1023) / 4096)[..., :2] * 2 - 1) * .60

    def perturb(gain):
        return normalized(op, (view[0] - slopes[..., 0] * gain, view[1] + slopes[..., 1] * gain, view[2]))

    rgb = render(op, u, v, perturb(.42), ink, corner, FINISHES['disc foil'], layout_tuned=True,
                 reflection_view=perturb(.11), spectrum_visibility=coverage, fill_weight=fill,
                 narrow_reflections=True, disc_style=(True, tint, hub, (slopes[..., 0], slopes[..., 1])),
                 reflection_only=reflection_only, high_contrast=high_contrast,
                 bright_band_art=bright_band_art, focused_source=focused_source)
    return np.stack(rgb, axis=-1)
