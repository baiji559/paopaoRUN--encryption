"""Read markers and camera motion from locally captured Android map frames."""
from dataclasses import dataclass,asdict
from pathlib import Path
import math
import numpy as np
from PIL import Image

@dataclass
class Marker:
    x: float
    y: float
    bounds: tuple
    area: int

def components(mask):
    height,width=mask.shape
    remaining=set(np.flatnonzero(mask).tolist())
    while remaining:
        start=remaining.pop();stack=[start];pixels=[start]
        while stack:
            i=stack.pop();y,x=divmod(i,width)
            for dy in (-1,0,1):
                yy=y+dy
                if not 0<=yy<height:continue
                for dx in (-1,0,1):
                    xx=x+dx
                    if not 0<=xx<width:continue
                    j=yy*width+xx
                    if j in remaining:remaining.remove(j);stack.append(j);pixels.append(j)
        a=np.asarray(pixels);ys=a//width;xs=a%width
        yield (int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1),len(pixels),xs,ys

def image_array(image):
    if isinstance(image,(str,Path)):image=Image.open(image)
    return np.asarray(image.convert('RGB'))

def detect_markers(image):
    a=image_array(image);height,width=a.shape[:2];r,g,b=(a[:,:,i] for i in range(3))
    in_map=np.zeros((height,width),dtype=bool);in_map[int(height*.065):int(height*.83),:]=True
    yellow=(r>230)&(g>175)&(b<90)&in_map
    green=(r<80)&(g>135)&(b>70)&(b<205)
    targets=[]
    scale=width/900.0
    for bounds,area,xs,ys in components(yellow):
        left,top,right,bottom=bounds;w=right-left;h=bottom-top
        if not (18*scale<=w<=90*scale and 25*scale<=h<=115*scale and area>=90*scale*scale):continue
        patch=green[top:bottom,left:right]
        if np.count_nonzero(patch)<30*scale*scale:continue
        gy,gx=np.nonzero(patch)
        # A yellow drop pin has a green centre in its upper half.
        if np.mean(gy)>h*.7 or abs(np.mean(gx)-w/2)>w*.3:continue
        targets.append(Marker((left+right-1)/2,bottom-1,bounds,area))
    if len(targets)!=1:
        raise ValueError(f'Expected one yellow/green target marker, found {len(targets)}. Keep the target visible on the map.')
    dark=(r<55)&(g<55)&(b<55)&in_map
    # User position is normally near the centre; map labels outside this region
    # are irrelevant and make component detection unnecessarily expensive.
    dark[:,:int(width*.08)]=False;dark[:,int(width*.92):]=False
    dark[:int(height*.14),:]=False;dark[int(height*.71):,:]=False
    candidates=[]
    reference=np.array([width*.5,height*.53])
    for bounds,area,xs,ys in components(dark):
        left,top,right,bottom=bounds;w=right-left;h=bottom-top
        if not (14*scale<=w<=52*scale and 14*scale<=h<=52*scale):continue
        if not (area>=95*scale*scale and area/(w*h)>.38):continue
        x=(left+right-1)/2;y=(top+bottom-1)/2
        radius=max(w,h)/2+3*scale
        angles=np.linspace(0,2*math.pi,32,endpoint=False)
        xx=np.clip(np.round(x+radius*np.cos(angles)).astype(int),0,width-1)
        yy=np.clip(np.round(y+radius*np.sin(angles)).astype(int),0,height-1)
        whiteness=float(np.mean(np.min(a[yy,xx],axis=1)>225))
        if whiteness<.18:continue
        distance=float(np.linalg.norm(np.array([x,y])-reference))
        score=distance/max(width,height)-whiteness*.12
        candidates.append((score,Marker(x,y,bounds,area)))
    if not candidates:
        # After a checkpoint the passed pin can cover the fixed follow-camera
        # centre. Only infer that centre when a passed pin actually overlaps it.
        cx=width*.5;cy=height*.5
        if any(abs(p['x']-cx)<27*scale and -8*scale<p['y']-cy<48*scale for p in passed_markers(image)):
            return {'width':width,'height':height,'target':asdict(targets[0]),
                    'current':asdict(Marker(cx,cy,(cx-12,cy-12,cx+12,cy+12),0)),
                    'current_occluded_by_passed_pin':True}
        target=targets[0]
        # The SDK's dark checkpoint info window can also cover the follow
        # centre. Confirm its position and dark fill before inferring centre.
        if abs(target.x-cx)<110*scale and 50*scale<target.y-cy<150*scale:
            patch=a[int(cy-6*scale):int(cy+6*scale),int(cx-8*scale):int(cx+8*scale)]
            if np.mean(np.max(patch,axis=2)<100)>.65:
                return {'width':width,'height':height,'target':asdict(target),
                        'current':asdict(Marker(cx,cy,(cx-12,cy-12,cx+12,cy+12),0)),
                        'current_occluded_by_info_window':True}
        raise ValueError('Current-position marker is not visible.')
    current=min(candidates,key=lambda x:x[0])[1]
    return {'width':width,'height':height,'target':asdict(targets[0]),'current':asdict(current)}

