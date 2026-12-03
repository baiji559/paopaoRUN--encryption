"""Offline survey geometry; controls are reference locations, never checkpoint identities."""
import numpy as np
from mumu_bridge import gcj02,checked_point
from campus_vision import east_north,offset_point

def gcj_to_wgs(point):
 lon,lat=point['longitude'],point['latitude'];x,y=lon,lat
 for _ in range(12):
  a,b=gcj02(x,y);x-=a-lon;y-=b-lat
 return checked_point({'longitude':x,'latitude':y})

def control_matrix(left_pixel,right_pixel,left_wgs,right_wgs):
 vector=(np.array(right_pixel,dtype=float)-left_pixel)*[1,-1]
 norm=float(np.dot(vector,vector))
 if norm<100:raise ValueError('Survey controls too close')
 world=east_north(left_wgs,right_wgs)
 c=float(np.dot(world,vector)/norm)
 s=float((world[1]*vector[0]-world[0]*vector[1])/norm)
 matrix=np.array([[c,s],[s,-c]])
 if c<=0 or np.linalg.det(matrix)>=0:raise ValueError('Survey image orientation must be north-up')
 return matrix

def survey_point(pixel,origin_pixel,origin_wgs,matrix):
 return offset_point(origin_wgs,*(np.asarray(matrix)@(np.asarray(pixel)-origin_pixel)))
