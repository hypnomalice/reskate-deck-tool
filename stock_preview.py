"""Local stock geometry for the optional, offline 3D viewport."""
import ctypes as c
import math
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image


_SECTIONS = ('Wheel_mat', 'Skateboard_base_mat', 'mat_skateboard_top', 'Truck_Mat')
SUPPORTED = frozenset(('gif', 'classic', 'depth', 'layers', 'ghost', 'metal', 'ink',
                       'window', 'neon', 'cd', 'eink', 'glitch', 'legacy_cd'))


class Texture(c.Structure):
    _fields_ = [('pixels', c.c_void_p), ('width', c.c_int), ('height', c.c_int)]

    @classmethod
    def from_array(cls, array):
        if array is None:
            return cls()
        return cls(array.ctypes.data, array.shape[1], array.shape[0])


class Section(c.Structure):
    _fields_ = [('vertices', c.c_void_p), ('indices', c.c_void_p),
                ('vertex_count', c.c_int), ('index_count', c.c_int), ('color', Texture)]


def candidate_cache():
    folder = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    return folder / 'stock-cache'


def rgb(image):
    return np.ascontiguousarray(image.convert('RGB'), dtype=np.uint8)

def disc_angle(yaw):
    # The bottom-face effect uses the viewing ray in board space.
    return -math.sin(math.radians(max(-70.,min(70.,yaw))))/math.sin(math.radians(70.))


class StockBoard:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.data = []
        with (self.folder / 'stock-board.bin').open('rb') as mesh:
            if mesh.read(8) != b'RSBOARD1':
                raise ValueError('Unknown local stock board format.')
            for name in _SECTIONS:
                header = mesh.read(8)
                if len(header) != 8:
                    raise ValueError('Incomplete stock board geometry.')
                vertices, indices = struct.unpack('<II', header)
                if not 1 <= vertices <= 40_000 or not 3 <= indices <= 160_000 or indices % 3:
                    raise ValueError('Invalid stock geometry counts.')
                points = np.frombuffer(mesh.read(vertices*32), '<f4').reshape(vertices, 8)
                order = np.frombuffer(mesh.read(indices*4), '<u4')
                if order.size != indices or order.max() >= vertices or not np.isfinite(points).all():
                    raise ValueError('Invalid vertices or indices.')
                with Image.open(self.folder / (name + '.dds')) as texture:
                    texture.thumbnail((1024,1024), Image.Resampling.LANCZOS)
                    color = rgb(texture)
                self.data.append((points, order, color))
            if mesh.read(1):
                raise ValueError('Unexpected data after the four stock sections.')

        deck = self.data[1][0]
        length = float(np.ptp(deck[:, 2]))
        middle = float((deck[:, 2].min() + deck[:, 2].max())*.5)
        if not .5 <= length <= 1.2:
            raise ValueError('Unexpected stock deck scale.')
        self.length,self.middle = length,middle
        self.sections = (Section * 4)()
        self.vertices = []
        for index,(points, order, color) in enumerate(self.data):
            # Stock local +Z points toward the nose. The camera faces the underside.
            transformed = np.ascontiguousarray(points[:, (0,2,1,3,5,4,6,7)])
            transformed[:, :3] *= (1./length,1./length,-1./length)
            transformed[:, 1] -= middle/length
            transformed[:, 2] += .08/length
            transformed[:, 5] *= -1
            self.vertices.append(transformed)
            self.sections[index] = Section(transformed.ctypes.data, order.ctypes.data,
                len(transformed), len(order), Texture.from_array(color))

        library = Path(__file__).parent/'assets'/'stock-preview'/'stock_preview.dll'
        self.dll = c.CDLL(str(library))
        self.draw = self.dll.render_stock_board
        self.draw.argtypes = (c.POINTER(Section),Texture,c.c_int,c.c_int,c.c_float,c.c_float,
            c.c_float,c.c_float,c.c_float,c.c_int,c.c_void_p)
        self.draw.restype = c.c_int
        from glass_mesh_preview import GlassOptics
        self.draw_glass = self.dll.render_glass_board
        self.draw_glass.argtypes = self.draw.argtypes + (c.POINTER(Section),c.POINTER(GlassOptics))
        self.draw_glass.restype = c.c_int
        self.glass_geometry = None

    def frame(self, art, size, yaw=0., pitch=0., *, framing=.91, center=(.5,.5), lit=True):
        width,height = size
        pixels = np.zeros((height,width,4), np.uint8)
        if self.draw(self.sections, Texture.from_array(art), width, height, math.radians(yaw),
                math.radians(pitch), framing, center[0],center[1],lit,pixels.ctypes.data) != 1:
            raise ValueError('The stock geometry renderer rejected the frame.')
        return pixels

    def glass_frame(self, art, size, yaw=0., pitch=0., *, framing=.91, center=(.5,.5), lit=True):
        from glass_mesh_preview import surfaces
        cfg = art.cfg
        key = (art.mode,cfg['border'],cfg['art_depth'],cfg['thickness'])
        if self.glass_geometry is None or self.glass_geometry[0] != key:
            meshes = []
            for index,(original,indices) in enumerate(surfaces(art.mode)):
                vertices = original.copy()
                if index == 2:
                    inset = cfg['border']-.008
                    vertices[:,0] *= 1-inset/.099
                    vertices[:,1] = self.middle+(vertices[:,1]-self.middle)*(1-inset/.397)
                    vertices[:,2] -= (cfg['art_depth']-.5)*cfg['thickness']
                vertices[:,1] -= self.middle
                vertices[:,:3] /= self.length
                meshes.append((vertices,indices))
            self.glass_geometry = key,meshes
        sections = (Section * 3)()
        for index,(vertices,indices) in enumerate(self.glass_geometry[1]):
            sections[index] = Section(vertices.ctypes.data,indices.ctypes.data,len(vertices),len(indices),
                                      Texture.from_array(art.alpha if index==2 else None))
        width,height = size
        pixels = np.zeros((height,width,4),np.uint8)
        if self.draw_glass(self.sections,Texture.from_array(art.rgb),width,height,math.radians(yaw),
                math.radians(pitch),framing,*center,lit,pixels.ctypes.data,sections,c.byref(art.optics)) != 1:
            raise ValueError('The layered glass renderer rejected the frame.')
        return pixels

    @staticmethod
    def project(x,y,z,width,height,yaw,pitch,framing=.91):
        yaw,pitch=math.radians(yaw),math.radians(pitch)
        x,z=x*math.cos(yaw)+z*math.sin(yaw),z*math.cos(yaw)-x*math.sin(yaw)
        y,z=y*math.cos(pitch)-z*math.sin(pitch),y*math.sin(pitch)+z*math.cos(pitch)
        scale=min(height*framing,width*2.9)*3/(3-z)
        return width*.5+x*scale,height*.5-y*scale