def map_translation(before,after):
    """Return map landmark displacement in pixels, independent of GPS marker."""
    a=image_array(before);b=image_array(after)
    if a.shape!=b.shape:raise ValueError('Map frame size changed during calibration.')
    height,width=a.shape[:2]
    box=(slice(int(height*.18),int(height*.70)),slice(int(width*.10),int(width*.75)))
    first=np.mean(a[box],axis=2).astype(float);second=np.mean(b[box],axis=2).astype(float)
    window=np.outer(np.hanning(first.shape[0]),np.hanning(first.shape[1]))
    f1=np.fft.fft2((first-first.mean())*window);f2=np.fft.fft2((second-second.mean())*window)
    cross=f2*np.conjugate(f1);cross/=np.maximum(np.abs(cross),1e-9)
    correlation=np.fft.ifft2(cross).real
    py,px=np.unravel_index(np.argmax(correlation),correlation.shape)
    peak=float(correlation[py,px]);dx=float(px);dy=float(py)
    if dx>first.shape[1]/2:dx-=first.shape[1]
    if dy>first.shape[0]/2:dy-=first.shape[0]
    if peak<.035:raise ValueError(f'Camera calibration confidence too low ({peak:.3f}).')
    return np.array([dx,dy]),peak

def passed_markers(image):
    """White drop pins with yellow ticks, used to register checkpoint zooms."""
    a=image_array(image);height,width=a.shape[:2];r,g,b=(a[:,:,i] for i in range(3));scale=width/900
    yellow=(r>230)&(g>175)&(b<90)
    yellow[:int(height*.065)]=False;yellow[int(height*.83):]=False
    result=[]
    for bounds,area,xs,ys in components(yellow):
        left,top,right,bottom=bounds;w=right-left;h=bottom-top
        if not (12*scale<=w<=36*scale and 10*scale<=h<=32*scale and 50*scale*scale<=area<=500*scale*scale):continue
        x=(left+right-1)/2;y=(top+bottom-1)/2
        patch=a[max(0,int(y-22*scale)):min(height,int(y+32*scale)),max(0,int(x-26*scale)):min(width,int(x+26*scale))]
        if np.mean(np.min(patch,axis=2)>235)<.35:continue
        result.append({'x':x,'y':y+31*scale,'bounds':bounds})
    return result

