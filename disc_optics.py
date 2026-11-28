"""Shared disc material equations for candidate comparison and DXIL generation."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Finish:
    bare: float
    recorded: float
    blur: float
    stripe: float
    glint: float
    base: tuple
    pitch: float
    room: float = 0
    interface: bool = False
    carrier: float = 0
    white_scale: float = 1
    scatter: float = 1
    recorded_spread: float = 0
    foil: float = 0
    grazing_dye: tuple | None = None


FINISHES = {
    'contrast': Finish(.67, 1.05, .16, .052, 1.05, (.040, .060, .105), 1200),
    'mirror': Finish(.64, .68, .105, .032, 1.65, (.038, .052, .076), 1275),
    'recording': Finish(.50, 1.32, .138, .047, 1.25, (.025, .039, .077), 1200),
    'extended source': Finish(.53, .91, .136, .041, 1.22, (.013, .025, .054), 1170, .62),
    'balanced source': Finish(.59, .86, .119, .037, 1.22, (.020, .032, .059), 1170, .40),
    'clear interface': Finish(.60, .94, .131, .040, 1.16, (.010, .022, .051), 1170, .54, True),
    'carrier bands': Finish(.73, 1.04, .153, .061, 1.36, (.012, .024, .050), 1185, .62, True, .38),
    'wide carrier': Finish(.70, .98, .179, .057, 1.36, (.012, .024, .051), 1200, .68, True, .54),
    'layout tuned': Finish(.73, 1.04, .153, .061, 1.36, (.012, .024, .050), 1185, .62, True, .38),
    'compact glints': Finish(.73, 1.04, .153, .061, 1.36, (.012, .024, .050), 1185, .62, True, .38, .72),
    'thin coating': Finish(.70, 1.10, .152, .053, 1.30, (.012, .024, .050), 1185, .65, True, .38, .65, .84),
    'textured disc': Finish(.73, 1.08, .150, .058, 1.30, (.012, .024, .050), 1185, .60, True, .35, .72),
    'disc foil': Finish(.73, 1.08, .150, .058, 1.30, (.014, .030, .053), 1185,
                        .60, True, .33, .6624, .72, recorded_spread=.18, foil=.52,
                        grazing_dye=(.019,0,.014)),
}

REFLECTION_ONLY_TAG = (.19, .57, .36)
REFLECTION_ONLY_ROW = 16
HIGH_CONTRAST_TAG = (.66, .18, .46)
BRIGHT_BAND_ART_TAG = (.52, .11, .73)
FOCUSED_SOURCE_TAG = (.38, .82, .17)


# Relative light positions produce a primary specular band and opposing fans.
# The directions are authored. The actual game still shades the base material.
LIGHTS = ((.34, -.23, .78, 1.0), (-.37, .31, .81, .71), (.05, .55, .83, .46))
WAVELENGTHS = ((625, 51), (532, 35), (444, 35))

# Disc substrate in linear RGB. The groove and white reflection keep their
# own response instead of inheriting a colour overlay.
DISC_COLOURS = {
    "silver": (.160, .170, .190),
    "gunmetal": (.026, .031, .038),
    "blue": (.023, .059, .172),
    "blue-black": (.012, .019, .037),
    "red": (.150, .023, .031),
}
HUB_STYLES = {"clear": .22, "smoked": .49, "mirror": .76}
STYLE_TAG = (.433, .709)
GROOVE_GLINT_STYLE = .285


def squared_length(op, values):
    result = 0
    for value in values:
        result = op.add(result, op.mul(value, value))
    return result


def normalized(op, values, floor=1e-8):
    length = op.rsqrt(op.maximum(squared_length(op, values), floor))
    return tuple(op.mul(value, length) for value in values)


def gaussian(op, value, width):
    return op.exp2(op.mul(op.mul(value, value), -math.log2(math.e)/(width*width)))


def mix(op, a, b, weight):
    return op.add(a, op.mul(op.sub(b, a), weight))


def render(op, u, v, view, ink, corner, finish, *, layout_tuned=False, reflection_view=None,
           spectrum_visibility=1, fill_weight=None, narrow_reflections=None, disc_style=None, reflection_only=None, high_contrast=None, bright_band_art=None, focused_source=None):
    """Evaluate two recording states on one surface using common light and tracks."""
    x = op.mul(op.sub(u, .5), .205)
    y = op.mul(op.sub(v, .5), .794)
    corner_layout = op.lt(.5, corner)
    gx = op.mul(op.select(corner_layout, op.add(u, .85), op.sub(u, .4805)), .205)
    gy = op.mul(op.select(corner_layout, op.sub(v, .50), op.sub(v, .5434)), .794)
    radius2 = squared_length(op, (gx, gy))
    radial_x, radial_y = normalized(op, (gx, gy), .000025)
    radial_fade = op.sat(op.mul(radius2, 1/.0011))
    radius = op.sqrt(radius2)
    bare = [0, 0, 0]
    recorded = [0, 0, 0]
    room = [0, 0, 0]
    foil = [0, 0, 0]
    fills = [0, 0, 0]
    focused_order = [0, 0, 0]
    reflection_view = view if reflection_view is None else reflection_view
    white, flare = 0, 0
    def optical_value(original, contrasted):
        return original if high_contrast is None else op.select(high_contrast, contrasted, original)

    def source_value(original, focused):
        return original if focused_source is None else op.select(focused_source, focused, original)

    # Tighten the reflection footprint only when the comparison deck opts in.
    # The diffraction wavelengths, art depth and fill mask keep their original response.
    def tighten(axis, scale):
        if narrow_reflections is None:
            return axis
        return op.mul(axis, op.mul(op.select(narrow_reflections, scale, 1), optical_value(1, 1.25)))
    for light_index, (lx, ly, lz, intensity) in enumerate(LIGHTS):
        if layout_tuned:
            # Align extended reflections through the off-centre layout. The
            # engine still receives one fixed board-space setup per layout.
            ly = op.select(corner_layout, (-.135,.195,.435)[light_index],ly)
            lx = op.select(corner_layout, (.39,-.43,.19)[light_index],lx)
        light = normalized(op, (op.sub(lx, x), op.sub(ly, y), lz))
        kx, ky = (op.add(view[0], light[0]), op.add(view[1], light[1]))
        across = op.add(op.mul(kx, radial_x), op.mul(ky, radial_y))
        along = op.sub(op.mul(ky, radial_x), op.mul(kx, radial_y))
        wavelength = op.mul(op.abs(across), op.select(corner_layout,1265,finish.pitch) if layout_tuned else finish.pitch)
        thin = op.mul(gaussian(op, op.mul(along, optical_value(1, 1.48)), finish.stripe), intensity)
        recorded_axis = op.mul(along, optical_value(1, 1.18))
        broad = op.mul(gaussian(op, recorded_axis, finish.blur), intensity)
        if finish.recorded_spread:
            wider = op.mul(gaussian(op, recorded_axis, finish.blur * (1 + finish.recorded_spread)), intensity)
            broad = mix(op, broad, wider, op.select(corner_layout, 1, .55))
        if finish.foil:
            # A nearby diffracted order gives a crisp colour flash beside the
            # existing broad reflection. It follows the local track direction.
            side = (.052, -.048, .031)[light_index]
            ridge = op.mul(gaussian(op, op.sub(along, side), .022), intensity)
            separation = (24, -21, 17)[light_index]
        extended = finish.room and light_index < 2
        if extended:
            long_axis = op.mul(op.sub(along, .105 if light_index==0 else -.125), optical_value(1, 1.25))
            room_shape = op.mul(gaussian(op, tighten(long_axis, 1.30), .26*finish.scatter), intensity)
        fill_source = fill_weight is not None and light_index < 2
        if fill_source:
            # The broader fill order sits to the other side of the narrow
            # ink glint and resolves colour at a different view angle.
            fill_axis = op.sub(along,(-.156,.147)[light_index])
            fill_lobe = op.mul(gaussian(op,fill_axis,.104),intensity)
            fill_separation = (-53,47)[light_index]
        if focused_source is not None and light_index == 0:
            # A compact source forms a thin radial first order. In this
            # profile the extended sources still provide separate broad fans.
            focused_order_shape = gaussian(op, op.sub(along, .008), 0.028)
        for channel, (centre, width) in enumerate(WAVELENGTHS):
            shift = op.sub(wavelength, centre)
            response = gaussian(op, shift, width)
            secondary = op.mul(gaussian(op, op.sub(op.mul(wavelength, .5), centre), width), .18)
            if focused_source is not None and light_index == 0:
                focused_order[channel] = op.mul(gaussian(op, shift, width*.68), focused_order_shape)
            bare[channel] = op.add(bare[channel], op.mul(op.add(response, secondary), thin))
            recorded[channel] = op.add(recorded[channel], op.mul(op.add(response, secondary), broad))
            if finish.foil:
                response_foil = gaussian(op, op.sub(shift, separation), .56 * width)
                foil[channel] = op.add(foil[channel], op.mul(response_foil, ridge))
            if fill_source:
                fill_spectrum = gaussian(op,op.sub(shift,fill_separation),.81*width)
                fills[channel] = op.add(fills[channel],op.mul(fill_spectrum,fill_lobe))
            if extended:
                # An extended source broadens a spectral order in both axes.
                # Keep the bands moving continuously under rotation and preserve
                # an especially broad blue/violet shoulder at grazing angles.
                softened = gaussian(op, op.sub(wavelength, centre+(31,13,-38)[channel]),
                                    width+(30,28,60)[channel])
                room[channel] = op.add(room[channel], op.mul(softened, room_shape))
        kx, ky = op.add(reflection_view[0], light[0]), op.add(reflection_view[1], light[1])
        if light_index == 0:
            # Linear area source. Its core stays white across both image states.
            wide_axis = op.add(ky, op.mul(kx, .32))
            narrow_axis = op.sub(kx, op.mul(ky, .32))
            white = op.mul(gaussian(op, tighten(narrow_axis, 1.55), .066*finish.white_scale),
                           gaussian(op, tighten(wide_axis, 1.28), .211*finish.white_scale))
            flare = op.mul(gaussian(op, tighten(narrow_axis, 1.48), .147*finish.white_scale),
                           gaussian(op, tighten(wide_axis, 1.24), .32*finish.white_scale))
        elif light_index == 1:
            hotspot = op.mul(gaussian(op, tighten(kx, 1.48), .109*finish.white_scale),
                            gaussian(op, tighten(ky, 1.22), .18*finish.white_scale))
            white = op.add(white, op.mul(hotspot, .59))
    if finish.interface:
        # Top interface catches a low, compact rectangular room light near the
        # recording. Its footprint moves independently of the diffracted fans.
        interface_light = normalized(op, (op.sub(-.069,x), op.sub(-.079,y), .81))
        lx, ly = op.add(reflection_view[0], interface_light[0]), op.add(reflection_view[1], interface_light[1])
        narrow = op.sub(lx, op.mul(ly, .24))
        wide = op.add(ly, op.mul(lx, .24))
        rect_x = op.sat(op.mul(op.sub(.076*finish.white_scale,op.abs(tighten(narrow, 1.58))), source_value(1/(.043*finish.white_scale), 1/(.025*finish.white_scale))))
        rect_y = op.sat(op.mul(op.sub(.123*finish.white_scale,op.abs(tighten(wide, 1.28))), source_value(1/(.071*finish.white_scale), 1/(.044*finish.white_scale))))
        rectangle = op.mul(rect_x, rect_y)
        white = op.add(op.mul(white,.65), op.mul(rectangle,.78))
        flare = op.add(op.mul(flare,.76), op.mul(gaussian(op,tighten(narrow, 1.48),.16),gaussian(op,tighten(wide, 1.24),.24)))
    angle_visibility = op.mul(gaussian(op, op.sub(view[0], .16), .44), .12)
    coating = op.mul(white, finish.glint)
    reflected_field = op.mul(op.mul(flare, optical_value(.166, .102)), source_value(1, .81))
    substrate_ink = ink
    artwork_contrast = 0
    if reflection_only is not None:
        # Use the local optical response before artwork is applied. This makes
        # the reveal footprint independent of the surrounding ink or fills.
        spectral_peak = 0
        for group in (bare, recorded, room, foil, fills):
            for response in group:
                spectral_peak = op.maximum(spectral_peak, response)
        rainbow = op.mul(spectral_peak, op.mul(spectrum_visibility, radial_fade))
        if bright_band_art is not None:
            # Measure the rainbow order before artwork is applied. A smooth
            # ramp leaves dark and weakly lit pixels on the original path.
            band = op.sat(op.mul(op.sub(rainbow, .24), 1/.36))
            band = op.mul(op.mul(band, band), op.sub(3, op.mul(2, band)))
            artwork_contrast = op.select(bright_band_art, op.mul(band, .26), 0)
        energy = op.maximum(reflected_field, op.maximum(coating, rainbow))
        reveal = op.sat(op.mul(op.sub(energy, .045), 1/.145))
        reveal = op.mul(op.mul(reveal, reveal), op.sub(3, op.mul(2, reveal)))
        reveal = op.select(reflection_only, reveal, 1)
        ink = op.mul(ink, reveal)
        if fill_weight is not None:
            fill_weight = op.mul(fill_weight, reveal)
        substrate_ink = op.select(reflection_only, 0, substrate_ink)
    broad_efficiency = op.mul(op.add(.042, op.mul(ink, .73)), finish.room) if finish.room else 0
    if finish.carrier:
        # A second contribution from the same broad source remains visible on
        # bare film. The recorded state changes its strength and spreads it.
        bare_room = op.mul(op.sub(1,op.mul(ink,.37)),op.select(corner_layout,.46,finish.carrier) if layout_tuned else finish.carrier)
        bare_room = op.mul(bare_room, optical_value(1, .48))
        if layout_tuned:
            broad_efficiency=op.mul(broad_efficiency,op.select(corner_layout,1.38,1))
        boundary = gaussian(op, op.sub(radius,.282), .0019)
        boundary = op.mul(op.mul(boundary,.029),op.add(.22,flare))
    if finish.foil:
        # The burned image scatters this order more strongly. Both recording
        # states share the same fringe position as the board turns.
        foil_gain = op.mul(op.add(.72, op.mul(ink,.74)), finish.foil)
    if finish.grazing_dye:
        # The blue dye takes on a slight violet cast as its reflection grazes.
        grazing = op.sat(op.mul(op.sub(1,view[2]),1.85))
    if fill_weight is not None:
        fill_peak = op.sat(op.maximum(fills[0],op.maximum(fills[1],fills[2])))
        # Reduce the ambient rainbow locally when the fill catches its own
        # band. This preserves the hue and shows enclosed areas distinctly.
        fill_blend = op.mul(fill_weight,op.add(.13,op.mul(.39,fill_peak)))
    spectral_gain = 1
    if disc_style is not None:
        style_active, tint, hub_style, slopes = disc_style
        groove_style = op.both(op.lt(.26,hub_style),op.lt(hub_style,.32))
        extra_glint = op.both(style_active,groove_style)
        # Use the filtered height slopes already packed with the disc.
        # The recorded foil picks up their contrast as the rainbow moves.
        track = op.add(op.mul(slopes[0],radial_x),op.mul(slopes[1],radial_y))
        contrast = op.maximum(-.12,op.minimum(.14,op.mul(track,4.7)))
        incidence = op.abs(op.add(op.mul(view[0],radial_x),op.mul(view[1],radial_y)))
        strength = op.add(.45, op.mul(op.sat(op.mul(incidence,1.5)),.55))
        outer_foil = op.sat(op.mul(op.sub(radius,.046),250))
        spectral_gain = op.select(extra_glint,op.add(1,op.mul(op.mul(contrast,strength),outer_foil)),1)

    colours = []
    visible_band = []
    differences = []
    for channel, base in enumerate(finish.base):
        if finish.grazing_dye:
            base = op.add(base,op.mul(grazing,finish.grazing_dye[channel]))
        if disc_style is not None:
            base = op.select(style_active, tint[channel], base)
        dark = op.mul(base, op.sub(1, op.mul(substrate_ink, op.add(.05, angle_visibility))))
        field = op.mul(reflected_field, op.sub(1, op.mul(ink, .69)))
        diffraction = mix(op, op.mul(bare[channel], optical_value(finish.bare, .53)),
                          op.mul(recorded[channel], optical_value(finish.recorded, 1.48)), ink)
        if finish.room:
            broad_colour = op.mul(room[channel], broad_efficiency)
            diffraction = op.add(diffraction, broad_colour)
        if finish.carrier:
            diffraction = op.add(diffraction, op.mul(room[channel], bare_room))
            field = op.add(field, boundary)
        if finish.foil:
            diffraction = op.add(diffraction, op.mul(foil[channel], foil_gain))
        if fill_weight is not None:
            diffraction = op.add(op.mul(diffraction,op.sub(1,fill_blend)),
                                 op.mul(fills[channel],op.mul(fill_weight,optical_value(1.16, 1.34))))
        if bright_band_art is not None:
            # Amplify the recorded-art difference from the same blank foil.
            # The neutral surface and the separate white reflection keep their response.
            unrecorded = op.mul(bare[channel], optical_value(finish.bare, .53))
            if finish.room:
                ambient = op.mul(.042, finish.room)
                if layout_tuned:
                    ambient = op.mul(ambient, op.select(corner_layout, 1.38, 1))
                unrecorded = op.add(unrecorded, op.mul(room[channel], ambient))
            if finish.carrier:
                carrier = op.select(corner_layout, .46, finish.carrier) if layout_tuned else finish.carrier
                unrecorded = op.add(unrecorded, op.mul(room[channel], op.mul(carrier, optical_value(1, .48))))
            if finish.foil:
                unrecorded = op.add(unrecorded, op.mul(foil[channel], .72 * finish.foil))
            variation = op.mul(op.sub(diffraction, unrecorded), artwork_contrast)
            differences.append(op.mul(op.mul(op.mul(variation, spectrum_visibility),
                                              spectral_gain), radial_fade))
        if focused_source is not None:
            # Retain a distinct narrow order and let the etched marks
            # influence its efficiency with the same view-dependent ink.
            focus_gain = op.mul(op.add(.30,op.mul(ink,.18)),focused_order[channel])
            diffraction = op.add(diffraction, source_value(0,focus_gain))
        spectrum = op.mul(op.mul(diffraction, spectrum_visibility), spectral_gain)
        contribution = op.mul(spectrum, radial_fade)
        if bright_band_art is not None:
            visible_band.append(contribution)
        film = op.add(op.add(dark, field), contribution)
        colours.append(op.add(film, coating))
    if bright_band_art is not None:
        # Only strengthen art where the *original visible* rainbow is bright.
        # A strong theoretical spectral order can be muted by the recording.
        peak_band = op.maximum(visible_band[0], op.maximum(visible_band[1], visible_band[2]))
        lit = op.sat(op.mul(op.sub(peak_band, .24), 1/.28))
        lit = op.mul(op.mul(lit, lit), op.sub(3, op.mul(2, lit)))
        change = op.both(op.lt(.046**2, radius2), op.both(op.lt(0, lit), op.lt(0, artwork_contrast)))
        colours = [op.select(change, op.maximum(0, op.add(colour, op.mul(delta, lit))), colour)
                   for colour, delta in zip(colours, differences)]
    # Preserve spectral ratios under clipping. A broad flare stays tinted;
    # the small clear-interface core drives the bright white reflection.
    peak = op.maximum(1, op.maximum(colours[0], op.maximum(colours[1], colours[2])))
    colours = [op.div(value, peak) for value in colours]
    hub = op.both(op.lt(radius2, .046**2), op.lt(corner, .5))
    hole = op.lt(radius2, .017**2)
    rim = op.mul(gaussian(op, op.sub(radius, .041), .00135), .25)
    ring = op.add(.045, op.add(op.mul(view[2], .048), op.add(op.mul(white, .6), rim)))
    hub_colour = op.select(hole, .023, op.sat(ring))
    if disc_style is None:
        return tuple(op.select(hub, hub_colour, value) for value in colours)
    shaped = spindle_hub(op, radius, radial_x, radial_y, reflection_view, white, tint, hub_style, colours)
    return tuple(op.select(hub, op.select(style_active, new, hub_colour), film)
                 for new, film in zip(shaped, colours))


def spindle_hub(op, radius, radial_x, radial_y, view, white, tint, style, film):
    # Match a recessed spindle opening with a bright inner chamfer, two
    # surfaces around the bore and a narrow join to the recorded foil.
    # Radial surface normals give opposing edges different reflections.
    def annulus(inner, outer, feather):
        opening = op.sat(op.mul(op.sub(radius, inner), 1/feather))
        closing = op.sat(op.mul(op.sub(outer, radius), 1/feather))
        return op.mul(opening, closing)

    def square(value):
        return op.mul(value, value)

    def highlight(value):
        value = op.sat(value)
        return square(square(value))

    hx, hy = normalized(op, (op.add(view[0], -.24), op.add(view[1], .34)), .045)
    side = op.add(op.mul(radial_x, hx), op.mul(radial_y, hy))
    front = highlight(op.add(.24, op.mul(side, .91)))
    opposite = highlight(op.sub(.22, op.mul(side, .97)))
    # The rear opening is offset by thickness when seen at a tilt. The
    # inner wall becomes more visible on one side of the spindle bore.
    wall_limit = op.add(.0101,op.mul(op.add(op.mul(radial_x,view[0]),op.mul(radial_y,view[1])),.0028))
    inner_wall = op.mul(op.sat(op.mul(op.sub(radius,wall_limit),1/.0029)),
                        op.sat(op.mul(op.sub(.0136,radius),1/.0016)))
    cavity = op.add(.008, op.mul(inner_wall,op.add(.013,op.mul(opposite,.085))))
    bore = op.sat(op.mul(op.sub(radius, .0124), 1/.00105))
    bevel = gaussian(op, op.sub(radius,.0144), .00078)
    lip = op.mul(bevel, op.add(.019, op.add(op.mul(front,.47),op.mul(opposite,.09))))
    step = gaussian(op, op.sub(radius,.0194), .0010)
    shoulder = annulus(.0338,.0437,.0011)
    catch = op.mul(gaussian(op,op.sub(radius,.0426),.00069),
                   op.add(.011,op.add(op.mul(opposite,.33),op.mul(white,.21))))
    mirror = op.lt(.625, style)
    smoked = op.both(op.lt(.355, style), op.lt(style,.625))
    collar = op.select(mirror,.064,op.select(smoked,.009,.035))
    reflected = op.mul(white,op.select(mirror,.31,op.select(smoked,.14,.22)))
    shoulder_gloss = op.mul(shoulder,op.add(op.select(mirror,.084,.013),op.mul(front,op.select(mirror,.48,.21))))
    turn = op.add(.64,op.mul(view[2],.36))
    join = op.sat(op.mul(op.sub(radius,.0434),1/.0026))
    result = []
    for channel in range(3):
        tinted = op.mul(tint[channel],op.select(smoked,.25,.13))
        bed = op.mul(op.add(collar,tinted),turn)
        collar_seat = annulus(.0186,.0336,.0055)
        through = op.mul(film[channel], op.mul(collar_seat, op.select(mirror,0,op.select(smoked,.055,.18))))
        polished = op.add(op.add(op.add(bed, reflected),through), op.add(op.add(lip, catch),shoulder_gloss))
        polished = op.sub(polished, op.mul(step,op.select(smoked,.012,.021)))
        hole_and_hub = mix(op,cavity,op.sat(polished),bore)
        result.append(mix(op,hole_and_hub,film[channel],join))
    return result
