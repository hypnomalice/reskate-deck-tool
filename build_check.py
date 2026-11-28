import json
from pathlib import Path
from PIL import Image, ImageDraw
import creator_engine as engine
import onnxruntime
from app_version import APP_VERSION
from effect_preview import AtlasPreview
import preview_depth
from updates import newer_release
from ebx_tools import Ebx

def check_digital(folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    try:
        image=folder/'art.png';Image.new('RGB',(512,2048),'#715382').save(image)
        projects=[dict(name='Bundled '+mode,mode=mode,images=[str(image),str(image)]) for mode in ('glitch','eink','case','crystal')]
        mask=folder/'jiggle-mask.png';im=Image.new('L',(512,2048));ImageDraw.Draw(im).ellipse((90,700,420,1400),fill=255);im.save(mask)
        jiggle=dict(name='Bundled springs',mode='jiggle',images=[str(image),str(image)],jiggle=dict(mask=str(mask),amount=72,stiffness=43,attachment='both'))
        projects.append(jiggle)
        import copy
        layered=copy.deepcopy(jiggle);layered['name']='Bundled layered springs'
        layered['jiggle'].update(foreground_mask=str(mask),cutout_mask=str(mask),background_image=str(image))
        projects.append(layered)
        output=engine.export_pack(projects,folder/'Digital checks.fbmod',shared_runtime=True)
        from fbmod_compat import Archive
        a=Archive(output.read_bytes())
        assert a.find(2,'characters/lua/skaterboardlualoaderasset') is not None
        crystal=next(p for p in projects if p['mode']=='crystal')
        crystal['crystal']=dict(tint='#9474d2',cuts=140,grip_tape=True)
        import crystal_finish
        assert AtlasPreview(crystal_finish.pack(Image.open(image),crystal['crystal']),'crystal').render(.4).size==(210,840)
        import jiggle_effect,jiggle_physics
        assert AtlasPreview(jiggle_effect.pack(Image.open(image),Image.open(image),jiggle['jiggle']),'jiggle').render(.4).size==(210,840)
        layered_atlas=jiggle_effect.pack(Image.open(image),Image.open(image),layered['jiggle'])
        assert layered_atlas.size==(2048,4096)
        assert AtlasPreview(layered_atlas,'jiggle').render(.4).size==(210,840)
        native=False
        if (folder/'compile-config.json').exists():
            import native_export
            setup=json.loads((folder/'compile-config.json').read_text())
            native_export.export_folder([crystal,jiggle,layered],folder/'Bundled crystal and springs native',title='Bundled crystal and springs native',**setup)
            native=True
        report=dict(ok=True,bundled_helper=True,mixed_export=True,crystal_preview=True,jiggle_preview=True,native_compile=native)
    except Exception:
        import traceback
        report=dict(ok=False,error=traceback.format_exc())
    (folder/'digital-check.json').write_text(json.dumps(report,indent=2),encoding='utf8')


def check(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        images = []
        for index, colour in enumerate(['#276fbc','#e08e34']):
            path = folder/f'image-{index}.png'
            image = Image.new('RGB',(512,2048),colour)
            ImageDraw.Draw(image).rectangle((128,400,384,1600),fill='white')
            image.save(path)
            images.append(str(path.resolve()))
        depth = folder/'depth.png'
        Image.linear_gradient('L').resize((512,2048)).save(depth)
        projects = [dict(name='Studio Export Test',mode='classic',images=images,wood_tint='#ba3045',wood_intensity=.8,
                         placement=[dict(zoom=1.2,x=.1,y=0),dict(zoom=1,x=0,y=0)]),
                    dict(name='Studio Depth Test',mode='depth',images=[images[0],str(depth.resolve())],
                         depth=dict(strength=.04,convergence=.5,bands=.65))]
        gif = folder/'animation.gif'
        Image.new('RGB',(80,40),'red').save(gif,save_all=True,
            append_images=[Image.new('RGB',(80,40),'blue')],duration=[80,120],loop=0)
        projects.append(dict(name='Studio Animation Test',mode='gif',images=[str(gif.resolve()),None],animation=dict(quality=2)))
        from qt_check import check as check_interface
        interface = check_interface(folder, projects)
        records = []
        original = engine.deck_archive.resource
        def record(template,index,name,raw,cas,**kwargs):
            records.append((name,raw,kwargs.get('rid')))
            return original(template,index,name,raw,cas,**kwargs)
        engine.deck_archive.resource = record
        output = engine.export_pack(projects,folder/'Studio Testing Pack.fbmod')
        engine.deck_archive.resource = original
        header,blobs = engine.split_mod(output.read_bytes())
        assert len(blobs) == 61
        from fbmod_compat import Archive, compatible, unpack
        exported = output.read_bytes()
        assert compatible(exported)[0] == exported
        archive = Archive(exported)
        import struct
        count_at = archive.prefix.index(b'\0\xff\xff\xff\xffIcon') - 4
        assert struct.unpack_from('<I',archive.prefix,count_at)[0] == len(blobs)+5
        assert archive.find(2,'characters/lua/luaskateboardcompositor') is not None
        empty = archive.descriptors[archive.find(1,'characters/customization/reskate/board_bottomart/lenticular_black_rgb')]
        lua = archive.descriptors[archive.find(2,'characters/lua/luaskateboardcompositor')]
        def global_bundles(descriptor):
            _, end, _ = engine.deck_archive.descriptor_parts(descriptor)
            count = struct.unpack_from('<I',descriptor,end+1)[0]
            return struct.unpack_from('<'+str(count)+'I',descriptor,end+5)
        assert len(global_bundles(empty)) == 6
        assert global_bundles(empty) == global_bundles(lua)
        import json as _json
        assets=engine.ROOT/'assets/sticker-compat'
        for record in _json.loads((assets/'manifest.json').read_text())[:6]:
            index=archive.find(record['kind'],record['name'])
            shader=unpack(archive.blobs[index])
            _,_,tail=engine.deck_archive.descriptor_parts(archive.descriptors[index])
            assert struct.unpack_from('<I',archive.descriptors[index],tail+16)[0]==struct.unpack_from('<I',shader,16)[0]
        for i in range(len(archive.blobs)):
            kind,name = archive.key(i)
            if kind == 2 and name.endswith('_color'):
                import struct
                raw = unpack(archive.blobs[i])
                assert raw[30:34] == bytes((1,0,0,1))
                assert struct.unpack_from('<H',raw,20)[0] == 1
        assert b'items/cust_board_stickers/skateboardstickercompositetextureset\0' in header
        assert b'characters/customization/board/loaders/cas_skateboard_sticker_compositor_prefab\0' in header
        compositor=Ebx(next(raw for name,raw,rid in records if name=='items/cust_board_stickers/skateboardstickercompositetextureset'))
        import struct
        assert struct.unpack_from('<4I',compositor.data,72)==(2048,)*4
        assert struct.unpack_from('<4I',compositor.data,56)==(16384,)*4
        prefab=Ebx(next(raw for name,raw,rid in records if name=='characters/customization/board/loaders/cas_skateboard_sticker_compositor_prefab'))
        t=next(t for t in prefab.types if t['name']=='TextureCompositorEntityData')
        off=next(off for off in prefab.inst if (prefab.tg[struct.unpack_from('<H',prefab.data,off)[0]],prefab.ts[struct.unpack_from('<H',prefab.data,off)[0]])==t['id'])
        for name in ('ForceUncompressed','GenerateMipMaps'):
            f=next(f for f in prefab.fields[t['first']:t['first']+t['count']] if f['name']==name)
            assert prefab.data[off+f['off']]==0
        assert b'reskate-cosmetic-shader:v1' not in header
        assert b'reskate-cosmetic-shader-lookup:v1' not in header
        assert header.count(b'reskate-cosmetic-dependency:v1') == 5
        textures = [(name,rid) for name,raw,rid in records if rid is not None and name.startswith(('thumbnail/tool/','characters/customization/reskate/board_bottomart/'))]
        assert len(textures) == 10 and len(set(rid for _,rid in textures)) == 10
        assert all(rid&3 != 2 for _,rid in textures)
        import struct
        headers=[raw for name,raw,rid in records if len(raw)==180 and raw[:8]==bytes(8)]
        wood=next(raw for name,raw,rid in records if name.endswith('_wood') and len(raw)==180)
        assert struct.unpack_from('<H',wood,20)[0]==1
        assert struct.unpack_from('<HH',wood,22)==(1024,2048) and wood[30:34]==bytes((12,0,0,12))
        assert sum(struct.unpack_from('<15I',wood,56))==2796240
        assert any(struct.unpack_from('<HH',raw,22)==(1024,8192) and raw[30:34]==bytes((1,0,0,1)) and struct.unpack_from('<H',raw,20)[0]==1 for raw in headers)
        for name,rid in textures:
            raw = next(raw for other,raw,resource_id in records if other==name and resource_id is None and raw.startswith(b'RIFF'))
            ebx = Ebx(raw)
            assert rid in [engine.deck_archive.u64(ebx.data,offset) for offset in ebx.res]
        preview=AtlasPreview(engine.atlas(*images),'classic').render(.5,(40,160))
        assert preview.size==(40,160)
        quick_views=preview_depth.views(Image.open(images[0]),Image.open(depth),.04,.5)
        assert len(quick_views)==8 and quick_views[0].size==(512,2048)
        detail=AtlasPreview(engine.depth_views.pack(quick_views,1,balanced=True),'depth')
        assert detail.render(0,(80,80),(.375,.46875,.625,.53125)).size==(80,80)
        assert newer_release([],APP_VERSION) is None
        report = dict(ok=True,version=APP_VERSION,resources=len(blobs),unique_textures=len(textures),onnxruntime=onnxruntime.__version__,output=str(output))
        report['interface'] = interface
        smooth_projects=[dict(name=f'Packaged {mode}',mode=mode,lenticular=False,
                              images=[images[0],str(depth.resolve())],
                              depth=dict(strength=.075,convergence=.5,bands=0))
                         for mode in ('ghost','depth')]
        new_output=engine.export_pack(smooth_projects,folder/'Ghost and Smooth Pack.fbmod')
        new_archive=Archive(new_output.read_bytes())
        assert compatible(new_output.read_bytes())[0]==new_output.read_bytes()
        assert global_bundles(new_archive.descriptors[new_archive.find(1,'characters/customization/reskate/board_bottomart/lenticular_black_rgb')])==global_bundles(lua)
        report['new_modes_output']=str(new_output)
        report['new_modes_resources']=len(new_archive.blobs)
        from effects_runtime import write_runtime_export, RUNTIME_NAME, COMPOSITOR, shared_keys

        def verify_content_only(archive):
            # Authored item IDs and material rows are kept in native merge tables.
            keys = {archive.key(i) for i in range(len(archive.blobs))}
            for _, name in keys & shared_keys():
                assert name.endswith(('_shaderstate_db', '_shaderstate_streamabletexturesetlookuptable',
                                      '_itemcollection')), name

        runtime_folder = folder / 'shared-runtime'
        runtime_folder.mkdir(exist_ok=True)
        content_path = runtime_folder / 'Content.fbmod'
        write_runtime_export(new_output.read_bytes(), content_path, overwrite=True)
        assert not (runtime_folder/(RUNTIME_NAME+'.zip')).exists()
        assert not (runtime_folder/(RUNTIME_NAME+'.fbmod')).exists()
        content = Archive(content_path.read_bytes())
        assert not any(content.key(i)[1].startswith('shaders/bytecode/') for i in range(len(content.blobs)))
        report['shared_runtime'] = dict(separate_install_required=True,output=str(runtime_folder))
        import layer_atlas
        foreground=folder/'Parallax Foreground.png';middle=folder/'Parallax Middle.png'
        Image.new('RGBA',(512,2048),(255,0,0,128)).save(foreground)
        Image.new('RGBA',(512,2048),(0,255,0,128)).save(middle)
        three=dict(name='Packaged Three Layer Parallax',mode='layers',images=[str(foreground.resolve()),images[1]],middle_image=str(middle.resolve()),layer_depths=[.1,.45,.9],lenticular=False,depth=dict(strength=.12,bands=0))
        three_output=engine.export_pack([three],folder/'Three Layer Pack.fbmod',shared_runtime=True)
        three_archive=Archive(three_output.read_bytes())
        headers=[i for i in range(len(three_archive.blobs)) if three_archive.key(i)[0]==2 and three_archive.key(i)[1].endswith('_color')]
        assert len(headers)==1
        header=unpack(three_archive.blobs[headers[0]])
        assert struct.unpack_from('<I',header,12)[0]==20 and header[30]==13
        report['three_layer_output']=str(three_output)
        report['three_layer_parallax']=True
        finishes=[dict(name='Packaged Metallic Flakes',mode='metal',images=[images[0],None]),
                  dict(name='Packaged Ink Flow',mode='ink',images=[images[0],str(depth.resolve())]),
                  dict(name='Packaged Impossible Window',mode='window',images=[str(foreground.resolve()),images[1]],middle_image=str(middle.resolve()))]
        finish_output=engine.export_pack(finishes,folder/'Finish Pack.fbmod',shared_runtime=True)
        finish_archive=Archive(finish_output.read_bytes())
        finish_headers=[unpack(finish_archive.blobs[i]) for i in range(len(finish_archive.blobs))
                        if finish_archive.key(i)[0]==2 and finish_archive.key(i)[1].endswith('_color')]
        assert len(finish_headers)==3 and all(struct.unpack_from('<H',h,20)[0]==1 and h[30]==1 for h in finish_headers)
        assert not finish_output.with_suffix('.runtime.json').exists()
        verify_content_only(finish_archive)
        report['finish_modes']=['metal','ink','window']
        report['finish_output']=str(finish_output)
        liquid=dict(name='Packaged Liquid Bottle',mode='liquid',images=[str(foreground.resolve()),images[1]],liquid=dict(colour='#9630d8',cloudiness=.4,depth=.09,amount=.73,thickness=.66))
        liquid_output=engine.export_pack([liquid],folder/'Liquid Bottle Pack.fbmod',shared_runtime=True)
        report['liquid_included']=True
        report['liquid_output']=str(liquid_output)
        report['liquid_controls']=['front_png','colour','cloudiness','depth','amount','background','visual_thickness']
        advanced=[dict(name='Packaged Multi 4',mode='classic',images=images,extra_images=images),
                  dict(name='Packaged Neon Mask',mode='neon',images=[images[0],str(depth.resolve())],neon=dict(selection='mask',brightness=1)),
                  dict(name='Packaged Neon Colour',mode='neon',images=[images[0],None],neon=dict(selection='colour',colour='#276fbc',tolerance=.15,brightness=1))]
        advanced_output=engine.export_pack(advanced,folder/'Advanced Pack.fbmod',shared_runtime=True)
        advanced_archive=Archive(advanced_output.read_bytes())
        verify_content_only(advanced_archive)
        assert not advanced_output.with_suffix('.runtime.json').exists()
        report['advanced_modes']=['multi-image-lenticular','neon-mask','neon-colour']
        report['advanced_output']=str(advanced_output)
        report['content_only_export']=True
        import depth_native
        report['native_depth_backend']=depth_native.backend() is not None
        if getattr(__import__('sys'),'frozen',False):assert report['native_depth_backend']
        import depth_views
        depth_views._view_cache=None
        proof=Image.linear_gradient('L').resize((24,96))
        art=Image.new('RGB',proof.size,'#2f8bb8')
        shared=preview_depth.views(art,proof,.1,.5)
        exported=depth_views.views(art,proof,.1,.5)
        assert all(a.tobytes()==b.tobytes() for a,b in zip(shared,exported))
        report['depth_preview_export_parity']=True
        cd=dict(name='Packaged Disc Tattoo',mode='cd',images=[images[0],str(depth.resolve())],
                cd=dict(layout='corner',colour='blue',depth_mode='mask',depth_mm=44,foreground='black'),
                placement=[dict(zoom=1.2,x=.1,y=0,rotation=17)]*2)
        cd_output=engine.export_pack([cd],folder/'Disc Tattoo Pack.fbmod',shared_runtime=True)
        cd_archive=Archive(cd_output.read_bytes())
        cd_headers=[unpack(cd_archive.blobs[i]) for i in range(len(cd_archive.blobs)) if cd_archive.key(i)[0]==2 and cd_archive.key(i)[1].endswith('_color')]
        assert len(cd_headers)==1 and struct.unpack_from('<I',cd_headers[0],12)[0]==20 and cd_headers[0][30]==13
        verify_content_only(cd_archive)
        report['disc_tattoo_rotated_export']=True
        digital=[dict(name='Packaged '+mode,mode=mode,images=images) for mode in ('glitch','eink','case','crystal')]
        exported=engine.export_pack(digital,folder/'Digital checks.fbmod',shared_runtime=True)
        checked=Archive(exported.read_bytes())
        assert checked.find(2,'characters/lua/skaterboardlualoaderasset') is not None
        report['bundled_mesh_helper_and_digital_export']=True


    except Exception:
        import traceback
        report = dict(ok=False,error=traceback.format_exc())
    (folder/'build-check.json').write_text(json.dumps(report,indent=2),encoding='utf8')
