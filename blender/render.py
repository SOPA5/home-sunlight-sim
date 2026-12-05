# 시뮬레이터에서 저장한 장면(.glb)을 Blender Cycles로 사진처럼 렌더링한다.
# 사용법: blender -b -P blender/render.py -- scene.glb out.png [샘플 수=128] [가로=1600] [세로=900]
import json
import math
import struct
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
if len(argv) < 2:
    sys.exit('사용법: blender -b -P render.py -- scene.glb out.png [samples] [width] [height]')
glb, out = argv[0], argv[1]
samples = int(argv[2]) if len(argv) > 2 else 128
width = int(argv[3]) if len(argv) > 3 else 1600
height = int(argv[4]) if len(argv) > 4 else 900


def sun_info(path):
    """GLB의 JSON 조각에서 시뮬레이터가 넣은 SunInfo(해 방향, three.js Y-up) 값을 읽는다."""
    with open(path, 'rb') as f:
        magic, _, _ = struct.unpack('<4sII', f.read(12))
        if magic != b'glTF':
            sys.exit('GLB 파일이 아닙니다: ' + path)
        n, kind = struct.unpack('<II', f.read(8))
        doc = json.loads(f.read(n))
    for node in doc.get('nodes', []):
        if node.get('name') == 'SunInfo':
            return node.get('extras', {})
    sys.exit('SunInfo가 없습니다. 시뮬레이터의 "블렌더용 장면 저장" 버튼으로 만든 파일인지 확인하세요.')


info = sun_info(glb)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
scene = bpy.context.scene

# 카메라: 시뮬레이터 화면 그대로
cams = [o for o in scene.objects if o.type == 'CAMERA']
cam = next((o for o in cams if 'RenderCamera' in o.name or (o.parent and 'RenderCamera' in o.parent.name)), cams[0] if cams else None)
if cam is None:
    sys.exit('카메라가 없습니다.')
scene.camera = cam

# 창유리: 얇은 판 하나라 Cycles에선 그림자를 막는다 → 그림자는 통과, 화면엔 옅게 보이게
for o in scene.objects:
    if o.name.startswith('WindowGlass'):
        o.visible_shadow = False

# 해: three.js (x, y, z) → Blender (x, -z, y)
d = Vector((info['sx'], -info['sz'], info['sy'])).normalized()
alt = math.asin(max(-1.0, min(1.0, d.z)))
if alt > 0:
    sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN'))
    sun.data.energy = 6.0
    sun.data.angle = math.radians(0.53)
    sun.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(sun)

# 하늘: 물리 하늘 텍스처(해 원반은 끄고 해 조명이 그림자를 맡는다)
world = bpy.data.worlds.new('Sky')
world.use_nodes = True
nt = world.node_tree
bg = nt.nodes['Background']
sky = nt.nodes.new('ShaderNodeTexSky')
for t in ('MULTIPLE_SCATTERING', 'SINGLE_SCATTERING', 'NISHITA'):  # 버전마다 이름이 다르다
    try:
        sky.sky_type = t
        break
    except TypeError:
        pass
if hasattr(sky, 'sun_disc'):
    sky.sun_disc = False
if hasattr(sky, 'sun_elevation'):
    sky.sun_elevation = max(alt, math.radians(-5))
    # shortcut: 하늘 밝은 쪽의 방위는 대략값, 창밖 하늘 색 차이가 보이면 부호를 맞출 것
    sky.sun_rotation = math.atan2(d.x, d.y) % (2 * math.pi)
nt.links.new(sky.outputs['Color'], bg.inputs['Color'])
bg.inputs['Strength'].default_value = 0.08 if alt > 0 else 0.01
scene.world = world

# 렌더 설정: Cycles, 가능하면 GPU, 아니면 CPU + 잡음 제거
scene.render.engine = 'CYCLES'
cy = scene.cycles
cy.samples = samples
cy.use_denoising = True
cy.max_bounces = 8
cy.device = 'CPU'
try:
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for backend in ('OPTIX', 'CUDA', 'HIP', 'ONEAPI', 'METAL'):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        prefs.get_devices()
        gpus = [x for x in prefs.devices if x.type != 'CPU']
        if gpus:
            for x in prefs.devices:
                x.use = True
            cy.device = 'GPU'
            break
except Exception as e:  # GPU가 없으면 CPU로 계속
    print('GPU 사용 불가:', e)
print('렌더 장치:', cy.device)

try:
    scene.view_settings.view_transform = 'AgX'
except TypeError:
    pass
scene.view_settings.exposure = 0.6  # 실내 기준 노출(창밖은 밝게 날아가는 게 실제 사진과 비슷)
scene.render.resolution_x, scene.render.resolution_y = width, height
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.filepath = out
print('해 고도 %.1f°, %s %s' % (math.degrees(alt), info.get('date', ''), info.get('time', '')))
bpy.ops.render.render(write_still=True)
print('저장:', out)
