"""Load the optical surfaces already carried by the tool's export templates."""
from functools import lru_cache
from pathlib import Path
import ctypes as c
import struct
import uuid

import numpy as np
from PIL import ImageColor

from fbmod_compat import Archive, unpack
from transparency_finish import ARTWORK_REGION


class GlassOptics(c.Structure):
    _fields_ = [('tint', c.c_float * 3), ('tint_strength', c.c_float),
                ('haze', c.c_float), ('roughness', c.c_float),
                ('reflection', c.c_float), ('frosted', c.c_int)]

    @classmethod
    def from_settings(cls, mode, cfg):
        return cls(tuple(v / 255 for v in ImageColor.getrgb(cfg['tint'])),
                   cfg['tint_strength'], cfg['haze'], cfg['roughness'],
                   cfg['reflection_strength'], mode == 'case')


def supported(mode, cfg):
    return (mode == 'glass' and cfg['finish'] == 'display') or (
        mode == 'case' and cfg['finish'] == 'frosted' and cfg['interior'] == 'artwork')


class GlassArtwork:
    def __init__(self, atlas, mode, cfg):
        source = np.asarray(atlas.crop((0,0,512,2048)).convert('RGBa'),dtype=np.uint8)
        self.rgb = np.ascontiguousarray(source[...,:3])
        self.alpha = np.repeat(source[...,3:],3,axis=-1)
        self.mode = mode
        self.cfg = cfg
        self.optics = GlassOptics.from_settings(mode,cfg)


@lru_cache(maxsize=2)
def surfaces(mode):
    template = Path(__file__).parent/'assets'/'transparency'/f'vertex-{mode}-transparent-mesh.fbmod'
    archive = Archive(template.read_bytes())
    mesh_id, = (i for i in range(len(archive.blobs))
                if archive.key(i)[0] == 2 and archive.key(i)[1].endswith('_mesh'))
    mesh = unpack(archive.blobs[mesh_id])

    def u32(offset):
        return struct.unpack_from('<I',mesh,offset)[0]

    def pointer(offset):
        return struct.unpack_from('<Q',mesh,offset)[0]+16

    lod = pointer(48)
    if u32(lod+8) != 3:
        raise ValueError('Unexpected optical mesh section count.')
    section = pointer(lod+12)
    chunk_id = archive.find(3,str(uuid.UUID(bytes_le=mesh[lod+116:lod+132])))
    if chunk_id is None:
        raise ValueError('Missing optical mesh geometry.')
    chunk = unpack(archive.blobs[chunk_id])
    vertex_bytes, index_bytes = u32(lod+92), u32(lod+88)
    if vertex_bytes+index_bytes > len(chunk):
        raise ValueError('Unexpected optical mesh buffer sizes.')
    geometry = []
    for index in range(3):
        header = section+384*index
        triangles,start,offset,count = struct.unpack_from('<4I',mesh,header+32)
        if mesh[header+112:header+116] != bytes((1,8,0,0)) or not (
                0 < count < 40000 and 0 < triangles < 40000 and
                offset+count*8 <= vertex_bytes and (start+triangles*3)*2 <= index_bytes):
            raise ValueError('Unexpected optical mesh layout.')
        xyz = np.frombuffer(chunk,'<f2',count*4,offset).reshape(count,4)[:,:3].astype(np.float32)
        faces = np.frombuffer(chunk,'<u2',triangles*3,vertex_bytes+start*2).astype('<u4').reshape(-1,3)
        if faces.max() >= count or not np.isfinite(xyz).all():
            raise ValueError('Invalid optical mesh geometry.')
        # Match the coordinate transform used for the actual stock trucks.
        points = xyz[:,(0,2,1)].copy()
        points[:,2] = .08-points[:,2]
        normals = np.zeros_like(points)
        a,b,d = (points[faces[:,k]] for k in range(3))
        face_normals = np.cross(b-a,d-a)
        for corner in faces.T:
            np.add.at(normals,corner,face_normals)
        normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-9)
        left,top,right,bottom = ARTWORK_REGION
        uv = np.column_stack((left+(.5-xyz[:,0]/.216)*(right-left),
                              top+(.415-xyz[:,2])/.818*(bottom-top)))
        vertices = np.ascontiguousarray(np.column_stack((points,normals,uv)),dtype=np.float32)
        geometry.append((vertices,np.ascontiguousarray(faces.ravel())))
    return geometry