def camera_at_checkpoint(image,gps,old_target,camera):
    marks=detect_markers(image);own=np.array([marks['current']['x'],marks['current']['y']])
    dx,dy=east_north(gps,old_target);norm=dx*dx+dy*dy
    if norm<36:raise ValueError('Too close to passed point to register zoom reliably.')
    choices=[]
    for mark in passed_markers(image):
        vx,vy=np.array([mark['x'],mark['y']])-own
        radius=math.hypot(vx,vy)
        if not 16<radius<220:continue
        a=(vx*dx-vy*dy)/norm;b=(vx*dy+vy*dx)/norm
        if .2<a<20 and abs(b)<a*.15:choices.append((radius,a,b,mark))
    if not choices:raise ValueError('Cannot register new zoom from the nearby passed-point marker.')
    _,a,b,mark=min(choices,key=lambda p:p[0]);new=dict(camera)
    new['pixels_per_meter_matrix']=[[a,b],[b,-a]];new['registered_passed_marker']=mark
    return new

def confirm_same_map_scale(before,after):
    """Confirm landmark translation against explicit wrong-scale controls."""
    first=Image.open(before) if isinstance(before,(str,Path)) else before
    second=Image.open(after) if isinstance(after,(str,Path)) else after
    _,base=map_translation(first,second)
    controls=[]
    for ratio in (.8,1.2):
        resized=first.resize((round(first.width*ratio),round(first.height*ratio)))
        canvas=Image.new('RGB',first.size,'white');canvas.paste(resized,((first.width-resized.width)//2,(first.height-resized.height)//2))
        try:_,score=map_translation(canvas,second)
        except ValueError:score=0.
        controls.append(score)
    if base<.15 or base<2*max(controls):
        raise ValueError(f'Map scale cannot be confirmed from landmarks ({base:.3f}; controls {controls}).')
    return {'same_scale_confidence':base,'wrong_scale_controls':controls}

def east_north(origin,point):
    radius=6371008.8
    return np.array([math.radians(point['longitude']-origin['longitude'])*radius*math.cos(math.radians(origin['latitude'])),math.radians(point['latitude']-origin['latitude'])*radius])

def offset_point(origin,east,north):
    radius=6371008.8
    return {'longitude':origin['longitude']+math.degrees(east/(radius*math.cos(math.radians(origin['latitude'])))),
            'latitude':origin['latitude']+math.degrees(north/radius)}

def camera_from_samples(base,east,north,gps_base,gps_east,gps_north):
    detected=[detect_markers(p) for p in [base,east,north]]
    shift_e,confidence_e=map_translation(base,east);shift_n,confidence_n=map_translation(base,north)
    own=[np.array([x['current']['x'],x['current']['y']]) for x in detected]
    screen=np.column_stack([own[1]-own[0]-shift_e,own[2]-own[0]-shift_n])
    world=np.column_stack([east_north(gps_base,gps_east),east_north(gps_base,gps_north)])
    if abs(np.linalg.det(world))<20:raise ValueError('GPS calibration points are too close or not independent.')
    matrix=screen@np.linalg.inv(world)
    singular=np.linalg.svd(matrix,compute_uv=False)
    if min(singular)<.2 or max(singular)>30 or max(singular)/min(singular)>1.8:
        raise ValueError(f'Unstable camera geometry: {singular.tolist()}')
    return {'pixels_per_meter_matrix':matrix.tolist(),'frame_width':detected[0]['width'],'frame_height':detected[0]['height'],
            'camera_confidence':[confidence_e,confidence_n]}

def target_position(image,gps,camera):
    markers=detect_markers(image)
    if (markers['width'],markers['height'])!=(camera['frame_width'],camera['frame_height']):
        raise ValueError('Frame resolution changed; recalibrate the map.')
    displacement=np.array([markers['target']['x']-markers['current']['x'],markers['target']['y']-markers['current']['y']])
    east,north=np.linalg.solve(np.asarray(camera['pixels_per_meter_matrix']),displacement)
    point=offset_point(gps,float(east),float(north))
    return {'coordinate_system':'WGS84',**point,'distance_meters':float(math.hypot(east,north)),'markers':markers}

if __name__=='__main__':
    import argparse,json
    parser=argparse.ArgumentParser();parser.add_argument('image');args=parser.parse_args()
    print(json.dumps(detect_markers(args.image),ensure_ascii=False,indent=2))
